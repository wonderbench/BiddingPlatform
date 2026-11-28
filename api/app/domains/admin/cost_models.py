"""LLM 成本基线：模型单价与项目软预算（内部可见性，非计费）。"""

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class LlmModelPrice(Base):
    """按模型标识（小写、去空白）配置的单价，单位：元 / 1M tokens。"""

    __tablename__ = "llm_model_prices"

    model: Mapped[str] = mapped_column(String(128), primary_key=True)
    input_per_1m_cny: Mapped[float] = mapped_column(Float, nullable=False)
    output_per_1m_cny: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ProjectCostBudget(Base):
    """项目软预算（元）；仅用于报表标记，不阻断生成。"""

    __tablename__ = "project_cost_budgets"

    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    )
    budget_cny: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
