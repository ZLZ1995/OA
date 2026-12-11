from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text

from app.api.v1 import report_revisions as api
from app.api.v1.workbench import get_workbench
from app.models.project import Project
from app.models.archive import Archive
from app.models.operation_workpaper import OperationWorkpaperReview
from app.api.v1.print_room import issue_paper_report
from app.api.v1.report_mailing import submit_report_mailing, submit_report_mailing_express, confirm_report_mailing
from app.api.v1.reviews import decide_review, route_approved_review, submit_review
from app.api.v1.signoff import enter_signoff_review, approve_signoff, EnterSignoffReviewRequest, SignoffApproveRequest
from app.db.report_rounds import upgrade_report_rounds
from app.models.print_room_record import PrintRoomRecord
from app.models.report_mailing_record import ReportMailingRecord
from app.models.review_record import ReviewRecord
from app.models.work_order_file import WorkOrderFile
from app.schemas.print_room import IssuePaperReportRequest
from app.schemas.report_mailing import ReportMailingSubmitRequest, ReportMailingExpressRequest, ReportMailingDecisionRequest
from app.schemas.review import ReviewSubmitRequest, ReviewApprovalRoutingRequest, ReviewDecisionRequest
from test_signoff_flow_scenarios import _build_session, _seed_bundle, _seed_role, _seed_user


def test_migrate_legacy_issue_and_repeat_startup():
    with create_engine("sqlite://").begin() as conn:
        conn.execute(text("CREATE TABLE work_orders (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE print_room_records (id INTEGER PRIMARY KEY, work_order_id INTEGER UNIQUE, copy_count INTEGER)"))
        conn.execute(text("INSERT INTO print_room_records VALUES (1, 1, 4)"))
        upgrade_report_rounds(conn)
        upgrade_report_rounds(conn)
        conn.execute(text("INSERT INTO print_room_records VALUES (2, 1, 2, 1)"))
        assert conn.execute(text("SELECT report_round, copy_count FROM print_room_records ORDER BY id")).all() == [(0, 4), (1, 2)]
        assert inspect(conn).get_unique_constraints("print_room_records")[0]["column_names"] == ["work_order_id", "report_round"]


