"""项目持久化模型。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    biz_type: Mapped[str] = mapped_column(String(32), nullable=False, default="其他")
    # 仅「监理检测」使用：监理 / 检测 / 监测 / 组合
    biz_subtype: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # 仅「其他」使用：用户确认的具体类别，1–80 字
    biz_detail: Mapped[str | None] = mapped_column(String(80), nullable=True)
    appellation: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_step: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    parse_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 项目显式引用的知识库条目 id 列表（JSON 数组）
    knowledge_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 导出页偏好（ExportOptions JSON），刷新后回填
    export_prefs_json: Mapped[str | None] = mapped_column(Text, nullable=True)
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


class ProjectStepEvent(Base):
    """步骤前进/回退事件（追加写）。"""

    __tablename__ = "project_step_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_step: Mapped[str] = mapped_column(String(32), nullable=False)
    to_step: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
