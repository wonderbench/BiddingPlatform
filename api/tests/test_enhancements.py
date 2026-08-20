"""#7 增强项：用户管理、改密门禁、暗标导出、Job SSE。"""

from __future__ import annotations

import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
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
    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _admin_headers(client: TestClient, db: Session) -> tuple[dict[str, str], User]:
    admin = create_user(db, "enh_admin", UserRole.ADMIN.value)
    token = login_token(client, admin.username)
    return {"Authorization": f"Bearer {token}"}, admin


@pytest.mark.parametrize(
    "username,role",
    [
        ("new_worker", UserRole.WORKER.value),
        ("new_viewer", UserRole.VIEWER.value),
    ],
)
def test_admin_create_user_and_duplicate(
    client: TestClient,
    db_session: Session,
    username: str,
    role: str,
) -> None:
    headers, _ = _admin_headers(client, db_session)
    created = client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={"username": username, "password": "654321", "role": role, "nickname": "新用户"},
    )
    assert created.status_code == 200
    body = created.json()["data"]
    assert body["username"] == username
    assert body["must_change_password"] is True
    assert body["is_active"] is True

    dup = client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={"username": username, "password": "654321", "role": role},
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == 40910


def test_disabled_user_cannot_login(client: TestClient, db_session: Session) -> None:
    headers, admin = _admin_headers(client, db_session)
    target = create_user(db_session, "disabled_u", UserRole.WORKER.value)
    patch = client.patch(
        f"/api/v1/admin/users/{target.id}",
        headers=headers,
        json={"is_active": False},
    )
    assert patch.status_code == 200

    login = client.post(
        "/api/v1/auth/login",
        json={"username": target.username, "password": "123456"},
    )
    assert login.status_code == 401
    assert login.json()["code"] == 40103

    self_disable = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        headers=headers,
        json={"is_active": False},
    )
    assert self_disable.status_code == 403
    assert self_disable.json()["code"] == 40311


def test_must_change_password_cleared_on_password_change(
    client: TestClient,
    db_session: Session,
) -> None:
    user = create_user(db_session, "pwd_gate", UserRole.WORKER.value)
    user.must_change_password = True
    db_session.commit()

    token = login_token(client, user.username)
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["data"]["must_change_password"] is True

    changed = client.post(
        "/api/v1/auth/me/password",
        headers=headers,
        json={"old_password": "123456", "new_password": "654321"},
    )
    assert changed.status_code == 200
    new_token = changed.json()["data"]["access_token"]
    headers2 = {"Authorization": f"Bearer {new_token}"}

    me2 = client.get("/api/v1/auth/me", headers=headers2)
    assert me2.json()["data"]["must_change_password"] is False


def test_export_accepts_blind_mode_flag(client: TestClient, db_session: Session) -> None:
    import json

    from app.domains.jobs.models import Job
    from tests.test_chapters import _seed_outline_leaves

    user = create_user(db_session, "blind_export", UserRole.WORKER.value)
    token = login_token(client, user.username)
    headers = {"Authorization": f"Bearer {token}"}
    project_id, _, _ = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "某某有限公司技术方案", "expected_version": 1},
    )
    started = client.post(
        f"/api/v1/projects/{project_id}/export",
        headers=headers,
        json={"blind_mode": True},
    )
    assert started.status_code == 200
    job_id = started.json()["data"]["job_id"]
    job = db_session.get(Job, job_id)
    assert job is not None
    payload = json.loads(job.payload_json or "{}")
    assert payload.get("blind_mode") is True
    assert payload.get("options", {}).get("blind_mode") is True
    assert payload.get("options", {}).get("profile") == "blind"


def test_job_sse_streams_until_terminal(client: TestClient, db_session: Session) -> None:
    from uuid import uuid4

    from app.domains.jobs.enums import JobStatus
    from app.domains.jobs.models import Job

    user = create_user(db_session, "sse_user", UserRole.WORKER.value)
    token = login_token(client, user.username)
    headers = {"Authorization": f"Bearer {token}"}
    job = Job(
        id=str(uuid4()),
        type="export_docx",
        project_id=None,
        user_id=user.id,
        payload_json="{}",
        status=JobStatus.SUCCEEDED.value,
        attempts=0,
    )
    db_session.add(job)
    db_session.commit()

    with client.stream("GET", f"/api/v1/jobs/{job.id}/events", headers=headers) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        chunks = list(resp.iter_lines())
    assert any(line.startswith("data:") for line in chunks if line)
    data_line = next(line for line in chunks if line and line.startswith("data:"))
    payload = json.loads(data_line.removeprefix("data:").strip())
    assert payload["status"] == JobStatus.SUCCEEDED.value
