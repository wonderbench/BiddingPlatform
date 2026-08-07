"""M9：标书审核项目与 findings API。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.main import app
from app.models import Base
from app.domains.auth.enums import UserRole
from tests.auth_helpers import create_user, login_token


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
    with TestClient(app) as test_client:
        token = login_token(test_client, username, password)
        yield test_client, token
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_audit_flow(auth_client: tuple[TestClient, str]) -> None:
    client, token = auth_client
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post("/api/v1/audit/projects", headers=headers, json={"name": "测试质检"})
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]
    assert created.json()["data"]["status"] == "draft"

    tender_text = "招标文件：含废标条款与暗标要求".encode("utf-8")
    tender = client.post(
        f"/api/v1/audit/projects/{project_id}/tender",
        headers=headers,
        files={"file": ("招标说明.txt", tender_text, "text/plain")},
    )
    assert tender.status_code == 200
    body = tender.json()["data"]
    assert body["status"] == "ready_check"
    assert body["step"] == 2
    assert body["framework"] is not None
    assert body["tender_name"] == "招标说明.txt"

    bid_text = (
        "本项目投标函\n"
        "我方承诺响应全部技术要求。\n"
        "附：营业执照复印件。\n"
    ).encode("utf-8")
    bid = client.post(
        f"/api/v1/audit/projects/{project_id}/bid",
        headers=headers,
        data={"check_types": '["content"]'},
        files={"file": ("投标稿.txt", bid_text, "text/plain")},
    )
    assert bid.status_code == 200
    assert bid.json()["data"]["status"] == "checking"

    checked = client.post(f"/api/v1/audit/projects/{project_id}/check", headers=headers)
    assert checked.status_code == 200
    done = checked.json()["data"]
    assert done["status"] == "done"
    assert done["risk_count"] > 0

    findings = client.get(f"/api/v1/audit/projects/{project_id}/findings", headers=headers)
    assert findings.status_code == 200
    items = findings.json()["data"]
    assert len(items) == done["risk_count"]

    report = client.get(f"/api/v1/audit/projects/{project_id}/report", headers=headers)
    assert report.status_code == 200
    assert report.json()["data"]["risk_count"] == done["risk_count"]

    listed = client.get("/api/v1/audit/projects", headers=headers)
    assert listed.status_code == 200
    assert any(p["id"] == project_id for p in listed.json()["data"])
