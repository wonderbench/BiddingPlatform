"""parse_results 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ParseResult(Base):
    __tablename__ = "parse_results"

    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    )
    overview_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    scores_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    veto_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # 工程量清单可读文本（启发式从表抽取；可空）
    boq_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 结构化清单行 JSON 数组（group/seq/name/...）；可空
    boq_items_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    markdown_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 对外草稿保存的单调版本；解析 Job 或人工编辑成功后递增。
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
