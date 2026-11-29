"""LLM 协议分派唯一入口：业务域只依赖本模块，不按协议分支。

openai 分支按调用时属性查找 openai_compat.chat，保持既有测试 monkeypatch 入口有效。
"""

from __future__ import annotations

from typing import Any

from app.integrations.llm import anthropic_compat, openai_compat
from app.integrations.llm.base import LlmError, LlmResult

_ANTHROPIC = "anthropic"
_OPENAI = "openai"


def _adapter(protocol: str) -> Any:
    if protocol == _ANTHROPIC:
        return anthropic_compat
    if protocol == _OPENAI:
        return openai_compat
    raise LlmError(f"不支持的模型协议：{protocol}")


def chat(*, protocol: str = _OPENAI, **kwargs: Any) -> LlmResult:
    return _adapter(protocol).chat(**kwargs)


def chat_stream(*, protocol: str = _OPENAI, **kwargs: Any) -> LlmResult:
    return _adapter(protocol).chat_stream(**kwargs)
