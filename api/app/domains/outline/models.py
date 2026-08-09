"""目录节点与编写方向持久化。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OutlineNode(Base):
    __tablename__ = "outline_nodes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("outline_nodes.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    target_words: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    word_length_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # L1 与 OutlineDirection.chapter_key 对齐；子节点可空
    chapter_key: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    score_refs_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Step4 段落设置：图表/风格/方向等，JSON 字符串
    write_meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 章节知识策略：inherit | selected | none
    knowledge_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="inherit")


class OutlineNodeKnowledgeRef(Base):
    """章节选定知识资料（selected 模式白名单）。"""

    __tablename__ = "outline_node_knowledge_refs"

    outline_node_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("outline_nodes.id", ondelete="CASCADE"),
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


class OutlineDirection(Base):
    """章级编写方向（Step3 左栏）；与预览树分表。"""

    __tablename__ = "outline_directions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    catalog_style: Mapped[str | None] = mapped_column(String(32), nullable=True)
    catalog_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_require: Mapped[str | None] = mapped_column(Text, nullable=True)
    preview_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 与 L1 OutlineNode.chapter_key 稳定绑定；生成时分配，禁止仅靠 sort/标题
    chapter_key: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)


class ProjectOutlineWriteLock(Base):
    """项目级目录写资源锁：同项目同时仅一条 mutating Job。"""

    __tablename__ = "project_outline_write_locks"

    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
