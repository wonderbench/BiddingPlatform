"""P0-08：智能篇幅 LLM 通路与 heuristic_fallback 回归（fake adapter，无实调）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.admin.models import UsageLog
from app.domains.auth.enums import UserRole
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.outline.handlers import handle_alloc_word_length
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    TestingSession = sessionmaker(
        bind=db_session.get_bind(), autoflush=False, autocommit=False
    )

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()


def _token(client: TestClient, db_session: Session, username: str = "wl_worker") -> str:
    create_user(db_session, username, UserRole.WORKER.value)
    return login_token(client, username)


def _admin_configure_models(client: TestClient, db_session: Session, worker_headers: dict) -> None:
    create_user(db_session, "wl_admin", UserRole.ADMIN.value, password="Passw0rd1")
    admin_h = {"Authorization": f"Bearer {login_token(client, 'wl_admin', 'Passw0rd1')}"}
    provider = client.post(
        "/api/v1/settings/providers",
        headers=admin_h,
        json={
            "name": "DeepSeek",
            "protocol": "openai",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-key",
        },
    )
    assert provider.status_code == 200
    pid = provider.json()["data"]["id"]
    model = client.post(
        f"/api/v1/settings/providers/{pid}/models",
        headers=admin_h,
        json={"model_id": "deepseek-v4-flash", "display_name": "Flash"},
    )
    assert model.status_code == 200
    mid = model.json()["data"]["id"]
    ref = f"{pid}:{mid}"
    put = client.put(
        "/api/v1/settings/defaults",
        headers=worker_headers,
        json={"plan_model": ref, "write_model": ref, "rewrite_model": ref},
    )
    if put.status_code != 200:
        # 兼容 plan_model_ref 字段名
        put = client.put(
            "/api/v1/settings/defaults",
            headers=worker_headers,
            json={
                "plan_model_ref": ref,
                "write_model_ref": ref,
                "rewrite_model_ref": ref,
            },
        )
    assert put.status_code == 200, put.text


def _seed_outline(client: TestClient, headers: dict[str, str]) -> str:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "篇幅测", "biz_type": "道路工程"},
    )
    assert created.status_code == 200
    pid = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{pid}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "篇幅测", "summary": "概况摘要"},
            "scores": [],
            "markdown_text": "# md\n",
            "expected_revision": 1,
        },
    )
    client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    client.put(
        f"/api/v1/projects/{pid}/plan",
        headers=headers,
        json={"content_md": "规划", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{pid}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    client.put(
        f"/api/v1/projects/{pid}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章", "level": 1, "target_words": 0, "sort": 0},
                {"title": "第一节", "level": 2, "target_words": 0, "sort": 1},
            ],
            "expected_revision": 1,
        },
    )
    return pid


def test_smart_word_length_llm_success(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    def fake_chat(**kwargs: object) -> LlmResult:
        messages = kwargs.get("messages") or []
        user_content = ""
        for m in messages:
            if getattr(m, "role", None) == "user":
                user_content = getattr(m, "content", "") or ""
        # v2：叶子在 fenced JSON 的 leaves 数组；字段为 node_id
        leaves = []
        try:
            start = user_content.find("{")
            end = user_content.rfind("}")
            if start >= 0 and end > start:
                payload = json.loads(user_content[start : end + 1])
                leaves = payload.get("leaves") or []
        except json.JSONDecodeError:
            leaves = []
        items = [
            {
                "node_id": str(x.get("node_id") or x.get("id")),
                "gear": 1200,
                "basis": "LLM 建议 1200",
            }
            for x in leaves
            if isinstance(x, dict) and (x.get("node_id") or x.get("id"))
        ]
        return LlmResult(
            content=json.dumps({"items": items}, ensure_ascii=False),
            usage=LlmUsage(prompt_tokens=5, completion_tokens=8, total_tokens=13),
            finish_reason="stop",
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    headers = {"Authorization": f"Bearer {_token(client, db_session, 'wl_ok')}"}
    _admin_configure_models(client, db_session, headers)
    pid = _seed_outline(client, headers)
    confirm = client.post(
        f"/api/v1/projects/{pid}/outline/confirm",
        headers=headers,
        json={"word_length_mode": "smart"},
    )
    assert confirm.status_code == 200
    job_id = confirm.json()["data"]["job_id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_alloc_word_length(session, job, ExecutionClaim.from_job(job))
        assert result["result_source"] == "llm"
        assert result["used_llm"] is True
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
        logs = list(
            session.scalars(select(UsageLog).where(UsageLog.operation == "alloc_word_length"))
        )
        assert logs
        assert logs[-1].status == "succeeded"
    finally:
        session.close()


def test_smart_word_length_llm_fallback(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    def boom(**kwargs: object) -> LlmResult:
        raise LlmError("模拟失败")

    monkeypatch.setattr(openai_compat, "chat", boom)
    headers = {"Authorization": f"Bearer {_token(client, db_session, 'wl_fb')}"}
    _admin_configure_models(client, db_session, headers)
    pid = _seed_outline(client, headers)
    confirm = client.post(
        f"/api/v1/projects/{pid}/outline/confirm",
        headers=headers,
        json={"word_length_mode": "smart"},
    )
    job_id = confirm.json()["data"]["job_id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_alloc_word_length(session, job, ExecutionClaim.from_job(job))
        assert result["result_source"] == "heuristic_fallback"
        assert result["used_llm"] is False
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
        logs = list(
            session.scalars(
                select(UsageLog).where(
                    UsageLog.operation == "alloc_word_length",
                    UsageLog.fallback == "heuristic_fallback",
                )
            )
        )
        assert logs
    finally:
        session.close()

    proj = client.get(f"/api/v1/projects/{pid}", headers=headers)
    assert proj.json()["data"]["current_step"] == "write"
