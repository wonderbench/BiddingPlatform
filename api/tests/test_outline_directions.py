"""编写方向：章名解析、列表/更新与 prompt（零 LLM）。"""

from __future__ import annotations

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
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.outline.chapter_titles import resolve_outline_chapter_titles
from app.domains.outline.errors import OutlineGenerateError
from app.domains.outline.schemas import OutlineDirectionUpdateRequest, OutlineGenerateRequest
from app.domains.outline.service import OutlineService
from app.domains.plan.context import (
    build_parse_context,
    directions_user_prompt,
    outline_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.parse.models import ParseResult
from app.domains.projects.models import Project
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


def _worker_user(session: Session) -> User:
    return create_user(session, "dir_worker", UserRole.WORKER.value, password="Passw0rd1")


def test_resolve_chapter_titles_from_plan_meta(session: Session) -> None:
    from app.domains.projects.models import Project

    user = _worker_user(session)
    project = Project(
        id="proj-dir-1",
        user_id=user.id,
        title="样例",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    session.add(
        WritingPlan(
            project_id=project.id,
            content_md="# 规划",
            meta_json=json.dumps({"catalog_chapters": ["第一章 概况", "第二章 质量"]}),
        )
    )
    session.commit()
    titles = resolve_outline_chapter_titles(session, project.id)
    assert titles == ["第一章 概况", "第二章 质量"]


def test_list_directions_empty(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = _worker_user(session)
        session.commit()
    finally:
        session.close()
    token = login_token(client, "dir_worker", "Passw0rd1")
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "方向空列表", "biz_type": "道路工程"},
    )
    project_id = created.json()["data"]["id"]
    listed = client.get(f"/api/v1/projects/{project_id}/outline/directions", headers=headers)
    assert listed.status_code == 200
    body = listed.json()["data"]
    assert body["project_id"] == project_id
    assert body["items"] == []


def test_seed_and_update_direction_via_service(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = _worker_user(session)
        from app.domains.projects.models import Project
        from app.domains.jobs.models import Job
        from app.domains.outline.models import OutlineDirection
        from app.domains.outline.errors import OutlineBusyError
        from app.domains.outline.write_lock import release_outline_write_lock

        project = Project(
            id="proj-dir-2",
            user_id=user.id,
            title="种子",
            biz_type="道路工程",
            current_step="plan",
        )
        session.add(project)
        session.add(
            WritingPlan(
                project_id=project.id,
                content_md="# 规划正文",
                meta_json=json.dumps({"catalog_chapters": ["章A", "章B"]}),
            )
        )
        # 正式方向由用户/先前成功发布持有；入队不再预清空
        session.add(
            OutlineDirection(
                id="seed-dir-0",
                project_id=project.id,
                sort=0,
                title="章A",
                content_md="",
            )
        )
        session.add(
            OutlineDirection(
                id="seed-dir-1",
                project_id=project.id,
                sort=1,
                title="章B",
                content_md="",
            )
        )
        session.commit()
        svc = OutlineService(session)
        job_resp = svc.generate_directions(user, project.id, OutlineGenerateRequest())
        assert job_resp.job_id
        job = session.get(Job, job_resp.job_id)
        assert job is not None
        payload = json.loads(job.payload_json or "{}")
        assert payload.get("chapter_titles") == ["章A", "章B"]
        listed = svc.list_directions(user, project.id)
        assert len(listed.items) == 2
        assert listed.items[0].title == "章A"
        assert listed.items[0].content_md == ""
        row_id = listed.items[1].id
        # 目录写锁持有期间禁止人工改方向
        with pytest.raises(OutlineBusyError):
            svc.update_direction(
                user,
                project.id,
                row_id,
                OutlineDirectionUpdateRequest(content_md="强调质量体系与验收闭环。"),
            )
        release_outline_write_lock(session, project_id=project.id, job_id=job.id)
        session.commit()
        updated = svc.update_direction(
            user,
            project.id,
            row_id,
            OutlineDirectionUpdateRequest(content_md="强调质量体系与验收闭环。"),
        )
        assert "质量体系" in updated.content_md
    finally:
        session.close()


def test_delete_direction_renumbers_sort(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = _worker_user(session)
        from app.domains.projects.models import Project
        from app.domains.outline.models import OutlineDirection

        project = Project(
            id="proj-dir-del",
            user_id=user.id,
            title="删除方向",
            biz_type="道路工程",
            current_step="outline",
        )
        session.add(project)
        for idx, title in enumerate(["章A", "章B", "章C"]):
            session.add(
                OutlineDirection(
                    id=f"dir-del-{idx}",
                    project_id=project.id,
                    sort=idx,
                    title=title,
                    content_md=f"内容{idx}",
                )
            )
        session.commit()
        svc = OutlineService(session)
        listed = svc.delete_direction(user, project.id, "dir-del-1")
        assert [d.title for d in listed.items] == ["章A", "章C"]
        assert [d.sort for d in listed.items] == [0, 1]
    finally:
        session.close()


def test_generate_directions_errors_without_titles(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = _worker_user(session)
        from app.domains.projects.models import Project

        project = Project(
            id="proj-dir-3",
            user_id=user.id,
            title="无章",
            biz_type="道路工程",
            current_step="draft",
        )
        session.add(project)
        session.commit()
        svc = OutlineService(session)
        try:
            svc.generate_directions(user, project.id, OutlineGenerateRequest())
            assert False, "expected error"
        except OutlineGenerateError as exc:
            assert "章名" in exc.message
    finally:
        session.close()


def test_directions_user_prompt_contains_direction_keyword() -> None:
    text = directions_user_prompt(
        ["第一章", "第二章"],
        "规划摘录",
        "招文 ctx",
    )
    assert "编写方向" in text
    assert "第一章" in text
    assert "id=ch1" in text
    assert "USER_REQUIREMENTS" in text


def test_directions_system_prompt_asks_structured_agenda() -> None:
    from app.domains.plan.context import directions_system_prompt

    text = directions_system_prompt()
    assert "不少于" in text
    assert "500" in text and "800" in text
    assert "(1)" in text
    assert "不得将多个编号挤在同一行" in text
    assert '"items"' in text or "items" in text
    assert "部位或工序" in text


def test_format_directions_block_truncates_long_body() -> None:
    from app.domains.plan.context import format_directions_block

    long_body = "要点" * 1200
    block = format_directions_block([("ck-a", "章A", long_body)])
    assert block.startswith("编写方向摘要")
    assert "chapter_key=ck-a" in block
    assert "章A" in block
    assert "…" in block
    assert len(block) < len(long_body) + 120


def test_build_parse_context_directions_injects_boq(session: Session) -> None:
    user = _worker_user(session)
    project = Project(
        id="proj-dir-boq",
        user_id=user.id,
        title="清单样例",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    session.add(
        ParseResult(
            project_id=project.id,
            overview_json=json.dumps({"title": "养护", "summary": "黄埭片区"}),
            scores_json="[]",
            boq_text="HDPE双壁波纹管维修更换；GQF型钢伸缩缝",
        )
    )
    session.commit()
    default_ctx = build_parse_context(session, project.id, md_limit=1000)
    dir_ctx = build_parse_context(session, project.id, md_limit=1000, purpose="directions")
    assert "工程量清单摘录" not in default_ctx
    assert "工程量清单摘录" in dir_ctx
    assert "HDPE" in dir_ctx


def test_outline_user_prompt_includes_directions_block() -> None:
    block = "编写方向摘要：\n1. 章A：侧重响应评分要点。\n\n"
    user = outline_user_prompt(
        plan_text="规划",
        parse_ctx="ctx",
        basis_mode="score",
        directions_block=block,
    )
    assert user.startswith("编写方向摘要")
    assert "章A" in user


@pytest.fixture()
def session(client: TestClient) -> Generator[Session, None, None]:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        yield session
    finally:
        session.close()
