"""Anthropic Messages 适配器与协议分派（全程离线，httpx.MockTransport）。"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.admin.models import UsageLog
from app.domains.auth.models import User
from app.domains.chapters.handlers import _generate_chapter_content
from app.domains.chapters.models import Chapter
from app.integrations.llm import anthropic_compat, gateway
from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError
from app.integrations.llm.credentials import ResolvedLlm, resolve_llm_for_user
from tests.auth_helpers import create_user, login_token
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401

BASE = "https://api.anthropic.test"
MESSAGES = [
    ChatMessage(role="system", content="你是投标助手"),
    ChatMessage(role="user", content="写一段"),
]


def _install(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(_record))
    monkeypatch.setattr(anthropic_compat, "get_http_client", lambda: http)
    # 退避不真睡
    monkeypatch.setattr(anthropic_compat.time, "sleep", lambda _s: None)
    return seen


def _sse(*events: tuple[str, dict]) -> bytes:
    return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events).encode()


def _stream_events(*pieces: str, stop: str = "end_turn") -> bytes:
    evs: list[tuple[str, dict]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "usage": {
                        "input_tokens": 10,
                        "cache_read_input_tokens": 4,
                        "cache_creation_input_tokens": 2,
                        "output_tokens": 1,
                    }
                },
            },
        ),
        ("ping", {"type": "ping"}),
    ]
    for p in pieces:
        evs.append(
            (
                "content_block_delta",
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": p}},
            )
        )
    evs.append(
        (
            "message_delta",
            {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 7}},
        )
    )
    evs.append(("message_stop", {"type": "message_stop"}))
    return _sse(*evs)


def _kwargs(**extra: object) -> dict:
    return {
        "messages": MESSAGES,
        "model": "claude-test",
        "base_url": BASE,
        "api_key": "sk-ant-secret",
        "max_tokens": 321,
        "temperature": 1.7,
        **extra,
    }


def test_chat_request_shape_and_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "content": [
            {"type": "thinking", "thinking": "不应出现"},
            {"type": "text", "text": "你好，"},
            {"type": "text", "text": "世界"},
        ],
        "stop_reason": "max_tokens",
        "usage": {"input_tokens": 5, "cache_read_input_tokens": 3, "output_tokens": 9},
    }
    seen = _install(monkeypatch, lambda r: httpx.Response(200, json=body))
    out = anthropic_compat.chat(**_kwargs(response_format={"type": "json_object"}, thinking={"type": "disabled"}))

    req = seen[0]
    assert str(req.url) == f"{BASE}/v1/messages"
    assert req.headers["x-api-key"] == "sk-ant-secret"
    assert req.headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in req.headers
    sent = json.loads(req.content)
    assert sent["system"] == "你是投标助手"
    assert sent["messages"] == [{"role": "user", "content": "写一段"}]
    assert sent["max_tokens"] == 321
    assert sent["temperature"] == 1.0
    assert sent["stream"] is False
    assert "response_format" not in sent and "thinking" not in sent

    assert out.content == "你好，世界"
    assert out.finish_reason == "length"
    assert (out.usage.prompt_tokens, out.usage.completion_tokens, out.usage.total_tokens) == (8, 9, 17)


def test_chat_defaults_max_tokens_and_v1_base(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(
        monkeypatch,
        lambda r: httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"}),
    )
    out = anthropic_compat.chat(**{**_kwargs(max_tokens=None), "base_url": f"{BASE}/v1/"})
    assert str(seen[0].url) == f"{BASE}/v1/messages"
    assert json.loads(seen[0].content)["max_tokens"] == anthropic_compat.DEFAULT_MAX_TOKENS
    assert out.finish_reason == "stop"
    assert out.usage.total_tokens == 0


@pytest.mark.parametrize(
    ("status", "err_type", "expect_status", "expect_code"),
    [
        (401, "authentication_error", 401, None),
        (400, "invalid_request_error", 400, "invalid_request_error"),
    ],
)
def test_chat_client_errors_not_retried(
    monkeypatch: pytest.MonkeyPatch, status: int, err_type: str, expect_status: int, expect_code: str | None
) -> None:
    seen = _install(
        monkeypatch,
        lambda r: httpx.Response(status, json={"type": "error", "error": {"type": err_type, "message": "x"}}),
    )
    with pytest.raises(LlmError) as ei:
        anthropic_compat.chat(**_kwargs())
    assert ei.value.status == expect_status
    assert ei.value.code == expect_code
    assert len(seen) == 1
    if status == 401:
        assert "API Key" in ei.value.message


@pytest.mark.parametrize("status", [429, 500, 529])
def test_chat_retry_bounded_then_error(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    seen = _install(
        monkeypatch,
        lambda r: httpx.Response(
            status, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
        ),
    )
    with pytest.raises(LlmError) as ei:
        anthropic_compat.chat(**_kwargs())
    assert len(seen) == 3
    assert ei.value.status == status
    assert ei.value.code == "overloaded_error"


def test_chat_retry_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def handler(r: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "b"}})
        return httpx.Response(200, json={"content": [{"type": "text", "text": "好"}], "stop_reason": "end_turn"})

    _install(monkeypatch, handler)
    out = anthropic_compat.chat(**_kwargs())
    assert out.content == "好"
    assert out.retries == 1


def test_chat_network_error_maps(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=r)

    _install(monkeypatch, boom)
    with pytest.raises(LlmError, match="网络错误"):
        anthropic_compat.chat(**_kwargs())


def test_stream_assembles_deltas_and_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, lambda r: httpx.Response(200, content=_stream_events("甲", "乙", "丙")))
    acc: list[str] = []
    out = gateway.chat_stream(protocol="anthropic", on_delta=acc.append, **_kwargs())

    assert json.loads(seen[0].content)["stream"] is True
    assert acc == ["甲", "甲乙", "甲乙丙"]
    assert out.content == "甲乙丙"
    assert out.finish_reason == "stop"
    # 输入含缓存读写（10+2+4），输出取 message_delta 的最终值
    assert (out.usage.prompt_tokens, out.usage.completion_tokens, out.usage.total_tokens) == (16, 7, 23)
    assert out.ttft_ms is not None


def test_stream_max_tokens_maps_to_length(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, lambda r: httpx.Response(200, content=_stream_events("截断", stop="max_tokens")))
    assert anthropic_compat.chat_stream(**_kwargs()).finish_reason == "length"


def test_stream_without_stop_is_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _sse(
        ("content_block_delta", {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "半截"}})
    )
    _install(monkeypatch, lambda r: httpx.Response(200, content=raw))
    out = anthropic_compat.chat_stream(**_kwargs())
    assert out.content == "半截"
    assert out.finish_reason == "incomplete_stream"


def test_stream_error_event_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _sse(("error", {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}))
    _install(monkeypatch, lambda r: httpx.Response(200, content=raw))
    with pytest.raises(LlmError) as ei:
        anthropic_compat.chat_stream(**_kwargs())
    assert ei.value.code == "overloaded_error"


def test_stream_retry_bounded_before_first_delta(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, lambda r: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "b"}}))
    with pytest.raises(LlmError) as ei:
        anthropic_compat.chat_stream(**_kwargs())
    assert len(seen) == 3
    assert ei.value.status == 529


def test_stream_auth_error(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, lambda r: httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "x"}}))
    with pytest.raises(LlmError, match="API Key"):
        anthropic_compat.chat_stream(**_kwargs())
    assert len(seen) == 1


def test_stream_abort_and_on_delta_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, lambda r: httpx.Response(200, content=_stream_events("a", "b", "c")))
    with pytest.raises(LlmCancelled):
        anthropic_compat.chat_stream(**_kwargs(should_abort=lambda: True))

    def cancel(_acc: str) -> None:
        raise LlmCancelled()

    with pytest.raises(LlmCancelled):
        anthropic_compat.chat_stream(**_kwargs(on_delta=cancel))


def test_gateway_rejects_unknown_protocol() -> None:
    with pytest.raises(LlmError, match="不支持"):
        gateway.chat(protocol="gemini", **_kwargs())


def _admin_headers(client: TestClient) -> dict[str, str]:  # noqa: F811
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        create_user(session, "ant_admin", "admin", password="Passw0rd1")
    finally:
        session.close()
    return {"Authorization": f"Bearer {login_token(client, 'ant_admin', 'Passw0rd1')}"}


def test_provider_create_and_credential_resolution(client: TestClient) -> None:  # noqa: F811
    headers = _admin_headers(client)
    created = client.post(
        "/api/v1/settings/providers",
        headers=headers,
        json={
            "name": "Claude 原生",
            "protocol": "anthropic",
            "base_url": BASE,
            "api_key": "sk-ant-secret",
        },
    )
    assert created.status_code == 200
    pdata = created.json()["data"]
    assert pdata["protocol"] == "anthropic"
    assert "sk-ant-secret" not in json.dumps(pdata)
    model = client.post(
        f"/api/v1/settings/providers/{pdata['id']}/models",
        headers=headers,
        json={"model_id": "claude-sonnet-test", "display_name": "Claude"},
    )
    assert model.status_code == 200
    ref = f"{pdata['id']}:{model.json()['data']['id']}"

    patched = client.patch(
        f"/api/v1/settings/providers/{pdata['id']}", headers=headers, json={"protocol": "openai"}
    )
    assert patched.json()["data"]["protocol"] == "openai"
    client.patch(
        f"/api/v1/settings/providers/{pdata['id']}", headers=headers, json={"protocol": "anthropic"}
    )

    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        admin = session.query(User).filter(User.username == "ant_admin").one()
        resolved = resolve_llm_for_user(session, admin.id, model_ref=ref, default_ref=None)
    finally:
        session.close()
    assert resolved.protocol == "anthropic"
    assert resolved.api_key == "sk-ant-secret"
    assert resolved.model_id == "claude-sonnet-test"


def test_test_connection_uses_anthropic_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from app.integrations import llm_provider

    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, json={"data": []})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        llm_provider.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    ok, _msg, _ms = asyncio.run(llm_provider.test_llm_connection("anthropic", f"{BASE}/v1", "sk-ant-secret"))
    assert ok
    assert str(seen[0].url) == f"{BASE}/v1/models"
    assert seen[0].headers["x-api-key"] == "sk-ant-secret"
    assert seen[0].headers["anthropic-version"] == "2023-06-01"


def test_chapter_generation_through_anthropic_transport(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "### 质量保障\n\n本章正文段落，说明质量保障措施。"
    seen = _install(
        monkeypatch,
        lambda r: httpx.Response(200, content=_stream_events(text[:8], text[8:])),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *a, **k: ResolvedLlm(
            model_ref="p:m",
            model_id="claude-sonnet-test",
            base_url=BASE,
            api_key="sk-ant-secret",
            protocol="anthropic",
        ),
    )
    headers = {"Authorization": f"Bearer {_token(client)}"}  # noqa: F811
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        user = session.query(User).filter(User.username == "worker_chapters").one()
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        chapter.status = "generating"
        session.commit()
        result = _generate_chapter_content(
            session,
            user_id=user.id,
            project_id=project_id,
            chapter=chapter,
            node_title="第一章",
            model_ref_override=None,
            rewrite=False,
            job_id=None,
            outline_node_id=leaf_id,
        )
        usage = session.query(UsageLog).filter(UsageLog.project_id == project_id).all()
    finally:
        session.close()

    assert seen
    req = seen[0]
    assert req.url.path == "/v1/messages"
    assert req.headers["x-api-key"] == "sk-ant-secret"
    sent = json.loads(req.content)
    assert sent["model"] == "claude-sonnet-test"
    assert sent["system"] and sent["messages"][0]["role"] == "user"
    assert "本章正文段落" in result.content
    assert usage
    assert usage[0].prompt_tokens == 16
    assert usage[0].completion_tokens == 7
    assert usage[0].total_tokens == 23
    assert usage[0].model == "claude-sonnet-test"
