from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.models.project import Project
from app.models.project_conflict import ProjectConflictRecord, ProjectConflictSnapshot
from app.models.project_handover import ProjectConflictEvaluation
from app.models.user import User
from app.models.work_order import WorkOrder
from app.models.work_order_file import WorkOrderFile
from app.services.project_flow import get_project_leader_display_name

COMPANY_SUFFIXES = [
    "有限责任公司",
    "股份有限公司",
    "集团有限公司",
    "实业有限公司",
    "有限公司",
    "股份公司",
    "合伙企业",
    "特殊普通合伙",
    "普通合伙",
    "有限合伙",
]


def normalize_client_name(name: str | None) -> str:
    text = (name or "").strip()
    for suffix in COMPANY_SUFFIXES:
        text = text.replace(suffix, "")
    ignored = set("（）()【】[]-—·.,，。、 ")
    return "".join(ch for ch in text if not ch.isspace() and ch not in ignored)


def _normalized_text(value: str | None) -> str:
    return "".join(c.lower() for c in unicodedata.normalize("NFKC", value or "") if c.isalnum())


def clients_match(left: str, right: str) -> bool:
    left, right = _normalized_text(left), _normalized_text(right)
    if not left or not right:
        return False
    if left == right:
        return True
    # Ordered similarity: four scattered common characters are not identity evidence.
    match = SequenceMatcher(None, left, right, autojunk=False)
    return match.ratio() >= 0.90 and match.find_longest_match().size >= 4


def _explicit_target(snapshot) -> tuple[str, str] | None:
    """Extract only explicit title structures; ambiguity must retain the review lock."""
    title = _normalized_text(snapshot.project_name)
    client = _normalized_text(snapshot.client_name)
    if client and title.startswith(client):
        title = title[len(client):]
    # Holding subjects may be companies or people. Anchor at the economic action
    # so the client's own name and generic appraisal wording do not dominate.
    scope = re.split(r"涉及|事宜所涉及|事宜所涉", title)[-1]
    if len(re.findall(r"有限责任公司|股份有限公司|有限公司|合伙企业|景区", scope)) > 1:
        return None
    holder = re.search(r"(?:^|为)(.+?)(?:持有|所有)的?", scope)
    if holder and not re.search(r"拟|收购|转让|出资|评估|及|与|和", holder.group(1)):
        return "holder", normalize_client_name(holder.group(1))
    company = re.match(r"(.+?(?:有限责任公司|股份有限公司|有限公司|合伙企业))", scope)
    if company and scope != title:
        return "company", normalize_client_name(company.group(1))
    scenic = re.search(r"(?:拟)?(?:转让|收购)(.+?景区)", title)
    if scenic:
        return "scenic", scenic.group(1)
    return None


def is_suspected_duplicate(left, right) -> bool:
    if not clients_match(left.normalized_client_name, right.normalized_client_name):
        return False
    a, b = _explicit_target(left), _explicit_target(right)
    if a and b and a[0] == b[0]:
        # Near spellings, abbreviations and overlapping scopes remain suspicious.
        x, y = a[1], b[1]
        if x and y and x not in y and y not in x:
            if SequenceMatcher(None, x, y, autojunk=False).ratio() < 0.85:
                return False
    return True


def get_unresolved_conflicts(db: Session, project_id: int) -> list[ProjectConflictRecord]:
    rows = (
        db.query(ProjectConflictRecord)
        .filter(
            ProjectConflictRecord.status.in_(["PENDING", "CONFIRMED"]),
            or_(ProjectConflictRecord.project_a_id == project_id, ProjectConflictRecord.project_b_id == project_id),
        )
        .order_by(ProjectConflictRecord.id.desc())
        .all()
    )
    result = []
    for row in rows:
        a, b = db.get(Project, row.project_a_id), db.get(Project, row.project_b_id)
        if not a or not b or a.deleted_at or b.deleted_at:
            continue
        if row.status == "CONFIRMED" and row.kept_project_id == project_id:
            continue
        evaluation = db.query(ProjectConflictEvaluation).filter_by(conflict_id=row.id).first()
        if row.status == "PENDING" and evaluation:
            sa, sb = db.get(ProjectConflictSnapshot, row.snapshot_a_id), db.get(ProjectConflictSnapshot, row.snapshot_b_id)
            if sa and sb and not _evaluation_matches(evaluation, sa, sb):
                continue
        result.append(row)
    return result


