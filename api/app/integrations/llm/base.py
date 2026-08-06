"""LLM 适配器公共类型。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


class LlmError(Exception):
    """LLM 调用失败，可转为 Job 终端错误文案。"""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)
