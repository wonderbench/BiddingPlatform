"""图片库枚举。"""

from enum import StrEnum


class GalleryImageStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"


class GalleryScope(StrEnum):
    """图库作用域：系统预置只读；用户图库可读写。"""

    USER = "user"
    SYSTEM = "system"


class DiagramStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    MODIFIED = "modified"


class DiagramIdempotencyStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"


class ImageSort(StrEnum):
    RECENT = "recent"
    NAME = "name"