def _evidence(a, b, *, legacy=False):
    data = [{"project_id": s.project_id, "client": s.normalized_client_name,
             "amount": str(s.project_amount), "base_date": str(s.valuation_base_date)}
            for s in sorted((a, b), key=lambda s: s.project_id)]
    if not legacy:
        for item, snapshot in zip(data, sorted((a, b), key=lambda s: s.project_id)):
            item["project_name"] = _normalized_text(snapshot.project_name)
    evidence = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(evidence.encode()).hexdigest(), evidence


def _evaluation_matches(evaluation, a, b):
    # Existing decisions did not capture titles: keep them effective until an
    # existing evidence field changes. Never silently release legacy locks.
    legacy = all("project_name" not in item for item in json.loads(evaluation.evidence))
    return _evidence(a, b, legacy=legacy)[0] == evaluation.fingerprint


def is_current_conflict(db: Session, record: ProjectConflictRecord) -> bool:
    evaluation = db.query(ProjectConflictEvaluation).filter_by(conflict_id=record.id).first()
    if not evaluation:
        return True
    a = db.get(ProjectConflictSnapshot, record.snapshot_a_id)
    b = db.get(ProjectConflictSnapshot, record.snapshot_b_id)
    return bool(a and b and _evaluation_matches(evaluation, a, b))


def bootstrap_legacy_conflicts(db: Session) -> None:
    """Capture legacy decisions before mutable snapshots change; retain old records."""
    pairs = db.query(ProjectConflictRecord.project_a_id, ProjectConflictRecord.project_b_id).distinct().all()
    for left, right in pairs:
        if db.query(ProjectConflictEvaluation.id).filter_by(project_a_id=left, project_b_id=right).first():
            continue
        rows = db.query(ProjectConflictRecord).filter_by(project_a_id=left, project_b_id=right).order_by(ProjectConflictRecord.id.desc()).all()
        decisions = [r for r in rows if r.decided_at]
        record = max(decisions, key=lambda r: (r.decided_at, r.id)) if decisions else rows[0]
        a, b = db.get(ProjectConflictSnapshot, record.snapshot_a_id), db.get(ProjectConflictSnapshot, record.snapshot_b_id)
        if not a or not b:
            continue
        fingerprint, evidence = _evidence(a, b)
        try:
            with db.begin_nested():
                db.add(ProjectConflictEvaluation(project_a_id=left, project_b_id=right,
                        fingerprint=fingerprint, evidence=evidence, conflict_id=record.id))
                db.flush()
        except IntegrityError:
            if db.query(ProjectConflictEvaluation.id).filter_by(project_a_id=left,
                    project_b_id=right, fingerprint=fingerprint).first():
                continue
            raise
        for duplicate in rows:
            if duplicate.id != record.id and duplicate.status == "PENDING":
                duplicate.status = "RESOLVED"
                duplicate.resolved_at = datetime.now()
                duplicate.resolve_comment = f"旧重复提醒归并，适用判定记录 #{record.id}"
                duplicate.decision = "SUPERSEDED"
    db.flush()


def assert_project_can_submit_review(db: Session, project: Project) -> None:
    if project.project_amount is None or project.project_amount < 0 or project.valuation_base_date is None:
        raise HTTPException(status_code=400, detail="请先在项目基本信息中填写项目金额和评估基准日")
    if project.duplicate_delete_required:
        raise HTTPException(status_code=400, detail="该项目已被管理员判定为重复项目，请先删除")
    if get_unresolved_conflicts(db, project.id):
        raise HTTPException(status_code=400, detail="该项目存在未处理的重复项目提醒，请等待管理员确认")


