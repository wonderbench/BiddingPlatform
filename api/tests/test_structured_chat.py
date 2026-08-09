"""结构化 LLM 调用：能力感知，禁止泛化 400 双剥。"""

from __future__ import annotations

import pytest

from app.integrations.llm.base import ChatMessage, LlmError, LlmResult, LlmUsage
from app.integrations.llm.structured_chat import (
    chat_structured,
    chat_structured_stream,
    supports_thinking_control,
)


def test_supports_thinking_control_deepseek_v4() -> None:
    assert supports_thinking_control("deepseek-v4-flash") is True
    assert supports_thinking_control("deepseek-chat") is False


def test_chat_structured_generic_400_does_not_strip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def boom(**kwargs: object) -> LlmResult:
        calls.append(dict(kwargs))
        raise LlmError("模型返回 HTTP 400：bad request")

    monkeypatch.setattr(
        "app.integrations.llm.structured_chat.openai_compat.chat",
        boom,
    )
    with pytest.raises(LlmError, match="400"):
        chat_structured(
            messages=[ChatMessage(role="user", content="{}")],
            model="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            want_json=True,
            disable_thinking=True,
        )
    assert len(calls) == 1
    assert "thinking" in calls[0]
    assert "response_format" in calls[0]


def test_chat_structured_strips_only_named_unsupported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def flaky(**kwargs: object) -> LlmResult:
        calls.append(dict(kwargs))
        if "thinking" in kwargs:
            raise LlmError("模型返回 HTTP 400：unsupported parameter thinking")
        return LlmResult(
            content='{"ok":true}',
            usage=LlmUsage(0, 0, 0),
        )

    monkeypatch.setattr(
        "app.integrations.llm.structured_chat.openai_compat.chat",
        flaky,
    )
    out = chat_structured(
        messages=[ChatMessage(role="user", content="{}")],
        model="deepseek-v4-flash",
        base_url="https://api.deepseek.com",
        api_key="sk-test",
    )
    assert out.content
    assert len(calls) == 2
    assert "thinking" not in calls[1]
    assert "response_format" in calls[1]


def test_chat_structured_stream_passes_on_delta_and_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    def fake_stream(**kwargs: object) -> LlmResult:
        seen.update(kwargs)
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta('{"nodes":[]}')
        return LlmResult(content='{"nodes":[]}', usage=LlmUsage(1, 2, 3))

    monkeypatch.setattr(
        "app.integrations.llm.structured_chat.openai_compat.chat_stream",
        fake_stream,
    )
    deltas: list[str] = []
    out = chat_structured_stream(
        messages=[ChatMessage(role="user", content="{}")],
        model="deepseek-v4-flash",
        base_url="https://api.deepseek.com",
        api_key="sk-test",
        on_delta=deltas.append,
        want_json=True,
        disable_thinking=True,
    )
    assert out.content == '{"nodes":[]}'
    assert deltas == ['{"nodes":[]}']
    assert seen.get("response_format") == {"type": "json_object"}
    assert "thinking" in seen
    assert callable(seen.get("on_delta"))


def test_chat_structured_stream_strips_unsupported_thinking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def flaky(**kwargs: object) -> LlmResult:
        calls.append(dict(kwargs))
        if "thinking" in kwargs:
            raise LlmError("模型返回 HTTP 400：unsupported parameter thinking")
        return LlmResult(content='{"ok":1}', usage=LlmUsage(0, 0, 0))

    monkeypatch.setattr(
        "app.integrations.llm.structured_chat.openai_compat.chat_stream",
        flaky,
    )
    out = chat_structured_stream(
        messages=[ChatMessage(role="user", content="{}")],
        model="deepseek-v4-flash",
        base_url="https://api.deepseek.com",
        api_key="sk-test",
    )
    assert out.content
    assert len(calls) == 2
    assert "thinking" not in calls[1]
    assert "response_format" in calls[1]
