from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import SUPER_ADMIN_USERNAME, get_current_user, require_roles
from app.api.v1.contract_reviews import get_contract_review_status_display
from app.db.session import get_db
from app.models.contract_review_record import ContractReviewRecord
from app.models.contract import Contract
from app.models.print_room_record import PrintRoomRecord
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User
from app.services.report_revisions import issuance, verify_reissue
from app.services.contract_revision import lock_work_order, set_contract_status
from app.models.work_order import WorkOrder
from app.models.work_order_file import WorkOrderFile
from app.schemas.print_room import (
    ContractPrintRoomInfoResponse,
    IssueOfficialContractRequest,
    IssuePaperReportRequest,
    PrintRoomContractFileResponse,
    PrintRoomContractParticipant,
    PrintRoomInfoResponse,
    PrintRoomRecordResponse,
    PrintRoomRollbackRequest,
    PrintRoomAttachmentReturnRequest,
    TransferPrintRoomRequest,
)
from app.services.contract_print_room_flow import (
    STAMPED_CONTRACT_SCAN_FILE_CATEGORY,
    STAMPED_CONTRACT_SCAN_STAGE,
    get_contract_print_room_status,
    has_current_stamped_contract_scan,
)
from app.services.project_role_conflict_service import get_project_party_user_ids, validate_support_role_not_project_party
from app.services.project_flow import can_route_legacy_print_return
from app.services.workflow_log_service import create_workflow_log
from app.services.workflow_notification_service import send_workflow_notification
from app.workflows.states import WorkOrderStatus
from app.workflows.transitions import can_transit

router = APIRouter(prefix="/print-room", tags=["文印室"])

FINAL_CONTRACT_SCAN_FILE_CATEGORY = "FINAL_CONTRACT_SCAN"
FINAL_CONTRACT_SCAN_STAGE = "FINAL_CONTRACT_SCAN"


def _user_name(db: Session, user_id: int | None) -> str | None:
    if not user_id:
        return None
    return db.query(User.real_name).filter(User.id == user_id).scalar()


def _participant(db: Session, user_id: int | None) -> PrintRoomContractParticipant:
    return PrintRoomContractParticipant(user_id=user_id, user_name=_user_name(db, user_id))


def _is_admin(user: User) -> bool:
    return user.username == SUPER_ADMIN_USERNAME or any(item.role.code == "ADMIN" for item in user.roles)


def _serialize_contract_file(db: Session, row: WorkOrderFile) -> PrintRoomContractFileResponse:
    return PrintRoomContractFileResponse(
        id=row.id,
        origin_file_name=row.origin_file_name,
        file_size=row.file_size,
        uploaded_at=row.uploaded_at,
        uploaded_by_user_id=row.uploaded_by,
        uploaded_by_user_name=_user_name(db, row.uploaded_by),
        is_current=row.is_current,
    )


def _has_current_final_contract_scan(db: Session, work_order_id: int) -> bool:
    return db.query(WorkOrderFile.id).filter(
        WorkOrderFile.work_order_id == work_order_id,
        WorkOrderFile.file_category == FINAL_CONTRACT_SCAN_FILE_CATEGORY,
        WorkOrderFile.business_stage == FINAL_CONTRACT_SCAN_STAGE,
        WorkOrderFile.is_current.is_(True),
    ).first() is not None


def _has_current_stamped_contract_scan(db: Session, work_order_id: int) -> bool:
    return has_current_stamped_contract_scan(db, work_order_id)


def _ensure_project_operator(db: Session, work_order: WorkOrder, user_id: int) -> None:
    if work_order.project_leader_id == user_id or work_order.initiator_user_id == user_id:
        return
    is_member = db.query(ProjectMember.id).filter(
        ProjectMember.project_id == work_order.project_id,
        ProjectMember.user_id == user_id,
    ).first()
    if not is_member:
        raise HTTPException(status_code=403, detail="仅项目负责人、创建人或项目组成员可处理该流程")


