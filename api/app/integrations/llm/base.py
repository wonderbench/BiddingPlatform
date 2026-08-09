"""LLM 适配器公共类型。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class LlmUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    # DeepSeek V4 thinking 等：推理消耗；未返回时为 0
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class LlmResult:
    content: str
    usage: LlmUsage
    # Gate D 指标：毫秒；缺省 None 表示未采集
    ttft_ms: float | None = None
    duration_ms: float | None = None
    finish_reason: str | None = None
    retries: int = 0


class LlmError(Exception):
    """LLM 调用失败，可转为 Job 终端错误文案。"""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)
