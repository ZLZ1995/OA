from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.print_room_record import PrintRoomRecord
from app.models.report_mailing_record import ReportMailingRecord
from app.models.report_revision import ReportRevision
from app.models.review_record import ReviewRecord
from app.models.work_order_file import WorkOrderFile
from app.models.workflow_log import WorkflowLog

ISSUED_STATES = {
    "PAPER_REPORT_ISSUED", "REPORT_MAILING", "REPORT_MAILING_COMPLETED",
    "WAIT_ARCHIVE_SUBMIT", "ARCHIVE_REVIEWING", "ARCHIVE_REJECTED", "ARCHIVED",
}
BOUNDARIES = {
    WorkOrderFile: "prior_file_id", ReviewRecord: "prior_review_id",
    ReportMailingRecord: "prior_mail_id", WorkflowLog: "prior_log_id",
}


def in_current_round(model, order_id):
    boundary = getattr(ReportRevision, BOUNDARIES[model])
    cutoff = select(func.coalesce(func.max(boundary), 0)).where(
        ReportRevision.work_order_id == order_id
    ).scalar_subquery()
    return model.id > cutoff


def round_records(db, model, order_id, start, end):
    query = db.query(model).filter_by(work_order_id=order_id)
    boundary = BOUNDARIES[model]
    if start:
        query = query.filter(model.id > getattr(start, boundary))
    if end:
        query = query.filter(model.id <= getattr(end, boundary))
    return query.order_by(model.id).all()


def issuance(db, order_id, number):
    return db.query(PrintRoomRecord).filter_by(work_order_id=order_id, report_round=number).first()


def revision(db, order, number):
    return db.query(ReportRevision).filter_by(work_order_id=order.id, round_no=number).first()


def outstanding(row, printed):
    return printed.copy_count - (row.unissued or 0) - (row.recovered or 0)


def verify_reissue(db, order, paper_no):
    if not order.report_round:
        return
    prior = issuance(db, order.id, order.report_round - 1)
    row = revision(db, order, order.report_round)
    if not prior or not row or paper_no != prior.paper_report_no:
        raise HTTPException(409, "修订重出须沿用原纸质报告编号")
    if row.unissued is None or (outstanding(row, prior) and (not row.approved_by or row.approved_by != order.chief_appraiser_user_id)):
        raise HTTPException(409, "请先核实旧件数量，未收齐时需本轮签发人确认处置意见")
    scan = db.query(WorkOrderFile.id).filter_by(work_order_id=order.id, file_category="REPORT_SCAN",
                                               is_current=True).filter(in_current_round(WorkOrderFile, order.id)).first()
    signoff = db.query(WorkflowLog.id).filter_by(work_order_id=order.id, action_type='APPROVE_SIGNOFF').filter(
        in_current_round(WorkflowLog, order.id)).first()
    if not scan or not signoff or order.signoff_status != "APPROVED":
        raise HTTPException(409, "请完成本轮签发并上传本轮报告扫描件")


def signatures(order):
    return {"signer_one": order.signer_one, "signer_two": order.signer_two,
            "chief_id": order.chief_appraiser_user_id}


def freeze_report_files(db, order, boundary):
    # Contract originals and operation workpapers have their own independent lifecycles.
    rows = db.query(WorkOrderFile).filter(
        WorkOrderFile.work_order_id == order.id, WorkOrderFile.id <= boundary,
        (WorkOrderFile.business_stage.startswith("REVIEW_")) |
        (WorkOrderFile.business_stage == "ARCHIVE") |
        WorkOrderFile.file_category.in_(["REPORT_ZIP", "REPORT_SCAN", "FORMAL_REPORT", "FINAL_CONTRACT_SCAN"]),
    ).all()
    for file in rows:
        if file.file_category == "FINAL_CONTRACT_SCAN" and file.business_stage != "ARCHIVE" and file.is_current:
            # Reference the same immutable bytes, so the revised project can reuse its contract.
            db.add(WorkOrderFile(work_order_id=order.id, file_category=file.file_category,
                business_stage=file.business_stage, version_no=file.version_no + 1, is_current=True,
                origin_file_name=file.origin_file_name, storage_key=file.storage_key, file_size=file.file_size,
                uploaded_by=file.uploaded_by, uploaded_at=file.uploaded_at,
                source_type="REVISION_COPY", source_file_id=file.id, locked=False))
        file.locked = True
        file.is_current = False