def _ensure_print_room_handler(work_order: WorkOrder, current_user: User) -> None:
    if any(item.role.code == "ADMIN" for item in current_user.roles):
        return
    if work_order.print_room_handler_id != current_user.id:
        raise HTTPException(status_code=403, detail="仅当前文印室办理人员可处理")


def _advance_legacy_print_room_status(work_order: WorkOrder) -> None:
    if (
        work_order.current_status == WorkOrderStatus.THIRD_APPROVED_WAIT_PRINTROOM.value
        and work_order.signoff_status == "APPROVED"
        and work_order.print_room_handler_id
    ):
        work_order.current_status = WorkOrderStatus.PRINTROOM_PROCESSING.value
        work_order.current_handler_user_id = work_order.print_room_handler_id


@router.get("/work-orders/{work_order_id}", response_model=PrintRoomInfoResponse)
def get_print_room_info(
    work_order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> PrintRoomInfoResponse:
    work_order = db.query(WorkOrder).filter(WorkOrder.id == work_order_id).first()
    contract = db.query(Contract).filter(Contract.work_order_id == work_order_id).first()
    record = issuance(db, work_order_id, work_order.report_round) if work_order else None
    prior = issuance(db, work_order_id, work_order.report_round - 1) if work_order and work_order.report_round else None
    return PrintRoomInfoResponse(
        work_order_id=work_order_id,
        current_status=work_order.current_status if work_order else None,
        current_status_display=work_order.current_status if work_order else None,
        contract_no=contract.contract_no if contract else None,
        paper_report_no=record.paper_report_no if record else prior.paper_report_no if prior else None,
        copy_count=record.copy_count if record else None,
        formal_report_count=work_order.formal_report_count if work_order else None,
        remark=record.remark if record else None,
    )


@router.get("/contracts/work-orders/{work_order_id}", response_model=ContractPrintRoomInfoResponse)
def get_contract_print_room_info(
    work_order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ContractPrintRoomInfoResponse:
    work_order = db.query(WorkOrder).filter(WorkOrder.id == work_order_id).first()
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")

    contract_files = (
        db.query(WorkOrderFile)
        .filter(
            WorkOrderFile.work_order_id == work_order_id,
            WorkOrderFile.file_category == "CONTRACT_DRAFT",
            WorkOrderFile.is_current.is_(True),
        )
        .order_by(WorkOrderFile.version_no.desc())
        .all()
    )
    stamped_files = (
        db.query(WorkOrderFile)
        .filter(
            WorkOrderFile.work_order_id == work_order_id,
            WorkOrderFile.file_category == STAMPED_CONTRACT_SCAN_FILE_CATEGORY,
            WorkOrderFile.business_stage == STAMPED_CONTRACT_SCAN_STAGE,
            WorkOrderFile.is_current.is_(True),
        )
        .order_by(WorkOrderFile.version_no.desc())
        .all()
    )
    is_admin = any(item.role.code == "ADMIN" for item in current_user.roles)
    is_print_room_handler = bool(work_order.contract_print_assignee and work_order.contract_print_assignee == current_user.id)
    is_project_leader = work_order.project_leader_id == current_user.id
    current_status = work_order.current_status
    print_room_status = get_contract_print_room_status(db, work_order)
    return ContractPrintRoomInfoResponse(
        work_order_id=work_order_id,
        current_status=current_status,
        current_status_display=get_contract_review_status_display(current_status),
        print_room_status=print_room_status,
        print_room_status_display=get_contract_review_status_display(print_room_status),
        project_leader=_participant(db, work_order.project_leader_id),
        contract_reviewer=_participant(db, work_order.contract_reviewer_id),
        print_room_handler=_participant(db, work_order.contract_print_assignee),
        original_contract_files=[_serialize_contract_file(db, row) for row in contract_files],
        stamped_contract_scan_files=[_serialize_contract_file(db, row) for row in stamped_files],
        can_upload_scan=print_room_status == WorkOrderStatus.WAIT_PRINT_ROOM_PROCESS.value and (is_print_room_handler or is_admin),
        can_send_to_project_leader=print_room_status == WorkOrderStatus.WAIT_PRINT_ROOM_PROCESS.value and _has_current_stamped_contract_scan(db, work_order_id) and (is_print_room_handler or is_admin),
        can_return_to_print_room=print_room_status == WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM.value and (is_project_leader or is_admin),
        can_confirm_complete=print_room_status == WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM.value and (is_project_leader or is_admin),
    )


@router.post("/contracts/send-to-project-leader")
def send_contract_to_project_leader(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "ADMIN")),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not _is_admin(current_user) and work_order.contract_print_assignee != current_user.id:
        raise HTTPException(403, "仅当前合同文印人员可处理")
    if get_contract_print_room_status(db, work_order) != WorkOrderStatus.WAIT_PRINT_ROOM_PROCESS.value:
        raise HTTPException(status_code=400, detail="当前状态不可发送项目负责人")
    if not _has_current_stamped_contract_scan(db, work_order.id):
        raise HTTPException(status_code=400, detail="请先上传盖章扫描件后再发送")

    from_status = WorkOrderStatus.WAIT_PRINT_ROOM_PROCESS
    to_status = WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")
    if work_order.current_status == from_status.value:
        work_order.current_status = to_status.value
        work_order.current_handler_user_id = work_order.project_leader_id
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="SEND_TO_PROJECT_LEADER_CONFIRM",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.project_leader_id,
            action_name="SEND_TO_PROJECT_LEADER_CONFIRM",
            comment=payload.remark,
        )
    db.commit()
    return {"message": "已发送项目负责人确认"}