def test_two_revisions_keep_first_issue_and_require_fresh_approvals():
    db = _build_session()
    leader, member, first, second, third, order = _seed_bundle(db, "非国有资产评估业务")
    chief = _seed_user(db, "chief", "Chief", [_seed_role(db, "CHIEF_APPRAISER_ZQ", "中勤首席评估师")])
    printer = _seed_user(db, "printer", "Printer", [_seed_role(db, "PRINT_ROOM", "文印室")])
    order.current_status = "REPORT_MAILING"
    order.print_room_handler_id = printer.id
    now = datetime.now(timezone.utc)
    db.add(PrintRoomRecord(work_order_id=order.id, handled_by=printer.id, paper_report_no="R-001", copy_count=4, printed_at=now))
    db.add(ReportMailingRecord(work_order_id=order.id, project_id=order.project_id, action_type="PRINT_ROOM_SUBMIT_EXPRESS",
                               operator_user_id=printer.id, receiver_name="首版收件人", express_no="OLD", status="PRINT_ROOM_DONE"))
    db.add(ReviewRecord(work_order_id=order.id, review_round="THIRD", reviewer_user_id=third.id, action="APPROVE", acted_at=now))
    db.commit()
    start = api.StartRevision(from_round=0, feedback="客户来函", changes="调整正文")
    with pytest.raises(HTTPException, match="仅本项目负责人"):
        api.start_revision(order.id, start, db, member)
    api.start_revision(order.id, start, db, leader)
    with pytest.raises(HTTPException, match="最新已出具"):
        api.start_revision(order.id, start, db, leader)
    with pytest.raises(HTTPException):
        confirm_report_mailing(order.id, ReportMailingDecisionRequest(), db, leader)
    original = db.query(WorkOrderFile).filter_by(file_category="REPORT_ZIP").one()
    assert original.locked and not original.is_current
    submit = ReviewSubmitRequest(work_order_id=order.id, review_round="FIRST", reviewer_user_id=first.id)
    with pytest.raises(HTTPException, match="待审报告资料包"):
        submit_review(submit, db, leader)
    def add_file(stage, category, filename):
        db.add(WorkOrderFile(work_order_id=order.id, file_category=category, business_stage=stage,
                             version_no=1, origin_file_name=filename, storage_key=filename,
                             uploaded_by=leader.id, uploaded_at=now, is_current=True))
        db.commit()
    add_file("REVIEW_FIRST", "REPORT_ZIP", "revised.zip")
    submit_review(submit, db, leader)
    api.record_recovery(order.id, 1, api.Recovery(unissued=1, recovered=2), db, leader)
    for stage, reviewer, following in [("FIRST", first, second), ("SECOND", second, third), ("THIRD", third, None)]:
        roles = {stage + "_REVIEWER"}
        decide_review(ReviewDecisionRequest(work_order_id=order.id, review_round=stage, action="APPROVE"), db, reviewer, roles)
        if following:
            route_approved_review(ReviewApprovalRoutingRequest(work_order_id=order.id, review_round=stage,
                route_mode="REVIEWER_SELECT_NEXT", reviewer_user_id=following.id), db, reviewer, roles)
    assert order.current_status == "WAIT_OWNER_SIGNOFF_UPLOAD"
    enter_signoff_review(order.id, EnterSignoffReviewRequest(formal_report_count=2, signer_one="甲", signer_two="乙"), db, leader, {"PROJECT_LEADER"})
    approve_signoff(order.id, SignoffApproveRequest(print_room_handler_id=printer.id), db, chief, {"CHIEF_APPRAISER_ZQ"})
    add_file("REPORT_SCAN", "REPORT_SCAN", "revised.pdf")
    issue = IssuePaperReportRequest(work_order_id=order.id, paper_report_no="R-001", copy_count=2, report_round=1)
    with pytest.raises(HTTPException, match="未收齐"):
        issue_paper_report(issue, db, printer, {"PRINT_ROOM"})
    decision = api.Decision(unissued=1, recovered=2, disposition="客户书面确认旧件停用，继续追收")
    with pytest.raises(HTTPException, match="仅本轮签发人"):
        api.approve_disposition(order.id, 1, decision, db, leader)
    api.approve_disposition(order.id, 1, decision, db, chief)
    with pytest.raises(HTTPException, match="沿用"):
        issue_paper_report(issue.model_copy(update={"paper_report_no": "R-002"}), db, printer, {"PRINT_ROOM"})
    issue_paper_report(issue, db, printer, {"PRINT_ROOM"})
    mailing = ReportMailingSubmitRequest(receiver_name="新版收件人", receiver_address="地址", receiver_phone="123")
    with pytest.raises(HTTPException):
        submit_report_mailing(order.id, mailing, db, leader)
    submit_report_mailing(order.id, mailing.model_copy(update={"report_round":1}), db, leader)
    submit_report_mailing_express(order.id, ReportMailingExpressRequest(report_round=1, express_no="NEW"), db, printer)
    confirm_report_mailing(order.id, ReportMailingDecisionRequest(report_round=1), db, leader)
    api.start_revision(order.id, start.model_copy(update={"from_round":1}), db, leader)
    assert any(task.number == 1 for task in get_workbench(db, leader).recovery_tasks)
    api.record_recovery(order.id, 1, api.Recovery(unissued=1, recovered=3), db, leader)
    assert not any(task.number == 1 for task in get_workbench(db, leader).recovery_tasks)
    history = api.history(order.id, db, leader)["items"]
    assert [r["copies"] for r in history] == [4, 2, None]
    assert [r["paper_no"] for r in history] == ["R-001"] * 3
    assert history[0]["mailing"][-1]["express"] == "OLD" and history[1]["mailing"][-1]["express"] == "NEW"
    assert history[1]["recovery"]["remaining"] == 0
    assert [r["stage"] for r in history[1]["reviews"] if r["action"] == "APPROVE"] == ["FIRST", "SECOND", "THIRD"]
    assert history[2]["reviews"] == [] and history[2]["mailing"] == []
    assert not any(event["action"] == "REPORT_RECOVERY" for event in history[2]["events"])


def test_archived_project_keeps_first_archive_and_reopens_workpapers():
    db = _build_session()
    leader, _, _, _, _, order = _seed_bundle(db, "非国有资产评估业务")
    project = db.get(Project, order.project_id)
    now = datetime.now(timezone.utc)
    project.archived_at = now
    order.current_status = "ARCHIVED"
    archive = Archive(work_order_id=order.id, archived_by=leader.id, archive_no="ARCH-01", archive_at=now)
    papers = OperationWorkpaperReview(work_order_id=order.id, status="APPROVED", revision=4)
    db.add_all([archive, papers, PrintRoomRecord(work_order_id=order.id, handled_by=leader.id,
                paper_report_no="R-100", copy_count=1, printed_at=now)])
    db.commit()
    api.start_revision(order.id, api.StartRevision(from_round=0, feedback="反馈", changes="修改"), db, leader)
    assert order.current_status == "WAIT_FIRST_REVIEW_SUBMIT" and project.archived_at is None
    assert archive.archive_no == "ARCH-01" and archive.archive_at is not None
    assert papers.status == "WAIT_SECOND_REVIEW" and papers.revision == 5
    assert api.history(order.id, db, leader)["items"][0]["archived_at"]
