"""图片库枚举。"""

from enum import StrEnum


class GalleryImageStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"