@router.post("/contracts/return-to-print-room")
def return_contract_to_print_room(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not payload.remark or not payload.remark.strip():
        raise HTTPException(status_code=400, detail="请输入退回原因")
    if not _is_admin(current_user) and work_order.project_leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="仅项目负责人可退回文印室")
    if get_contract_print_room_status(db, work_order) != WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM.value:
        raise HTTPException(status_code=400, detail="当前状态不可退回文印室")

    from_status = WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM
    to_status = WorkOrderStatus.WAIT_PRINT_ROOM_PROCESS
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")
    if work_order.current_status == from_status.value:
        work_order.current_status = to_status.value
        work_order.current_handler_user_id = work_order.contract_print_assignee
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="RETURN_TO_PRINT_ROOM",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project and work_order.contract_print_assignee:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.contract_print_assignee,
            action_name="RETURN_TO_PRINT_ROOM",
            comment=payload.remark,
        )
    db.commit()
    return {"message": "已退回文印室"}


@router.post("/contracts/confirm-complete")
def confirm_contract_complete(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not _is_admin(current_user) and work_order.project_leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="仅项目负责人可确认办结")
    if get_contract_print_room_status(db, work_order) != WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM.value:
        raise HTTPException(status_code=400, detail="当前状态不可确认办结")

    from_status = WorkOrderStatus.WAIT_PROJECT_LEADER_CONTRACT_CONFIRM
    to_status = WorkOrderStatus.CONTRACT_PROCESS_COMPLETED
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")
    if work_order.current_status == from_status.value:
        work_order.current_status = to_status.value
        work_order.current_handler_user_id = work_order.project_leader_id
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="CONFIRM_CONTRACT_COMPLETE",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    db.commit()
    return {"message": "合同流程已办结"}


