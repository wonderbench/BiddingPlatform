"""项目持久化模型。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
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
    # 项目显式引用的知识库条目 id 列表（JSON 数组；兼容窗双写）
    knowledge_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 项目默认知识策略：auto | selected | none
    knowledge_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    # 导出页偏好（ExportOptions JSON），刷新后回填
    export_prefs_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 目录树级乐观锁；不分散写进每一行 outline_nodes。
    outline_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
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


class ProjectKnowledgeRef(Base):
    """项目选定知识资料（selected 模式白名单）。"""

    __tablename__ = "project_knowledge_refs"
    __table_args__ = (Index("ix_project_knowledge_refs_item", "knowledge_item_id"),)

    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    )
    knowledge_item_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("knowledge_items.id", ondelete="CASCADE"),
        primary_key=True,
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    selected_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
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


class ProjectRevisionSnapshot(Base):
    """回退前不可变快照：规划/目录/正文 JSON，用于恢复而非硬丢失。"""

    __tablename__ = "project_revision_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_step: Mapped[str] = mapped_column(String(32), nullable=False)
    to_step: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProjectFact(Base):
    """证据化统一口径表：confirmed 才可入 Prompt；变更则标章节 stale。"""

    __tablename__ = "project_facts"
    __table_args__ = (UniqueConstraint("project_id", "fact_key", name="uq_project_facts_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fact_key: Mapped[str] = mapped_column(String(64), nullable=False)
    fact_value: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    source_anchor: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="extracted")
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="project")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_file_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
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


class ProjectFactCandidate(Base):
    """事实候选值：其他来源（补遗/重解析）与已确认值不一致时保留，待人工裁决。"""

    __tablename__ = "project_fact_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fact_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("project_facts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    candidate_value: Mapped[str] = mapped_column(String(2000), nullable=False)
    source_file_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="original")
    source_anchor: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
