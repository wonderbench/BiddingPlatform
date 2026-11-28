"""成本基线：纯计算 + 报表接口 + 角色 + 预算标记。"""

from collections.abc import Generator
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.admin.cost_math import (
    aggregate_projects,
    baseline,
    percentile,
    row_cost,
)
from app.domains.admin.logging import record_usage
from app.domains.auth.enums import UserRole
from app.domains.export.models import Export
from app.domains.projects.models import Project
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token

PRICES = {"m-a": (2.0, 8.0)}


def test_row_cost_priced_and_unpriced() -> None:
    assert row_cost(PRICES, "M-A ", 1_000_000, 500_000) == pytest.approx(6.0)
    assert row_cost(PRICES, "other", 1000, 1000) is None
    assert row_cost(PRICES, None, 1000, 1000) is None


def test_percentile_interpolation() -> None:
    assert percentile([], 0.5) is None
    assert percentile([3.0], 0.9) == 3.0
    vals = [1.0, 2.0, 3.0, 4.0, 10.0]
    assert percentile(vals, 0.5) == 3.0
    assert percentile(vals, 0.9) == pytest.approx(7.6)


def test_aggregate_partial_and_unpriced_status() -> None:
    rows = [
        ("p1", "gen_plan", "m-a", 1_000_000, 0, 1),
        ("p1", "gen_outline", "mystery", 100, 100, 1),
        ("p2", "gen_plan", "mystery", 100, 100, 1),
        ("p3", "gen_plan", "m-a", 500_000, 0, 1),
    ]
    agg = aggregate_projects(rows, PRICES)
    assert agg["p1"].cost_status == "partial"
    assert agg["p1"].display_cost == pytest.approx(2.0)
    assert agg["p1"].by_operation["gen_outline"].display_cost is None
    assert agg["p2"].cost_status == "unpriced" and agg["p2"].display_cost is None
    median, p90, counted, excluded = baseline(list(agg.values()))
    assert (median, counted, excluded) == (1.0, 1, 2)
    assert p90 == 1.0


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _h(client: TestClient, db: Session, name: str, role: str) -> dict:
    create_user(db, name, role)
    return {"Authorization": f"Bearer {login_token(client, name)}"}


def _project(db: Session, user_id: str, title: str, exported: bool) -> str:
    pid = str(uuid4())
    db.add(Project(id=pid, user_id=user_id, title=title))
    db.commit()
    if exported:
        db.add(
            Export(
                id=str(uuid4()),
                project_id=pid,
                status="succeeded",
                created_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    return pid


def _usage(db: Session, pid: str, op: str, model: str, p: int, c: int) -> None:
    record_usage(
        db,
        user_id=None,
        username=None,
        operation=op,
        status="ok",
        project_id=pid,
        model=model,
        prompt_tokens=p,
        completion_tokens=c,
        total_tokens=p + c,
    )
    db.commit()


def test_report_roles(client: TestClient, db_session: Session) -> None:
    worker = _h(client, db_session, "w1", UserRole.WORKER.value)
    viewer = _h(client, db_session, "v1", UserRole.VIEWER.value)
    assert client.get("/api/v1/admin/cost/report", headers=worker).status_code == 403
    assert client.get("/api/v1/admin/cost/report", headers=viewer).status_code == 200
    put = client.put(
        "/api/v1/admin/cost/prices",
        headers=viewer,
        json={"model": "m", "input_per_1m_cny": 1, "output_per_1m_cny": 2},
    )
    assert put.status_code == 403


def test_report_baseline_budget_and_unpriced(client: TestClient, db_session: Session) -> None:
    admin = _h(client, db_session, "adm", UserRole.ADMIN.value)
    uid = create_user(db_session, "owner", UserRole.WORKER.value).id
    p1 = _project(db_session, uid, "P1", exported=True)
    p2 = _project(db_session, uid, "P2", exported=True)
    p3 = _project(db_session, uid, "P3", exported=False)
    _usage(db_session, p1, "gen_plan", "Model-A", 1_000_000, 0)
    _usage(db_session, p1, "gen_outline", "model-a", 0, 500_000)
    _usage(db_session, p2, "gen_plan", "model-a", 3_000_000, 0)
    _usage(db_session, p3, "gen_plan", "ghost", 10, 10)

    # 未配价：全部未定价，基线为空
    r = client.get("/api/v1/admin/cost/report", headers=admin).json()["data"]
    assert r["baseline"]["project_count"] == 0
    assert r["baseline"]["median_cny"] is None
    assert set(r["unpriced_models"]) == {"ghost", "model-a"}

    resp = client.put(
        "/api/v1/admin/cost/prices",
        headers=admin,
        json={"model": "Model-A", "input_per_1m_cny": 2, "output_per_1m_cny": 4},
    )
    assert resp.status_code == 200
    assert client.put(
        f"/api/v1/admin/cost/budgets/{p1}", headers=admin, json={"budget_cny": 3}
    ).status_code == 200

    r = client.get("/api/v1/admin/cost/report", headers=admin).json()["data"]
    by = {p["project_id"]: p for p in r["projects"]}
    assert by[p1]["est_cost_cny"] == pytest.approx(4.0)
    assert by[p1]["over_budget"] is True and by[p1]["budget_cny"] == 3
    assert by[p1]["top_operation"] in {"gen_plan", "gen_outline"}
    assert {o["key"] for o in by[p1]["by_operation"]} == {"gen_plan", "gen_outline"}
    assert by[p2]["est_cost_cny"] == pytest.approx(6.0) and by[p2]["over_budget"] is False
    assert by[p3]["est_cost_cny"] is None and by[p3]["cost_status"] == "unpriced"
    assert by[p3]["reached_export"] is False
    base = r["baseline"]
    assert base["project_count"] == 2
    assert base["median_cny"] == pytest.approx(5.0)
    assert base["p90_cny"] == pytest.approx(5.8)
    assert r["unpriced_models"] == ["ghost"]

    # 关闭预算
    client.put(f"/api/v1/admin/cost/budgets/{p1}", headers=admin, json={"budget_cny": None})
    r = client.get("/api/v1/admin/cost/report", headers=admin).json()["data"]
    assert {p["project_id"]: p for p in r["projects"]}[p1]["over_budget"] is False

    # 删除单价后回到未定价
    client.delete("/api/v1/admin/cost/prices", headers=admin, params={"model": "model-a"})
    r = client.get("/api/v1/admin/cost/report", headers=admin).json()["data"]
    assert r["baseline"]["project_count"] == 0