@router.post("/contracts/reopen-review")
def reopen_contract_review(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not _is_admin(current_user) and work_order.project_leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="仅项目负责人可发起合同重新审核")
    if get_contract_print_room_status(db, work_order) != WorkOrderStatus.CONTRACT_PROCESS_COMPLETED.value:
        raise HTTPException(status_code=400, detail="合同流程未确认办结，不可重新审核")

    from_status = WorkOrderStatus.CONTRACT_PROCESS_COMPLETED
    to_status = WorkOrderStatus.WAIT_CONTRACT_REVIEW_SUBMIT
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")

    remark = payload.remark or "原合同作废，重新进入合同送审"
    set_contract_status(work_order, to_status.value, work_order.project_leader_id)
    db.query(WorkOrderFile).filter_by(work_order_id=work_order.id,
        file_category=STAMPED_CONTRACT_SCAN_FILE_CATEGORY, is_current=True).update({"is_current": False})
    db.add(ContractReviewRecord(work_order_id=work_order.id, project_id=work_order.project_id,
        action_type="REOPEN_CONTRACT_REVIEW", operator_user_id=current_user.id,
        reviewer_user_id=work_order.contract_reviewer_id or current_user.id, comment=remark))
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="REOPEN_CONTRACT_REVIEW",
        operator_user_id=current_user.id,
        remark=remark,
    )

    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project and work_order.contract_print_assignee:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.contract_print_assignee,
            action_name="REOPEN_CONTRACT_REVIEW",
            comment=f"{remark}。原合同作废，OA流程已重新进入合同送审环节。",
        )

    db.commit()
    return {"message": "已重新进入合同送审环节"}


@router.post("/transfer-print-room")
def transfer_to_print_room(
    payload: TransferPrintRoomRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("THIRD_REVIEWER", "ADMIN")),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if work_order.third_reviewer_id != current_user.id and not any(item.role.code == "ADMIN" for item in current_user.roles):
        raise HTTPException(status_code=403, detail="仅该项目三审老师可转发文印室")
    if WorkOrderStatus(work_order.current_status) != WorkOrderStatus.THIRD_APPROVED_WAIT_PRINTROOM:
        raise HTTPException(status_code=400, detail="当前状态不可转发文印室")
    if not work_order.signer_one or not work_order.signer_two or not work_order.formal_report_count:
        raise HTTPException(status_code=400, detail="请填写签字评估师和报告出具数量")
    if not _has_current_final_contract_scan(db, work_order.id):
        raise HTTPException(status_code=400, detail="请先上传合同扫描件后再转发文印室")
    validate_support_role_not_project_party(
        payload.handler_user_id,
        get_project_party_user_ids(db, work_order.project_id, work_order),
        "文印室办理人",
    )
    handler = db.query(User).filter(User.id == payload.handler_user_id, User.is_active.is_(True)).first()
    if not handler or not any(item.role.code == "PRINT_ROOM" for item in handler.roles):
        raise HTTPException(status_code=400, detail="请选择有效的文印室人员")

    from_status = WorkOrderStatus.THIRD_APPROVED_WAIT_PRINTROOM
    to_status = WorkOrderStatus.PRINTROOM_PROCESSING
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")
    work_order.current_status = to_status.value
    work_order.current_handler_user_id = payload.handler_user_id
    work_order.print_room_handler_id = payload.handler_user_id
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="TRANSFER_PRINTROOM",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=payload.handler_user_id,
            action_name="TRANSFER_PRINTROOM",
            comment=payload.remark,
        )
    db.commit()
    return {"message": "已转发文印室"}


@router.post("/rollback-third")
def rollback_to_third(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "THIRD_REVIEWER", "ADMIN")),
) -> dict[str, str]:
    return _return_print_work(db, current_user, payload, WorkOrderStatus.THIRD_REVIEWING,
                              "RETURNED_TO_THIRD", "ROLLBACK_THIRD", "已退回三审处理")


