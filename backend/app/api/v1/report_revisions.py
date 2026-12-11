from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.operation_workpaper import OperationWorkpaperReview
from app.models.project import Project
from app.models.report_mailing_record import ReportMailingRecord
from app.models.report_revision import ReportRevision
from app.models.review_record import ReviewRecord
from app.models.user import User
from app.models.work_order import WorkOrder
from app.models.work_order_file import WorkOrderFile
from app.models.workflow_log import WorkflowLog
from app.services.contract_revision import lock_work_order
from app.services.oa_agent_project_access import get_accessible_project
from app.services.report_revisions import (
    BOUNDARIES, ISSUED_STATES, freeze_report_files, issuance, outstanding,
    revision, round_records, signatures,
)
from app.services.workflow_log_service import create_workflow_log
from app.services.workflow_notification_service import send_workflow_notification

router = APIRouter(prefix="/report-revisions", tags=["报告修订"])
RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class StartRevision(BaseModel):
    from_round: int = Field(ge=0)
    feedback: RequiredText
    changes: RequiredText
    evidence_file_id: int | None = None


class Recovery(BaseModel):
    unissued: int = Field(ge=0)
    recovered: int = Field(ge=0)
    close_reason: str | None = Field(default=None, max_length=2000)


class Decision(BaseModel):
    unissued: int = Field(ge=0)
    recovered: int = Field(ge=0)
    disposition: RequiredText


def order_for(db, work_order_id, user, *, lock=False):
    order = lock_work_order(db, work_order_id) if lock else db.get(WorkOrder, work_order_id)
    if not order:
        raise HTTPException(404, "工单不存在")
    if user.id not in {order.project_leader_id, order.print_room_handler_id} and not get_accessible_project(db, user, order.project_id):
        raise HTTPException(403, "无权查看此工单")
    return order


def log(db, order, user, action, remark, previous=None):
    create_workflow_log(db, work_order_id=order.id, from_status=previous or order.current_status,
                        to_status=order.current_status, action_type=action, operator_user_id=user.id, remark=remark)


def remind(db, order, user, receiver, action, comment):
    send_workflow_notification(db, project=db.get(Project, order.project_id), work_order=order,
                               sender_user=user, receiver_user_id=receiver, action_name=action, comment=comment)


