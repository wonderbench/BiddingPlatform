"""openai_compat.chat_stream 单元测试（无真实 API）。"""

from __future__ import annotations

import pytest

from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError
from app.integrations.llm.openai_compat import chat_stream


def _messages() -> list[ChatMessage]:
    return [ChatMessage(role="user", content="hi")]


class _FakeStreamResponse:
    def __init__(
        self,
        lines: list[str],
        status_code: int = 200,
        error_body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._lines = lines
        self._error_body = error_body
        self.headers = headers or {}
        self.closed = False

    def __enter__(self) -> _FakeStreamResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def iter_lines(self):  # noqa: ANN201
        for line in self._lines:
            if self.closed:
                return
            yield line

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


class _SequencedFakeClient:
    """连续 stream() 返回不同假响应，用于首包前重试。"""

    def __init__(self, responses: list[_FakeStreamResponse]) -> None:
        self._responses = list(responses)
        self._i = 0
        self.is_closed = False

    def stream(self, *args: object, **kwargs: object) -> _FakeStreamResponse:
        if self._i >= len(self._responses):
            raise AssertionError("unexpected extra stream() call")
        resp = self._responses[self._i]
        self._i += 1
        return resp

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
    monkeypatch.setattr(openai_compat.time, "sleep", lambda _s: None)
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


def test_chat_stream_aborts_on_should_abort(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"A"}}]}',
        'data: {"choices":[{"delta":{"content":"B"}}]}',
        'data: {"choices":[{"delta":{"content":"C"}}]}',
        "data: [DONE]",
    ]
    resp = _FakeStreamResponse(lines)
    monkeypatch.setattr(openai_compat, "get_http_client", lambda: _FakeClient(resp))
    calls = {"n": 0}

    def abort_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] >= 2

    with pytest.raises(LlmCancelled, match="用户取消"):
        chat_stream(
            messages=_messages(),
            model="deepseek-v4-flash",
            base_url="https://api.example.com",
            api_key="sk-test",
            should_abort=abort_after_first,
        )
    assert resp.closed is True


def test_chat_stream_aborts_when_on_delta_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"Hi"}}]}',
        'data: {"choices":[{"delta":{"content":" there"}}]}',
        "data: [DONE]",
    ]
    resp = _FakeStreamResponse(lines)
    monkeypatch.setattr(openai_compat, "get_http_client", lambda: _FakeClient(resp))

    def boom(_acc: str) -> None:
        raise LlmCancelled()

    with pytest.raises(LlmCancelled):
        chat_stream(
            messages=_messages(),
            model="deepseek-v4-flash",
            base_url="https://api.example.com",
            api_key="sk-test",
            on_delta=boom,
        )
    assert resp.closed is True


def test_chat_stream_retries_429_before_first_delta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_compat.time, "sleep", lambda _s: None)
    ok_lines = [
        'data: {"choices":[{"delta":{"content":"ok"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        "data: [DONE]",
    ]
    client = _SequencedFakeClient(
        [
            _FakeStreamResponse([], status_code=429, error_body=b"rate limit"),
            _FakeStreamResponse(ok_lines),
        ]
    )
    monkeypatch.setattr(openai_compat, "get_http_client", lambda: client)

    result = chat_stream(
        messages=_messages(),
        model="deepseek-v4-flash",
        base_url="https://api.example.com",
        api_key="sk-test",
    )
    assert result.content == "ok"
    assert result.retries >= 1
    assert result.finish_reason == "stop"


def test_chat_stream_eof_without_done_sets_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"partial"}}]}',
    ]
    monkeypatch.setattr(
        openai_compat, "get_http_client", lambda: _FakeClient(_FakeStreamResponse(lines))
    )

    result = chat_stream(
        messages=_messages(),
        model="deepseek-v4-flash",
        base_url="https://api.example.com",
        api_key="sk-test",
    )
    assert result.content == "partial"
    assert result.finish_reason == "incomplete_stream"