@router.post("/return-owner-upload")
def return_print_attachment(
    payload: PrintRoomAttachmentReturnRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "THIRD_REVIEWER", "ADMIN")),
) -> dict[str, str]:
    label = "报告附件" if payload.file_category == "FORMAL_REPORT" else "合同扫描件"
    return _return_print_work(db, current_user, payload, WorkOrderStatus.WAIT_OWNER_SIGNOFF_UPLOAD,
                              "REUPLOAD_" + payload.file_category, "PRINT_RETURN_OWNER_UPLOAD",
                              f"已退回项目负责人补传{label}")


def _return_print_work(db, current_user, payload, destination, signoff_status, action, message):
    order = lock_work_order(db, payload.work_order_id)
    if not order:
        raise HTTPException(404, "工单不存在")
    if not can_route_legacy_print_return(db, order, current_user):
        if not _is_admin(current_user) and not any(item.role.code == "PRINT_ROOM" for item in current_user.roles):
            raise HTTPException(403, "仅指定文印人员或该退回工单的当前三审办理人可操作")
        _ensure_print_room_handler(order, current_user)
    source = WorkOrderStatus(order.current_status)
    if source not in {WorkOrderStatus.PRINTROOM_PROCESSING, WorkOrderStatus.THIRD_APPROVED_WAIT_PRINTROOM}:
        raise HTTPException(409, "工单已流转，请刷新查看当前办理环节")
    if not can_transit(source, destination):
        raise HTTPException(400, "非法状态迁移")
    reason = (payload.remark or "").strip()
    if not reason:
        raise HTTPException(400, "请填写退回原因")
    receiver = order.third_reviewer_id if destination == WorkOrderStatus.THIRD_REVIEWING else order.project_leader_id
    if not receiver:
        raise HTTPException(409, "工单缺少目标办理人")
    order.current_status = destination.value
    order.current_handler_user_id = receiver
    order.print_room_handler_id = None
    order.signoff_status = signoff_status
    detail = f"{message}。原因：{reason}"
    create_workflow_log(db, work_order_id=order.id, from_status=source.value,
                        to_status=destination.value, action_type=action,
                        operator_user_id=current_user.id, remark=detail)
    project = db.query(Project).filter(Project.id == order.project_id).one()
    send_workflow_notification(db, project=project, work_order=order, sender_user=current_user,
                               receiver_user_id=receiver, action_name=action, comment=detail)
    db.commit()
    return {"message": message}


@router.post("/contract-error")
def mark_contract_error(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "ADMIN")),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    from_status = WorkOrderStatus(work_order.current_status)
    if from_status not in {WorkOrderStatus.PRINTROOM_PROCESSING, WorkOrderStatus.THIRD_APPROVED_WAIT_PRINTROOM}:
        raise HTTPException(status_code=400, detail="当前状态不可退回合同")
    to_status = WorkOrderStatus.WAIT_CONTRACT_REVIEW_SUBMIT
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")
    work_order.current_status = to_status.value
    work_order.current_handler_user_id = work_order.project_leader_id
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="CONTRACT_ERROR",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.project_leader_id,
            action_name="CONTRACT_ERROR",
            comment=payload.remark,
        )
    db.commit()
    return {"message": "已退回合同重新审核"}


@router.post("/report-error")
def report_error_to_print_room(
    payload: PrintRoomRollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PROJECT_LEADER", "PROJECT_MEMBER", "ADMIN")),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")
    if not any(item.role.code == "ADMIN" for item in current_user.roles):
        _ensure_project_operator(db, work_order, current_user.id)
    from_status = WorkOrderStatus(work_order.current_status)
    if from_status not in {WorkOrderStatus.PAPER_REPORT_ISSUED}:
        raise HTTPException(status_code=400, detail="当前状态不可退回文印室")
    to_status = WorkOrderStatus.PRINTROOM_PROCESSING
    work_order.current_status = to_status.value
    work_order.current_handler_user_id = work_order.print_room_handler_id
    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=to_status.value,
        action_type="REPORT_ERROR",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project and work_order.print_room_handler_id:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.print_room_handler_id,
            action_name="REPORT_ERROR",
            comment=payload.remark,
        )
    db.commit()
    return {"message": "已退回文印室"}


