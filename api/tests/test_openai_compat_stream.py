"""openai_compat.chat_stream 单元测试（无真实 API）。"""

from __future__ import annotations

import pytest

from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.openai_compat import chat_stream


def _messages() -> list[ChatMessage]:
    return [ChatMessage(role="user", content="hi")]


class _FakeStreamResponse:
    def __init__(self, lines: list[str], status_code: int = 200, error_body: bytes = b"") -> None:
        self.status_code = status_code
        self._lines = lines
        self._error_body = error_body

    def __enter__(self) -> _FakeStreamResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def iter_lines(self):  # noqa: ANN201
        yield from self._lines

    def read(self) -> bytes:
        return self._error_body


class _FakeClient:
    def __init__(self, response: _FakeStreamResponse) -> None:
        self._response = response
        self.is_closed = False

    def stream(self, *args: object, **kwargs: object) -> _FakeStreamResponse:
        return self._response

    def close(self) -> None:
        self.is_closed = True


def test_chat_stream_concat_order_and_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"Hello"}}]}',
        'data: {"choices":[{"delta":{"content":" world"}}]}',
        'data: {"choices":[{"delta":{}}],"usage":{"prompt_tokens":1,"completion_tokens":2,"total_tokens":3}}',
        "data: [DONE]",
    ]
    monkeypatch.setattr(
        openai_compat, "get_http_client", lambda: _FakeClient(_FakeStreamResponse(lines))
    )

    seen: list[str] = []
    result = chat_stream(
        messages=_messages(),
        model="deepseek-v4-flash",
        base_url="https://api.example.com",
        api_key="sk-test",
        on_delta=seen.append,
    )
    assert result.content == "Hello world"
    assert seen == ["Hello", "Hello world"]
    assert result.usage.prompt_tokens == 1
    assert result.usage.completion_tokens == 2
    assert result.usage.total_tokens == 3


def test_chat_stream_broken_payload_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"ok"}}]}',
        "data: {not-json",
    ]
    monkeypatch.setattr(
        openai_compat,
        "get_http_client",
        lambda: _FakeClient(_FakeStreamResponse(lines)),
    )
    with pytest.raises(LlmError, match="无法解析"):
        chat_stream(
            messages=_messages(),
            model="deepseek-v4-flash",
            base_url="https://api.example.com",
            api_key="sk-test",
        )


def test_chat_stream_http_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        openai_compat,
        "get_http_client",
        lambda: _FakeClient(
            _FakeStreamResponse([], status_code=500, error_body=b"upstream boom")
        ),
    )
    with pytest.raises(LlmError, match="HTTP 500"):
        chat_stream(
            messages=_messages(),
            model="deepseek-v4-flash",
            base_url="https://api.example.com",
            api_key="sk-test",
        )


def test_chat_stream_http_error_parses_code_param(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b'{"error":{"message":"bad","code":"unsupported_parameter","param":"thinking"}}'
    monkeypatch.setattr(
        openai_compat,
        "get_http_client",
        lambda: _FakeClient(_FakeStreamResponse([], status_code=400, error_body=body)),
    )
    with pytest.raises(LlmError) as ei:
        chat_stream(
            messages=_messages(),
            model="deepseek-v4-flash",
            base_url="https://api.example.com",
            api_key="sk-test",
        )
    assert ei.value.status == 400
    assert ei.value.code == "unsupported_parameter"
    assert ei.value.param == "thinking"
