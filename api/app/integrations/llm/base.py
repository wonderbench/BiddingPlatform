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
    """LLM 调用失败，可转为 Job 终端错误文案。

    status/code/param：可选结构化诊断（如 HTTP 400、unsupported_parameter、thinking），
    供能力降级精确判断；既有 LlmError(message) 调用不受影响。
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        param: str | None = None,
    ) -> None:
        self.message = message
        self.status = status
        self.code = code
        self.param = param
        super().__init__(message)


class LlmCancelled(LlmError):
    """流式读取过程中协作取消；关闭上游 SSE，勿走能力降级重试。"""

    def __init__(self, message: str = "用户取消") -> None:
        super().__init__(message, code="cancelled")
