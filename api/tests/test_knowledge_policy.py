"""K1：知识引用策略 API 与写作匹配行为。"""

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
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.matching import match_knowledge_excerpts, resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.main import app as fastapi_app
from app.models import Base
import app.domains.auth.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401
import app.domains.outline.models  # noqa: F401
import app.domains.projects.models  # noqa: F401
from tests.auth_helpers import create_user, login_token


def _make_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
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
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    fts.ensure_schema(db)
    fts.ensure_chunk_schema(db)
    db.commit()
    return db


def _upsert_item(db: Session, item: KnowledgeItem, files_root: Path) -> None:
    db.add(item)
    db.flush()
    body = resolve_item_body(files_root, item)
    chunking.index_item_text(db, item, body=body)
    db.commit()


def test_selected_does_not_fts_supplement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-sel"
    for item_id, title, body in [
        ("only1", "无关标题甲", "# 施工组织\n\n白名单专属段落：专项安全管控细则。"),
        ("fts1", "施工组织设计模板", "# 施工组织\n\n流水施工组织设计正文，强相关应被 FTS 命中。"),
    ]:
        rel = f"knowledge/{user_id}/{item_id}.md"
        abs_path = files_root / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(body, encoding="utf-8")
        _upsert_item(
            db,
            KnowledgeItem(
                id=item_id,
                user_id=user_id,
                title=title,
                path=rel,
                status="ready",
                scope="user",
                size=len(body),
            ),
            files_root,
        )

    result = match_knowledge_excerpts(
        db,
        user_id,
        "施工组织设计",
        mode="selected",
        selected_ids=["only1"],
    )
    assert "专项安全管控细则" in result.text
    assert "流水施工组织设计正文" not in result.text
    assert all(h.id == "only1" for h in result.hits)

    none_result = match_knowledge_excerpts(db, user_id, "施工组织设计", mode="none")
    assert none_result.text == ""
    assert none_result.hits == []

    db.close()
    get_settings.cache_clear()


def test_match_uses_project_owner_not_actor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """管理员代写时不得用管理员私有知识；资产主体=project.user_id。"""
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    owner_id = "owner-1"
    admin_id = "admin-1"

    owner_rel = f"knowledge/{owner_id}/owner.md"
    owner_path = files_root / owner_rel
    owner_path.parent.mkdir(parents=True, exist_ok=True)
    owner_path.write_text("# 质量\n\n业主可见质量保证专段。", encoding="utf-8")
    _upsert_item(
        db,
        KnowledgeItem(
            id="owner-kb",
            user_id=owner_id,
            title="业主质量规范",
            path=owner_rel,
            status="ready",
            scope="user",
            size=40,
        ),
        files_root,
    )

    admin_rel = f"knowledge/{admin_id}/admin.md"
    admin_path = files_root / admin_rel
    admin_path.parent.mkdir(parents=True, exist_ok=True)
    admin_path.write_text("# 质量\n\n管理员私有质量秘密段落。", encoding="utf-8")
    _upsert_item(
        db,
        KnowledgeItem(
            id="admin-kb",
            user_id=admin_id,
            title="管理员私有质量资料",
            path=admin_rel,
            status="ready",
            scope="user",
            size=40,
        ),
        files_root,
    )

    # selected 白名单 + user_id 可见性：admin 可见私有；owner 不可见 admin 私有
    as_admin = match_knowledge_excerpts(
        db, admin_id, "质量保证措施", mode="selected", selected_ids=["admin-kb", "owner-kb"]
    )
    assert "管理员私有质量秘密段落" in as_admin.text
    assert "业主可见质量保证专段" not in as_admin.text

    as_owner = match_knowledge_excerpts(
        db, owner_id, "质量保证措施", mode="selected", selected_ids=["admin-kb", "owner-kb"]
    )
    assert "业主可见质量保证专段" in as_owner.text
    assert "管理员私有质量秘密段落" not in as_owner.text

    db.close()
    get_settings.cache_clear()


