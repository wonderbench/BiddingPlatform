"""章节正文持久化。"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Chapter(Base):
    __tablename__ = "chapters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    outline_node_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("outline_nodes.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="empty")
    model_used: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # 最近一次生成命中的知识库 [{id,title},…]，不落摘录全文（与证据表双写）
    knowledge_hits_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 最近一次生成无强相关片段时的原因（selected/auto）；有注入时清空
    knowledge_unused_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 事实表变更后需复核；导入成稿锁定的章节 AI 默认跳过
    content_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locked_from_proposal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChapterImageRef(Base):
    """章节正文引用的图库图片（删除保护与导出预检）。"""

    __tablename__ = "chapter_image_refs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    chapter_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chapters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    image_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("gallery_images.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    alt: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ChapterKnowledgeEvidence(Base):
    """章节生成实际注入的知识片段证据（与正文同事务发布）。"""

    __tablename__ = "chapter_knowledge_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    chapter_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chapters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    chapter_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 资料删除后仍可解释历史稿：SET NULL + 标题/摘录快照
    knowledge_item_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("knowledge_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    knowledge_title_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    chunk_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    heading_path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    retrieval_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    item_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    excerpt_text: Mapped[str] = mapped_column(Text, nullable=False)
    excerpt_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retriever_version: Mapped[str] = mapped_column(String(32), nullable=False)
    knowledge_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProposalPendingSection(Base):
    """已有方案导入后未映射到目录叶子的章节，待用户挂接或丢弃。"""

    __tablename__ = "proposal_pending_sections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
