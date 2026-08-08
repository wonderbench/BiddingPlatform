"""切片 A：工程类别契约、其他详情、监理子型与行业锁定。"""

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
from app.domains.projects.enums import EngineeringIndustry, industry_needs_confirmation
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


def test_industry_needs_confirmation_helpers() -> None:
    assert industry_needs_confirmation("工程") is True
    assert industry_needs_confirmation("服务") is True
    assert industry_needs_confirmation("") is True
    assert industry_needs_confirmation(EngineeringIndustry.ROAD_CONSTRUCTION.value) is False


def test_create_rejects_blank_and_invalid_biz(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "ind_blank", UserRole.WORKER.value)
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    blank = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "空类别", "biz_type": ""},
    )
    assert blank.status_code == 422

    invalid = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "非法类别", "biz_type": "工程"},
    )
    assert invalid.status_code == 422


def test_create_other_requires_detail(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "ind_other", UserRole.WORKER.value)
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    missing = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "其他无详情", "biz_type": "其他"},
    )
    assert missing.status_code == 422

    ok = client.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "title": "其他有详情",
            "biz_type": "其他",
            "biz_detail": "数据要素申报材料",
        },
    )
    assert ok.status_code == 200
    data = ok.json()["data"]
    assert data["biz_type"] == "其他"
    assert data["biz_detail"] == "数据要素申报材料"
    assert data["biz_subtype"] is None


def test_create_supervision_requires_subtype(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "ind_sup", UserRole.WORKER.value)
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    missing = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "监理无子型", "biz_type": "监理检测"},
    )
    assert missing.status_code == 422

    ok = client.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "title": "监理有子型",
            "biz_type": "监理检测",
            "biz_subtype": "检测",
        },
    )
    assert ok.status_code == 200
    data = ok.json()["data"]
    assert data["biz_type"] == "监理检测"
    assert data["biz_subtype"] == "检测"
    assert data["biz_detail"] is None


def test_industry_locked_after_plan(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "ind_lock", UserRole.WORKER.value)
    pid = str(uuid4())
    db_session.add(
        Project(
            id=pid,
            user_id=user.id,
            title="已规划",
            biz_type="道路工程",
            current_step="plan",
        )
    )
    db_session.commit()
    headers = {"Authorization": f"Bearer {login_token(client, user.username)}"}
    resp = client.patch(
        f"/api/v1/projects/{pid}",
        headers=headers,
        json={"biz_type": "道路养护"},
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == 40921


def test_confirm_rejects_other_without_detail(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "ind_confirm", UserRole.WORKER.value)
    pid = str(uuid4())
    db_session.add(
        Project(
            id=pid,
            user_id=user.id,
            title="其他待补",
            biz_type="其他",
            biz_detail=None,
            current_step="extract",
        )
    )
    db_session.add(
        ParseResult(
            project_id=pid,
            overview_json='{"title":"项目A","summary":"概况摘要"}',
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
    assert resp.json()["code"] == 40045


def test_confirm_rejects_legacy_engineering(
    client: TestClient, db_session: Session
) -> None:
    user = create_user(db_session, "ind_legacy", UserRole.WORKER.value)
    pid = str(uuid4())
    db_session.add(
        Project(
            id=pid,
            user_id=user.id,
            title="历史工程",
            biz_type="工程",
            current_step="extract",
        )
    )
    db_session.add(
        ParseResult(
            project_id=pid,
            overview_json='{"title":"项目B","summary":"概况摘要"}',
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
    assert resp.json()["code"] == 40045
