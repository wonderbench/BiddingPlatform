"""标书审核持久化模型。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AuditProject(Base):
    __tablename__ = "audit_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 来自写标项目时指向 projects.id；招文 Markdown 走文本引用，不复制文件
    source_project_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tender_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    tender_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    bid_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    bid_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    check_types_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    framework_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    framework_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    framework_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tender_text_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    bid_text_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    report_docx_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    extract_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    check_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    report_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AuditFinding(Base):
    __tablename__ = "audit_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("audit_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, nullable=False)
    chapter_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
