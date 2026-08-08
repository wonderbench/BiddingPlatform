"""知识库分栏列表：scope/category/q/facets。"""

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
from app.domains.auth.enums import UserRole
from app.domains.knowledge import fts
from app.domains.knowledge.seed import scan_and_register_system_knowledge
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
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
    with engine.connect() as conn:
        fts.ensure_schema(conn)
        conn.commit()
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _token(client: TestClient) -> str:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "kb_browse", UserRole.WORKER.value, password="password1")
    finally:
        session.close()
    return login_token(client, "kb_browse", "password1")


def test_list_filter_and_facets(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}

    # 系统养护类
    system_dir = Path(get_settings().FILES_ROOT) / "knowledge" / "_system" / "maintenance"
    system_dir.mkdir(parents=True)
    (system_dir / "养护规范.md").write_text("# 公路养护技术标准\n\n养护正文沥青。", encoding="utf-8")
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        scan_and_register_system_knowledge(session)
        session.commit()
    finally:
        session.close()

    up = client.post(
        "/api/v1/knowledge",
        headers=headers,
        data={"category": "construction"},
        files={
            "file": (
                "施工笔记.md",
                "# 施工笔记\n流水施工。".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert up.status_code == 200
    assert up.json()["data"]["category"] == "construction"

    all_items = client.get("/api/v1/knowledge", headers=headers)
    assert all_items.status_code == 200
    assert len(all_items.json()["data"]) == 2

    system_only = client.get("/api/v1/knowledge", headers=headers, params={"scope": "system"})
    assert len(system_only.json()["data"]) == 1
    assert system_only.json()["data"][0]["category"] == "maintenance"

    cat = client.get(
        "/api/v1/knowledge",
        headers=headers,
        params={"category": "construction"},
    )
    assert len(cat.json()["data"]) == 1
    assert cat.json()["data"][0]["title"] == "施工笔记"

    # FTS trigram：查询词 ≥3 字；命中系统标题
    hit = client.get("/api/v1/knowledge", headers=headers, params={"q": "技术标准"})
    assert hit.status_code == 200
    titles = [it["title"] for it in hit.json()["data"]]
    assert any("养护" in t for t in titles), titles

    miss = client.get("/api/v1/knowledge", headers=headers, params={"q": "完全不相关词xyz"})
    assert miss.status_code == 200
    assert miss.json()["data"] == []

    facets = client.get("/api/v1/knowledge/facets", headers=headers)
    assert facets.status_code == 200
    data = facets.json()["data"]
    scope_map = {x["key"]: x["count"] for x in data["scopes"]}
    assert scope_map.get("system") == 1
    assert scope_map.get("user") == 1
    cat_map = {x["key"]: x["count"] for x in data["categories"]}
    assert cat_map.get("maintenance") == 1
    assert cat_map.get("construction") == 1
