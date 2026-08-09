"""M9：标书审核 LLM 流程（Mock LLM，无实网）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.audit.handlers import handle_audit_content_qc, handle_audit_extract_framework
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
from app.main import app
from app.models import Base
from app.domains.auth.enums import UserRole
from tests.auth_helpers import create_user, login_token

_MOCK_FRAMEWORK = {
    "groups": [
        {
            "key": "reject",
            "title": "废标",
            "items": [
                {
                    "title": "保证金",
                    "severity_hint": "high",
                    "rule_text": "须缴纳保证金",
                }
            ],
        },
        {
            "key": "response",
            "title": "响应",
            "items": [{"title": "资质", "severity_hint": "medium", "rule_text": "资质齐全"}],
        },
        {
            "key": "blind",
            "title": "暗标",
            "items": [{"title": "匿名", "severity_hint": "low", "rule_text": "不得出现名称"}],
        },
    ]
}

_MOCK_FINDINGS = [
    {
        "severity": "high",
        "category": "reject",
        "title": "保证金表述不足",
        "detail": "正文未明确保证金金额",
        "suggestion": "补充保证金承诺",
    }
]


@pytest.fixture()
def auth_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[TestClient, str], None, None]:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    password = "password1"
    username = "worker_audit"
    bootstrap = TestingSession()
    try:
        create_user(bootstrap, username, UserRole.WORKER.value, password=password, nickname="审")
    finally:
        bootstrap.close()

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db

    call_idx = {"n": 0}

    def fake_chat(**_kwargs: object) -> LlmResult:
        call_idx["n"] += 1
        if call_idx["n"] == 1:
            content = json.dumps(_MOCK_FRAMEWORK, ensure_ascii=False)
        else:
            content = json.dumps(_MOCK_FINDINGS, ensure_ascii=False)
        return LlmResult(
            content=content,
            usage=LlmUsage(prompt_tokens=5, completion_tokens=10, total_tokens=15),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)

    def fake_resolve(*_args: object, **_kwargs: object) -> ResolvedLlm:
        return ResolvedLlm(
            model_ref="test:1",
            model_id="deepseek-v4-flash",
            base_url="http://llm.test",
            api_key="sk-test",
            protocol="openai",
        )

    monkeypatch.setattr(
        "app.domains.audit.handlers.resolve_llm_for_user",
        fake_resolve,
    )

    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        token = login_token(test_client, username, password)
        yield test_client, token
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _run_job(session: Session, job_id: str) -> None:
    job = session.get(Job, job_id)
    assert job is not None
    if job.type == "audit_extract_framework":
        result = handle_audit_extract_framework(session, job, ExecutionClaim.from_job(job))
    elif job.type == "audit_content_qc":
        result = handle_audit_content_qc(session, job, ExecutionClaim.from_job(job))
    else:
        raise AssertionError(f"unexpected job type {job.type}")
    JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))


def test_audit_llm_flow(auth_client: tuple[TestClient, str]) -> None:
    client, token = auth_client
    headers = {"Authorization": f"Bearer {token}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]

    created = client.post("/api/v1/audit/projects", headers=headers, json={"name": "测试质检"})
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]

    tender_text = "招标文件：含废标条款与暗标要求".encode("utf-8")
    tender = client.post(
        f"/api/v1/audit/projects/{project_id}/tender",
        headers=headers,
        files={"file": ("招标说明.txt", tender_text, "text/plain")},
    )
    assert tender.status_code == 200
    extract_job_id = tender.json()["data"]["extract_job_id"]
    assert extract_job_id
    assert tender.json()["data"]["status"] == "parsing"

    session = factory()
    try:
        _run_job(session, extract_job_id)
    finally:
        session.close()

    after_extract = client.get(f"/api/v1/audit/projects/{project_id}", headers=headers)
    assert after_extract.status_code == 200
    body = after_extract.json()["data"]
    assert body["status"] == "ready_check"
    assert body["framework"] is not None
    assert body["framework_source"] == "llm"
    assert body["framework_confirmed_at"] is None

    bid_text = "短投标稿".encode("utf-8")
    bid_without_confirm = client.post(
        f"/api/v1/audit/projects/{project_id}/bid",
        headers=headers,
        data={"check_types": '["content"]'},
        files={"file": ("投标稿.txt", bid_text, "text/plain")},
    )
    assert bid_without_confirm.status_code == 409

    confirmed = client.post(
        f"/api/v1/audit/projects/{project_id}/framework/confirm",
        headers=headers,
        json={},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["framework_confirmed_at"] is not None

    bid = client.post(
        f"/api/v1/audit/projects/{project_id}/bid",
        headers=headers,
        data={"check_types": '["content"]'},
        files={"file": ("投标稿.txt", bid_text, "text/plain")},
    )
    assert bid.status_code == 200
    assert bid.json()["data"]["status"] == "ready_check"

    started = client.post(f"/api/v1/audit/projects/{project_id}/check", headers=headers)
    assert started.status_code == 200
    check_job_id = started.json()["data"]["check_job_id"]
    assert check_job_id

    session = factory()
    try:
        _run_job(session, check_job_id)
    finally:
        session.close()

    done = client.get(f"/api/v1/audit/projects/{project_id}", headers=headers)
    assert done.json()["data"]["status"] == "done"
    assert done.json()["data"]["risk_count"] >= 1
    assert done.json()["data"]["report_ready"] is True

    docx = client.get(f"/api/v1/audit/projects/{project_id}/report/docx", headers=headers)
    assert docx.status_code == 200
    assert (
        docx.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert len(docx.content) > 100

    findings = client.get(f"/api/v1/audit/projects/{project_id}/findings", headers=headers)
    assert findings.status_code == 200
    assert any(f["title"] == "保证金表述不足" for f in findings.json()["data"])


def test_audit_rejects_unextractable_formats(auth_client: tuple[TestClient, str]) -> None:
    """P2-05：.doc/.pdf 在上传门禁拒绝（当前无法真实抽全文）。"""
    client, token = auth_client
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/v1/audit/projects", headers=headers, json={"name": "格式门禁"})
    project_id = created.json()["data"]["id"]

    for name, payload in (
        ("招标.doc", b"OLE fake"),
        ("招标.pdf", b"%PDF-1.4 fake"),
    ):
        resp = client.post(
            f"/api/v1/audit/projects/{project_id}/tender",
            headers=headers,
            files={"file": (name, payload, "application/octet-stream")},
        )
        assert resp.status_code == 400, name
        assert "不支持" in resp.json()["message"]
