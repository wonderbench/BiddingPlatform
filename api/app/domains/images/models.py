"""图片库持久化模型。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ImageGallery(Base):
    __tablename__ = "image_galleries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # 系统图库 user_id 为空；用户图库指向 users.id
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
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


class GalleryImage(Base):
    __tablename__ = "gallery_images"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    gallery_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("image_galleries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 系统预置图可为空；用户上传图继承图库 owner
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ready")
    # 分类取自 FILES_ROOT/galleries/_system/{category}/ 子目录名；用户上传可为空
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # I2：用户可维护的说明；系统预置图只读
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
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


class GalleryImageTag(Base):
    """图片标签（已规范化：去空白、小写、去重）；按标签筛选走 tag 索引。"""

    __tablename__ = "gallery_image_tags"

    image_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("gallery_images.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)


class DiagramProject(Base):
    """可再编辑流程图项目；状态由源码与发布哈希派生。"""

    __tablename__ = "diagram_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    source_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    source_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    publish_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    published_source_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_source_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_image_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("gallery_images.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    published_gallery_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("image_galleries.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DiagramIdempotencyKey(Base):
    """流程图发布幂等记录；请求指纹防止同键异义。"""

    __tablename__ = "diagram_idempotency_keys"
    __table_args__ = (
        UniqueConstraint("user_id", "project_id", "key", name="uq_diagram_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("diagram_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    response_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