@router.post("/issue-official-contract")
def issue_official_contract(
    payload: IssueOfficialContractRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "ADMIN")),
) -> dict[str, str]:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")

    _ensure_print_room_handler(work_order, current_user)
    _advance_legacy_print_room_status(work_order)

    contract = db.query(Contract).filter(Contract.work_order_id == work_order.id).first()
    if not contract:
        contract = Contract(work_order_id=work_order.id)
        db.add(contract)

    contract.contract_no = payload.contract_no
    contract.status = "OFFICIAL_ISSUED"
    contract.issued_by = current_user.id
    contract.issued_at = datetime.now(timezone.utc)

    from_status = WorkOrderStatus(work_order.current_status)
    if from_status not in {WorkOrderStatus.PRINTROOM_PROCESSING, WorkOrderStatus.PAPER_REPORT_ISSUED}:
        raise HTTPException(status_code=400, detail="当前状态不可填写正式合同编号")

    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=from_status.value,
        action_type="ISSUE_OFFICIAL_CONTRACT",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )

    db.commit()
    return {"message": "已出具正式合同"}


@router.post("/issue-paper-report", response_model=PrintRoomRecordResponse)
def issue_paper_report(
    payload: IssuePaperReportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _: set[str] = Depends(require_roles("PRINT_ROOM", "ADMIN")),
) -> PrintRoomRecordResponse:
    work_order = lock_work_order(db, payload.work_order_id)
    if not work_order:
        raise HTTPException(status_code=404, detail="工单不存在")

    _ensure_print_room_handler(work_order, current_user)
    _advance_legacy_print_room_status(work_order)

    from_status = WorkOrderStatus(work_order.current_status)
    to_status = WorkOrderStatus.PAPER_REPORT_ISSUED
    if from_status != WorkOrderStatus.PRINTROOM_PROCESSING:
        raise HTTPException(status_code=400, detail="当前状态不可出具纸质报告")
    if not can_transit(from_status, to_status):
        raise HTTPException(status_code=400, detail="非法状态迁移")

    if payload.report_round != work_order.report_round:
        raise HTTPException(409, "报告轮次已变化，请刷新")
    verify_reissue(db, work_order, payload.paper_report_no)
    row = issuance(db, work_order.id, work_order.report_round)
    if not row:
        row = PrintRoomRecord(
            report_round=work_order.report_round,
            work_order_id=work_order.id,
            handled_by=current_user.id,
            paper_report_no=payload.paper_report_no,
            copy_count=payload.copy_count,
            printed_at=datetime.now(timezone.utc),
            remark=payload.remark,
        )
        db.add(row)
    else:
        row.handled_by = current_user.id
        row.paper_report_no = payload.paper_report_no
        row.copy_count = payload.copy_count
        row.printed_at = datetime.now(timezone.utc)
        row.remark = payload.remark

    work_order.current_status = WorkOrderStatus.PAPER_REPORT_ISSUED.value
    work_order.current_handler_user_id = work_order.project_leader_id

    create_workflow_log(
        db,
        work_order_id=work_order.id,
        from_status=from_status.value,
        to_status=WorkOrderStatus.PAPER_REPORT_ISSUED.value,
        action_type="ISSUE_PAPER_REPORT",
        operator_user_id=current_user.id,
        remark=payload.remark,
    )
    project = db.query(Project).filter(Project.id == work_order.project_id).first()
    if project:
        send_workflow_notification(
            db,
            project=project,
            work_order=work_order,
            sender_user=current_user,
            receiver_user_id=work_order.project_leader_id,
            action_name="ISSUE_PAPER_REPORT",
            comment=payload.remark,
        )

    db.commit()
    db.refresh(row)
    return PrintRoomRecordResponse.model_validate(row, from_attributes=True)