@pytest.fixture()
def policy_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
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
        fts.ensure_chunk_schema(conn)
        conn.commit()
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = _override_db
    with TestClient(fastapi_app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    fastapi_app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_policy_put_rejects_invalid(policy_client: TestClient) -> None:
    factory = policy_client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        worker = create_user(session, "policy_worker", UserRole.WORKER.value)
        worker_id = worker.id
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(policy_client, 'policy_worker')}"}

    created = policy_client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "策略校验项目", "biz_type": "道路工程"},
    )
    assert created.status_code == 200, created.text
    project_id = created.json()["data"]["id"]

    bad_empty = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "selected", "knowledge_ids": []},
    )
    assert bad_empty.status_code == 422

    bad_missing = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "selected", "knowledge_ids": ["missing-kb"]},
    )
    assert bad_missing.status_code == 400
    assert bad_missing.json()["code"] == 40083

    session = factory()
    try:
        session.add(
            KnowledgeItem(
                id="proc-1",
                user_id=worker_id,
                title="解析中资料",
                path=f"knowledge/{worker_id}/proc.md",
                status="processing",
                scope="user",
                size=1,
            )
        )
        session.commit()
    finally:
        session.close()

    bad_ready = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "selected", "knowledge_ids": ["proc-1"]},
    )
    assert bad_ready.status_code == 400
    assert bad_ready.json()["code"] == 40084

    bad_auto = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "auto", "knowledge_ids": ["proc-1"]},
    )
    assert bad_auto.status_code == 422

    ok_none = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "none", "knowledge_ids": []},
    )
    assert ok_none.status_code == 200
    assert ok_none.json()["data"]["mode"] == "none"


def test_m33_migration_upgrade_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine as sa_create_engine
    from sqlalchemy import text

    db_path = tmp_path / "m33.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    get_settings.cache_clear()

    api_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(api_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    command.upgrade(cfg, "head")
    engine = sa_create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        proj_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(projects)")).fetchall()
        }
        assert "knowledge_mode" in proj_cols
        node_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(outline_nodes)")).fetchall()
        }
        assert "knowledge_mode" in node_cols
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_knowledge_refs'"
                )
            ).fetchone()
            is not None
        )
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='outline_node_knowledge_refs'"
                )
            ).fetchone()
            is not None
        )

    get_settings.cache_clear()


def test_empty_node_selected_read_degrades_to_inherit(policy_client: TestClient) -> None:
    """节点 knowledge_mode=selected 但引用表为空时，GET 不得 500。"""
    from app.domains.outline.models import OutlineNode

    factory = policy_client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "worker_empty_sel", UserRole.WORKER.value)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(policy_client, 'worker_empty_sel')}"}
    created = policy_client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "空 selected", "biz_type": "道路工程", "current_step": "extract"},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body.get("code") == 0, body
    project_id = body["data"]["id"]
    # 最小目录
    leaf_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    policy_client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "t", "summary": "s"},
            "markdown_text": "# a",
            "expected_revision": 1,
        },
    )
    policy_client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    policy_client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "p", "expected_revision": 1},
    )
    policy_client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    put = policy_client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": leaf_id,
                    "title": "第一节",
                    "level": 1,
                    "target_words": 800,
                    "sort": 0,
                }
            ],
            "expected_revision": 1,
        },
    )
    assert put.status_code == 200

    session = factory()
    try:
        node = session.get(OutlineNode, leaf_id)
        assert node is not None
        node.knowledge_mode = "selected"
        session.commit()
    finally:
        session.close()

    got = policy_client.get(
        f"/api/v1/projects/{project_id}/outline/nodes/{leaf_id}/knowledge-policy",
        headers=headers,
    )
    assert got.status_code == 200
    assert got.json()["data"]["mode"] == "inherit"
    assert got.json()["data"]["knowledge_ids"] == []


def test_knowledge_delete_blocked_when_referenced(policy_client: TestClient) -> None:
    headers_factory = policy_client.sync_session_factory  # type: ignore[attr-defined]
    session = headers_factory()
    try:
        create_user(session, "worker_kb_inuse", UserRole.WORKER.value)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(policy_client, 'worker_kb_inuse')}"}
    files_root = Path(get_settings().FILES_ROOT)
    created = policy_client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "引用保护", "biz_type": "道路工程", "current_step": "extract"},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body.get("code") == 0, body
    project_id = body["data"]["id"]

    session = headers_factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter_by(username="worker_kb_inuse").one()
        body = "# 规范\n\n正文"
        rel = f"knowledge/{user.id}/kb-inuse.md"
        abs_path = files_root / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(body, encoding="utf-8")
        item = KnowledgeItem(
            id="kb-inuse-1",
            user_id=user.id,
            title="被引用资料",
            path=rel,
            status="ready",
            scope="user",
            size=len(body),
        )
        session.add(item)
        session.commit()
    finally:
        session.close()

    put = policy_client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "selected", "knowledge_ids": ["kb-inuse-1"]},
    )
    assert put.status_code == 200, put.text

    refs = policy_client.get("/api/v1/knowledge/kb-inuse-1/references", headers=headers)
    assert refs.status_code == 200
    assert len(refs.json()["data"]["items"]) >= 1

    deleted = policy_client.delete("/api/v1/knowledge/kb-inuse-1", headers=headers)
    assert deleted.status_code == 409
    assert deleted.json()["code"] == 40988
    assert deleted.json()["data"]["locations"]
