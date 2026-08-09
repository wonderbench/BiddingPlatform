"""残留项：解析确认门禁（概况必填 / 低置信）。"""

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.parse.models import ParseResult
from app.domains.projects.models import Project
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


def _seed_project(db: Session, user_id: str) -> str:
    pid = str(uuid4())
    db.add(
        Project(
            id=pid,
            user_id=user_id,
            title="gate",
            biz_type="道路工程",
            current_step="extract",
        )
    )
    db.commit()
    return pid


def test_confirm_requires_overview(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "ov_req", UserRole.WORKER.value)
    pid = _seed_project(db_session, user.id)
    db_session.add(
        ParseResult(
            project_id=pid,
            overview_json='{"title":"","summary":""}',
            scores_json="[]",
            veto_json="[]",
            quality_json="{}",
            markdown_path=None,
        )
    )
    db_session.commit()
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    resp = client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == 40042


def test_confirm_requires_low_confidence_ack(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "low_conf", UserRole.WORKER.value)
    pid = _seed_project(db_session, user.id)
    db_session.add(
        ParseResult(
            project_id=pid,
            overview_json='{"title":"项目A","summary":"概况摘要"}',
            # 评分低置信不阻断；门禁对象是否决项
            scores_json='[{"id":"s1","name":"项","points":10,"confidence":0.2}]',
            veto_json='[{"id":"v1","name":"否决A","detail":"须响应","confidence":0.2}]',
            quality_json="{}",
            markdown_path=None,
        )
    )
    db_session.commit()
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    denied = client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={},
    )
    assert denied.status_code == 400
    assert denied.json()["code"] == 40043
    ok = client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_low_confidence": True},
    )
    assert ok.status_code == 200


def test_confirm_score_low_confidence_alone_does_not_block(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "score_low", UserRole.WORKER.value)
    pid = _seed_project(db_session, user.id)
    db_session.add(
        ParseResult(
            project_id=pid,
            overview_json='{"title":"项目B","summary":"概况摘要"}',
            scores_json='[{"id":"s1","name":"项","points":10,"confidence":0.1}]',
            veto_json='[{"id":"v1","name":"否决","detail":"x","confidence":0.9}]',
            quality_json="{}",
            markdown_path=None,
        )
    )
    db_session.commit()
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    ok = client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={},
    )
    assert ok.status_code == 200