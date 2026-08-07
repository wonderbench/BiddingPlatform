"""企业信息持久化模型。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EnterpriseProfile(Base):
    __tablename__ = "enterprise_profiles"

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    basic_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    certificates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    personnel_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    performance_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    finance_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
