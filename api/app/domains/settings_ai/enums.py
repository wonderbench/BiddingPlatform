"""AI 设置离散值。"""

from enum import StrEnum


class ProviderProtocol(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
