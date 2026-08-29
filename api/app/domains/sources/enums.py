"""源文件类型。"""

from enum import StrEnum


class SourceKind(StrEnum):
    ORIGINAL = "original"
    MD = "md"
    ATTACH = "attach"
    ADDENDUM = "addendum"
