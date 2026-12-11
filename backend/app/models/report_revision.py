from sqlalchemy import ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ReportRevision(Base, TimestampMixin):
    __tablename__ = "report_revisions"
    __table_args__ = (UniqueConstraint("work_order_id", "round_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), index=True)
    round_no: Mapped[int] = mapped_column(Integer)
    started_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    feedback: Mapped[str] = mapped_column(Text)
    changes: Mapped[str] = mapped_column(Text)
    evidence_file_id: Mapped[int | None] = mapped_column(ForeignKey("work_order_files.id"))
    prior_signers: Mapped[dict] = mapped_column(JSON)
    prior_status: Mapped[str] = mapped_column(String(64))
    prior_file_id: Mapped[int] = mapped_column(Integer)
    prior_review_id: Mapped[int] = mapped_column(Integer)
    prior_mail_id: Mapped[int] = mapped_column(Integer)
    prior_log_id: Mapped[int] = mapped_column(Integer)
    unissued: Mapped[int | None] = mapped_column(Integer)
    recovered: Mapped[int | None] = mapped_column(Integer)
    disposition: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_reason: Mapped[str | None] = mapped_column(Text)
