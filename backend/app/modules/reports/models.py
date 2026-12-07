from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    knowledge_test_id: Mapped[int] = mapped_column(ForeignKey("knowledge_tests.id"), unique=True)
    electronic_file_key: Mapped[str | None] = mapped_column(String(500))
    electronic_status: Mapped[str | None] = mapped_column(String(32))
    electronic_comment: Mapped[str | None] = mapped_column(Text)
    paper_status: Mapped[str | None] = mapped_column(String(32))
    paper_comment: Mapped[str | None] = mapped_column(Text)
    final_status: Mapped[str | None] = mapped_column(String(32))
    previous_teacher_name: Mapped[str | None] = mapped_column(String(255))


class ReportDecision(Base):
    """A single review decision retained until its report is deleted."""

    __tablename__ = "report_decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    version: Mapped[str] = mapped_column(String(16))
    approved: Mapped[bool] = mapped_column(Boolean)
    comment: Mapped[str | None] = mapped_column(Text)