@router.post("/{work_order_id}", status_code=201)
def start_revision(work_order_id: int, payload: StartRevision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order = order_for(db, work_order_id, user, lock=True)
    if order.project_leader_id != user.id:
        raise HTTPException(403, "仅本项目负责人可发起修订")
    project = db.get(Project, order.project_id)
    if project.deleted_at or project.status == "TERMINATED" or project.termination_status in {"APPROVED", "PENDING", "DELETE_PENDING"} or project.duplicate_delete_required:
        raise HTTPException(409, "该项目已终止或删除")
    if order.report_round != payload.from_round or order.current_status not in ISSUED_STATES or not issuance(db, order.id, payload.from_round):
        raise HTTPException(409, "请选择最新已出具版本，已有修订在办时请查看本轮修订")
    if payload.evidence_file_id:
        evidence = db.get(WorkOrderFile, payload.evidence_file_id)
        if not evidence or (evidence.work_order_id, evidence.uploaded_by, evidence.file_category, evidence.locked) != (
                order.id, user.id, "REVISION_EVIDENCE", False):
            raise HTTPException(400, "请选择本工单的客户来函")
        evidence.locked = True
    boundaries = {field: db.query(func.max(model.id)).filter(model.work_order_id == order.id).scalar() or 0
                  for model, field in BOUNDARIES.items()}
    previous = order.current_status
    order.report_round += 1
    row = ReportRevision(work_order_id=order.id, round_no=order.report_round, started_by=user.id,
                         feedback=payload.feedback, changes=payload.changes, evidence_file_id=payload.evidence_file_id,
                         prior_status=previous, prior_signers={**signatures(order), 'archived_at': project.archived_at.isoformat() if project.archived_at else None}, **boundaries)
    db.add(row)
    freeze_report_files(db, order, row.prior_file_id)
    order.current_status = "WAIT_FIRST_REVIEW_SUBMIT"
    order.current_handler_user_id = user.id
    order.mailing_status = order.mailing_handler_user_id = None
    order.archive_submission_type = order.archive_submitter_id = None
    order.signoff_status = order.chief_appraiser_user_id = None
    order.signer_one = order.signer_two = order.formal_report_count = None
    workpapers = db.query(OperationWorkpaperReview).filter_by(work_order_id=order.id).first()
    if workpapers:
        workpapers.status = 'WAIT_SECOND_REVIEW'
        workpapers.current_submission_id = None
        workpapers.revision += 1
    project.archived_at = None
    log(db, order, user, "START_REPORT_REVISION", f"第{row.round_no}次修订：{payload.changes}", previous)
    remind(db, order, user, user.id, "原件回收待办", f"第{row.round_no}次修订，请登记旧件处置情况")
    db.commit()
    return {"round_no": row.round_no}


def recovery_context(db, work_order_id, number, user):
    order = order_for(db, work_order_id, user, lock=True)
    row = revision(db, order, number)
    if not row:
        raise HTTPException(404, "修订轮次不存在")
    return order, row, issuance(db, order.id, number - 1)


@router.put("/{work_order_id}/{number}/recovery")
def record_recovery(work_order_id: int, number: int, payload: Recovery, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order, row, prior = recovery_context(db, work_order_id, number, user)
    if user.id != order.project_leader_id:
        raise HTTPException(403, "仅项目负责人可登记原件")
    remaining = prior.copy_count - payload.unissued - payload.recovered
    if remaining < 0:
        raise HTTPException(400, "未发出与已收回合计超过原出具数量")
    issued = issuance(db, order.id, number)
    if issued and (payload.unissued != row.unissued or payload.recovered < (row.recovered or 0)):
        raise HTTPException(409, "重出后只可补登实际回收数量")
    if row.closed_reason or (payload.close_reason and (not issued or not row.approved_by)):
        raise HTTPException(409, "仅可对已放行重出的未结旧件登记最终处置")
    changed = (row.unissued, row.recovered) != (payload.unissued, payload.recovered)
    if changed and not issued:
        row.approved_by = row.disposition = None
    row.unissued, row.recovered = payload.unissued, payload.recovered
    row.closed_reason = (payload.close_reason or "").strip() or None
    log(db, order, user, "REPORT_RECOVERY", f"第{number}次修订：未发出{row.unissued}，收回{row.recovered}，余{remaining}。{row.closed_reason or ''}")
    if remaining and changed and not issued and order.chief_appraiser_user_id:
        remind(db, order, user, order.chief_appraiser_user_id, "确认旧件处置", f"第{number}次修订尚有{remaining}份未收齐")
    db.commit()
    return {"remaining": remaining}


@router.put("/{work_order_id}/{number}/disposition")
def approve_disposition(work_order_id: int, number: int, payload: Decision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order, row, prior = recovery_context(db, work_order_id, number, user)
    if user.id != order.chief_appraiser_user_id:
        raise HTTPException(403, "仅本轮签发人可确认旧件处置")
    if (order.report_round != number or issuance(db, order.id, number)
            or order.signoff_status not in {"REVIEWING", "APPROVED"}
            or (row.unissued, row.recovered) != (payload.unissued, payload.recovered) or not outstanding(row, prior)):
        raise HTTPException(409, "请刷新并核对本轮未收齐数量")
    row.disposition, row.approved_by = payload.disposition, user.id
    log(db, order, user, "REPORT_RECOVERY_DISPOSITION", f"第{number}次修订：{row.disposition}")
    db.commit()
    return {"message": "已确认原件处置意见"}


@router.get("/{work_order_id}")
def history(work_order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order = order_for(db, work_order_id, user)
    revisions = {r.round_no: r for r in db.query(ReportRevision).filter_by(work_order_id=order.id)}
    names = {}
    def name(user_id):
        if user_id and user_id not in names:
            actor = db.get(User, user_id)
            names[user_id] = actor.real_name if actor else str(user_id)
        return names.get(user_id)
    recovery_actions = {'REPORT_RECOVERY', 'REPORT_RECOVERY_DISPOSITION'}
    recovery_logs = db.query(WorkflowLog).filter(WorkflowLog.work_order_id == order.id,
        WorkflowLog.action_type.in_(recovery_actions)).order_by(WorkflowLog.id).all()
    items = []
    for number in range(order.report_round + 1):
        start, end = revisions.get(number), revisions.get(number + 1)
        issued = issuance(db, order.id, number)
        if not start and not issued:
            continue
        def records(model):
            return round_records(db, model, order.id, start, end)
        recovery = None
        if start:
            prior = issuance(db, order.id, number - 1)
            recovery = dict(total=prior.copy_count, unissued=start.unissued, recovered=start.recovered,
                            remaining=outstanding(start, prior), disposition=start.disposition,
                            approved_by=name(start.approved_by), closed_reason=start.closed_reason)
        events = [entry for entry in records(WorkflowLog) if entry.action_type in {'APPROVE_SIGNOFF', 'ARCHIVE_FINALIZE'}]
        events.extend(entry for entry in recovery_logs if (entry.remark or '').startswith(f'第{number}次修订：'))
        signers = end.prior_signers if end else signatures(order)
        items.append(dict(number=number, paper_no=issued.paper_report_no if issued else prior.paper_report_no,
            issued_at=issued.printed_at if issued else None, issued=bool(issued),
            copies=issued.copy_count if issued else None, printer=name(issued.handled_by) if issued else None,
            feedback=start.feedback if start else None, changes=start.changes if start else None,
            evidence_file_id=start.evidence_file_id if start else None, recovery=recovery,
            archived_at=signers.get('archived_at') if end else db.get(Project, order.project_id).archived_at,
            signers=[s for s in (signers["signer_one"], signers["signer_two"]) if s],
            reviews=[dict(stage=r.review_round, action=r.action, by=name(r.reviewer_user_id), text=r.comment, at=r.acted_at) for r in records(ReviewRecord)],
            files=[dict(id=f.id, name=f.origin_file_name, stage=f.business_stage, category=f.file_category)
                   for f in records(WorkOrderFile) if f.file_category in {"REPORT_SCAN", "REPORT_ZIP", "FORMAL_REPORT", "REVIEW_REPLY",
                        "REVIEW_OPINION", "FINAL_CONTRACT_SCAN", "EXTERNAL_AUDIT_OPINION", "EXTERNAL_AUDIT_REPLY", "EXTERNAL_REVIEW_OPINION"}
                   or (f.business_stage == "ARCHIVE" and f.file_category != "OPERATION_WORKPAPER")],
            mailing=[dict(receiver=m.receiver_name, express=m.express_no, at=m.created_at, status=m.status) for m in records(ReportMailingRecord)],
            events=[dict(action=l.action_type, text=l.remark, by=name(l.operator_user_id), at=l.created_at)
                    for l in sorted(events, key=lambda e: e.id)]))
    return dict(round_no=order.report_round, items=items, leader=order.project_leader_id == user.id,
                can_start=order.current_status in ISSUED_STATES and bool(items and items[-1]["issued"]) and user.id == order.project_leader_id,
                can_approve=user.id == order.chief_appraiser_user_id and order.signoff_status in {"REVIEWING", "APPROVED"})
