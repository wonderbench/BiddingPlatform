"""鉴权域枚举。"""

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    VIEWER = "viewer"
    WORKER = "worker"