def _snapshot_payload(db: Session, project: Project, work_order: WorkOrder, uploaded_at: datetime) -> dict[str, object]:
    leader_name = db.query(User.real_name).filter(User.id == project.project_leader_id).scalar()
    creator = db.query(User).filter(User.id == project.business_user_id).first()
    return {
        "project_id": project.id,
        "work_order_id": work_order.id,
        "project_no": project.project_code,
        "project_name": project.project_name,
        "client_name": project.client_name,
        "normalized_client_name": normalize_client_name(project.client_name),
        "project_amount": float(project.project_amount or 0),
        "valuation_base_date": project.valuation_base_date,
        "project_leader_display_name": get_project_leader_display_name(project, leader_name) or "",
        "creator_user_id": project.business_user_id,
        "creator_username": creator.username if creator else None,
        "contract_uploaded_at": uploaded_at,
    }


def upsert_conflict_snapshot_and_detect(db: Session, project: Project, work_order: WorkOrder, uploaded_at: datetime) -> None:
    if project.project_amount is None or project.project_amount < 0 or project.valuation_base_date is None:
        return
    bootstrap_legacy_conflicts(db)
    payload = _snapshot_payload(db, project, work_order, uploaded_at)
    snapshot = db.query(ProjectConflictSnapshot).filter(ProjectConflictSnapshot.project_id == project.id).first()
    if snapshot:
        for key, value in payload.items():
            setattr(snapshot, key, value)
    else:
        snapshot = ProjectConflictSnapshot(**payload)
        db.add(snapshot)
        db.flush()

    existing_snapshots = (
        db.query(ProjectConflictSnapshot)
        .join(Project, Project.id == ProjectConflictSnapshot.project_id)
        .filter(
            ProjectConflictSnapshot.project_id != project.id,
            Project.deleted_at.is_(None),
            Project.duplicate_delete_required.is_(False),
            ProjectConflictSnapshot.project_amount == snapshot.project_amount,
            ProjectConflictSnapshot.valuation_base_date == snapshot.valuation_base_date,
        )
        .all()
    )
    for other in existing_snapshots:
        if not is_suspected_duplicate(snapshot, other):
            continue
        left_id, right_id = sorted([snapshot.project_id, other.project_id])
        fingerprint, evidence = _evidence(snapshot, other)
        evaluations = db.query(ProjectConflictEvaluation).filter_by(
            project_a_id=left_id, project_b_id=right_id).all()
        if any(_evaluation_matches(item, snapshot, other) for item in evaluations):
            continue
        try:
            with db.begin_nested():
                record = ProjectConflictRecord(
                    project_a_id=left_id,
                    project_b_id=right_id,
                    snapshot_a_id=snapshot.id if snapshot.project_id == left_id else other.id,
                    snapshot_b_id=snapshot.id if snapshot.project_id == right_id else other.id,
                    status="PENDING",
                )
                db.add(record)
                db.flush()
                db.add(ProjectConflictEvaluation(project_a_id=left_id, project_b_id=right_id,
                    fingerprint=fingerprint, evidence=evidence, conflict_id=record.id))
                db.flush()
        except IntegrityError:
            # A concurrent upload already registered this exact pair and evidence.
            if not db.query(ProjectConflictEvaluation.id).filter_by(project_a_id=left_id,
                    project_b_id=right_id, fingerprint=fingerprint).first():
                raise


def mark_project_duplicate_deleted(db: Session, project: Project) -> None:
    project.deleted_at = datetime.now()
    project.status = "DELETED"
    files = (
        db.query(WorkOrderFile)
        .join(WorkOrder, WorkOrder.id == WorkOrderFile.work_order_id)
        .filter(WorkOrder.project_id == project.id)
        .all()
    )
    for file_row in files:
        if file_row.storage_key:
            path = Path(file_row.storage_key)
            if not path.is_absolute():
                path = Path(settings.local_storage_dir) / file_row.storage_key
            try:
                if path.exists():
                    path.unlink()
            except Exception:
                pass
    conflicts = get_unresolved_conflicts(db, project.id)
    for conflict in conflicts:
        if conflict.delete_project_id == project.id or project.duplicate_delete_required:
            conflict.status = "RESOLVED"
            conflict.resolved_at = datetime.now()
