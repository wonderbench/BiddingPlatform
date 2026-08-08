"""目录节点与编写方向持久化。"""

from sqlalchemy import ForeignKey, Integer, String, Text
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
    score_refs_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Step4 段落设置：图表/风格/方向等，JSON 字符串
    write_meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)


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
