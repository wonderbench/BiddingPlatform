"""M5：目录叶子章节与手动保存（不依赖真实 LLM）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.models import User
from app.domains.chapters.handlers import (
    _chapter_quality_flags,
    _effective_score_refs,
    _generate_chapter_content,
    _slice_plan_for_chapter,
)
from app.domains.chapters.models import Chapter
from app.domains.outline.models import OutlineNode
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
from app.main import app
from app.models import Base
from app.domains.auth.enums import UserRole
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


def _token(client: TestClient) -> str:
    password = "Passw0rd1"
    username = "worker_chapters"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def _seed_outline_leaves(client: TestClient, headers: dict[str, str]) -> tuple[str, str, str]:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "M5 样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护"},
            "markdown_text": "# 招标",
            "expected_revision": 1,
        },
    )
    client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})

    parent = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章", "level": 1, "target_words": 2000, "sort": 0},
            ],
            "expected_revision": 1,
        },
    )
    parent_id = parent.json()["data"]["nodes"][0]["id"]

    with_child = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"id": parent_id, "title": "第一章", "level": 1, "target_words": 2000, "sort": 0},
                {
                    "title": "第一节 质量",
                    "level": 2,
                    "target_words": 800,
                    "sort": 1,
                    "parent_id": parent_id,
                },
            ],
            "expected_revision": 2,
        },
    )
    leaf_id = with_child.json()["data"]["nodes"][0]["children"][0]["id"]
    client.post(f"/api/v1/projects/{project_id}/outline/confirm", headers=headers, json={})
    return project_id, parent_id, leaf_id


def test_ensure_chapters_and_patch_without_llm(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert listed.status_code == 200
    chapters = listed.json()["data"]["chapters"]
    assert len(chapters) == 1
    assert chapters[0]["outline_node_id"] == leaf_id
    assert chapters[0]["status"] == "empty"

    chapter_id = chapters[0]["id"]
    detail = client.get(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}", headers=headers
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["id"] == chapter_id
    missing_version = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "省略版本"},
    )
    assert missing_version.status_code == 422
    patched = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "## 质量保障\n\n人工撰写段落。", "expected_version": 1},
    )
    assert patched.status_code == 200
    body = patched.json()["data"]
    assert "质量保障" in body["content_md"]
    assert body["status"] == "draft"
    assert body["version"] >= 2


def test_batch_patch_is_atomic_on_version_conflict(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    first = listed.json()["data"]["chapters"][0]

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        second_node = OutlineNode(
            id="batch-node-2",
            project_id=project_id,
            parent_id=parent_id,
            title="第二节 安全",
            level=2,
            target_words=800,
            sort=2,
        )
        second = Chapter(
            id="batch-chapter-2",
            project_id=project_id,
            outline_node_id=second_node.id,
            content_md="原始第二章。",
            status="draft",
            version=1,
        )
        session.add_all([second_node, second])
        session.commit()
    finally:
        session.close()

    conflict = client.patch(
        f"/api/v1/projects/{project_id}/chapters/batch",
        headers=headers,
        json={
            "changes": [
                {
                    "chapter_id": first["id"],
                    "content_md": "不应写入的第一章。",
                    "expected_version": first["version"],
                },
                {
                    "chapter_id": "batch-chapter-2",
                    "content_md": "不应写入的第二章。",
                    "expected_version": 99,
                },
            ]
        },
    )
    assert conflict.status_code == 409
    after_conflict = client.get(
        f"/api/v1/projects/{project_id}/chapters/{first['id']}", headers=headers
    ).json()["data"]
    assert after_conflict["content_md"] == ""
    assert after_conflict["version"] == first["version"]

    saved = client.patch(
        f"/api/v1/projects/{project_id}/chapters/batch",
        headers=headers,
        json={
            "changes": [
                {
                    "chapter_id": first["id"],
                    "content_md": "第一章批量正文。",
                    "expected_version": first["version"],
                },
                {
                    "chapter_id": "batch-chapter-2",
                    "content_md": "第二章批量正文。",
                    "expected_version": 1,
                },
            ]
        },
    )
    assert saved.status_code == 200
    chapters = saved.json()["data"]["chapters"]
    assert [chapter["content_md"] for chapter in chapters] == [
        "第一章批量正文。",
        "第二章批量正文。",
    ]
    assert [chapter["version"] for chapter in chapters] == [2, 2]


def test_generate_chapter_injects_score_section(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    score_id = "score-chapter-a"
    score_name = "质量保证"
    captured_messages: list = []
    mid_visible: list[str | None] = []

    def fake_stream(**kwargs: object) -> LlmResult:
        captured_messages.append(kwargs.get("messages"))
        on_delta = kwargs.get("on_delta")
        mid = "m" * 500
        if callable(on_delta):
            on_delta(mid)
            # 流式中间态不得写入正式 content_md
            factory = client.sync_session_factory  # type: ignore[attr-defined]
            peek = factory()
            try:
                row = peek.get(Chapter, chapter_id_holder["id"])
                mid_visible.append(row.content_md if row else None)
            finally:
                peek.close()
        final = mid + "\n### 质量\n\n正文段落。"
        if callable(on_delta):
            on_delta(final)
        return LlmResult(
            content=final,
            usage=LlmUsage(prompt_tokens=5, completion_tokens=10, total_tokens=15),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "scores": [
                {
                    "id": score_id,
                    "name": score_name,
                    "points": 6,
                    "detail": "须说明养护质量保障措施",
                },
            ],
            "expected_revision": 1,
        },
    )
    listed = client.get(f"/api/v1/projects/{project_id}/outline", headers=headers)
    nodes = listed.json()["data"]["nodes"]
    parent = nodes[0]
    leaf = parent["children"][0]
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": parent["id"],
                    "title": parent["title"],
                    "level": parent["level"],
                    "target_words": parent["target_words"],
                    "sort": parent["sort"],
                },
                {
                    "id": leaf["id"],
                    "title": leaf["title"],
                    "level": leaf["level"],
                    "target_words": leaf["target_words"],
                    "sort": leaf["sort"],
                    "parent_id": parent["id"],
                    "score_refs": [score_id],
                },
            ],
            "expected_revision": 3,
        },
    )

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    chapter_id_holder: dict[str, str] = {}
    try:
        user = session.query(User).filter(User.username == "worker_chapters").one()
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        chapter_id_holder["id"] = chapter.id
        chapter.status = "generating"
        session.commit()
        _generate_chapter_content(
            session,
            user_id=user.id,
            project_id=project_id,
            chapter=chapter,
            node_title=leaf["title"],
            model_ref_override=None,
            rewrite=False,
            job_id=None,
            outline_node_id=leaf_id,
        )
    finally:
        session.close()

    assert captured_messages
    user_content = next(m.content for m in captured_messages[0] if m.role == "user")
    assert "本章须响应的评分点" in user_content
    assert score_name in user_content
    assert mid_visible
    # 正式稿仅在成功返回后由调用方写入；流式中保持原值（空）
    assert mid_visible[0] in (None, "")
    session2 = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        after = session2.get(Chapter, chapter_id_holder["id"])
        assert after is not None
        # 本测试直接调 handler，成功路径未写库；仅断言中途未污染
        assert (after.content_md or "") == ""
    finally:
        session2.close()


def test_generate_chapter_injects_write_meta(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_messages: list = []

    def fake_stream(**kwargs: object) -> LlmResult:
        captured_messages.append(kwargs.get("messages"))
        return LlmResult(
            content="### 正文\n\n段落。",
            usage=LlmUsage(prompt_tokens=3, completion_tokens=5, total_tokens=8),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, parent_id, leaf_id = _seed_outline_leaves(client, headers)
    write_meta = {
        "chart": True,
        "table": False,
        "image": False,
        "paragraph_mode": "titled",
        "writing_style": "data",
        "direction": "突出工期保障",
        "require": "写清人员配置",
        "knowledge_ids": [],
    }
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": parent_id,
                    "title": "第一章",
                    "level": 1,
                    "target_words": 2000,
                    "sort": 0,
                },
                {
                    "id": leaf_id,
                    "title": "第一节 质量",
                    "level": 2,
                    "target_words": 800,
                    "sort": 1,
                    "parent_id": parent_id,
                    "write_meta": write_meta,
                },
            ],
            "expected_revision": 3,
        },
    )

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        user = session.query(User).filter(User.username == "worker_chapters").one()
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        _generate_chapter_content(
            session,
            user_id=user.id,
            project_id=project_id,
            chapter=chapter,
            node_title="第一节 质量",
            model_ref_override=None,
            rewrite=False,
            job_id=None,
            outline_node_id=leaf_id,
        )
    finally:
        session.close()

    assert captured_messages
    system_content = next(m.content for m in captured_messages[0] if m.role == "system")
    user_content = next(m.content for m in captured_messages[0] if m.role == "user")
    # v6 已去掉写作设置围栏；用户要求与格式契约仍须注入
    assert "## 写作设置" not in user_content
    assert "突出工期保障" in system_content or "突出工期保障" in user_content
    assert "写清人员配置" in system_content or "写清人员配置" in user_content
    assert "paragraph_mode=titled" in system_content
    assert "writing_style=data" in system_content
    assert "chart=true" in system_content


def test_start_write_node_busy_when_generating(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert listed.status_code == 200

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        chapter.status = "generating"
        session.commit()
    finally:
        session.close()

    busy = client.post(
        f"/api/v1/projects/{project_id}/chapters/write",
        headers=headers,
        json={"node_ids": [leaf_id]},
    )
    assert busy.status_code == 409
    body = busy.json()
    assert body["code"] == 40963
    assert "生成中" in body["message"]


def test_start_rewrite_payload_includes_requirements(client: TestClient) -> None:
    import json

    from app.domains.jobs.models import Job

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]

    resp = client.post(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}/rewrite",
        headers=headers,
        json={"requirements": "  本次突出工期闭环  "},
    )
    assert resp.status_code == 200
    job_id = resp.json()["data"]["job_id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        payload = json.loads(job.payload_json or "{}")
        assert payload.get("requirements") == "本次突出工期闭环"
        assert "require" not in payload
    finally:
        session.close()


def test_write_assist_direction_mocked_llm(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[object] = []

    def fake_chat(**kwargs: object) -> LlmResult:
        captured.append(kwargs.get("messages"))
        return LlmResult(
            content="围绕质量保障展开，突出过程控制与验收闭环。",
            usage=LlmUsage(prompt_tokens=3, completion_tokens=8, total_tokens=11),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.chapters.service_assist.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    resp = client.post(
        f"/api/v1/projects/{project_id}/chapters/write-assist",
        headers=headers,
        json={"outline_node_id": leaf_id, "field": "direction"},
    )
    assert resp.status_code == 200
    text = resp.json()["data"]["text"]
    assert "质量保障" in text
    assert captured


def test_text_transform_expand_mocked_llm(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[object] = []

    def fake_chat(**kwargs: object) -> LlmResult:
        captured.append(kwargs.get("messages"))
        return LlmResult(
            content="项目将建立全过程质量保障体系，覆盖材料进场、过程巡检与竣工验收，形成闭环管理。",
            usage=LlmUsage(prompt_tokens=5, completion_tokens=20, total_tokens=25),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.chapters.service_assist.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    resp = client.post(
        f"/api/v1/projects/{project_id}/chapters/text-transform",
        headers=headers,
        json={
            "outline_node_id": leaf_id,
            "action": "expand",
            "selected_text": "建立质量保障体系。",
        },
    )
    assert resp.status_code == 200
    text = resp.json()["data"]["text"]
    assert "质量保障" in text
    assert captured


def test_image_keywords_mocked_llm(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_chat(**kwargs: object) -> LlmResult:
        return LlmResult(
            content='{"keywords":["维卡仪","比表面积仪","抗折试验机","恒温水槽"]}',
            usage=LlmUsage(prompt_tokens=4, completion_tokens=12, total_tokens=16),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.chapters.service_assist.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    resp = client.post(
        f"/api/v1/projects/{project_id}/chapters/image-keywords",
        headers=headers,
        json={
            "outline_node_id": leaf_id,
            "content_excerpt": "本章介绍水泥物理性能检测设备与试验方法。",
        },
    )
    assert resp.status_code == 200
    keywords = resp.json()["data"]["keywords"]
    assert "维卡仪" in keywords
    assert len(keywords) >= 3


def test_handle_write_chapters_persists_model_used_after_refresh(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回归：版本校验 db.refresh 不得冲掉 model_used / knowledge_hits_json。"""
    from uuid import uuid4

    from app.domains.chapters.handlers import handle_write_chapters
    from app.domains.jobs.enums import JobStatus, JobType
    from app.domains.jobs.models import Job

    def fake_stream(**kwargs: object) -> LlmResult:
        on_delta = kwargs.get("on_delta")
        content = "本节写养护质量保障措施与过程检查。"
        if callable(on_delta):
            on_delta(content)
        return LlmResult(
            content=content,
            usage=LlmUsage(prompt_tokens=2, completion_tokens=4, total_tokens=6),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.require_publish",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.rewrite_chapter.require_publish",
        lambda *args, **kwargs: None,
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        user = session.query(User).filter(User.username == "worker_chapters").one()
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        assert chapter.model_used is None
        job = Job(
            id=str(uuid4()),
            type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
            user_id=user.id,
            payload_json='{"node_ids":["' + leaf_id + '"]}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="test-worker",
            claim_generation=1,
        )
        session.add(job)
        session.commit()

        result = handle_write_chapters(session, job, ExecutionClaim.from_job(job))
        session.commit()

        assert result["written"] == 1
        session.refresh(chapter)
        assert chapter.model_used == "prov:model-write"
        assert (chapter.content_md or "").startswith("本节写养护")
        assert chapter.status == "draft"
    finally:
        session.close()


def test_list_chapters_summary_omits_content_body(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    body = "质量保障措施正文若干字"
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": body, "expected_version": 1},
    )

    full = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert full.status_code == 200
    full_row = full.json()["data"]["chapters"][0]
    assert full_row["content_md"] == body
    assert full_row["content_chars"] == len("".join(body.split()))
    assert full.json()["data"].get("summary") is False

    summary = client.get(
        f"/api/v1/projects/{project_id}/chapters",
        headers=headers,
        params={"summary": True},
    )
    assert summary.status_code == 200
    data = summary.json()["data"]
    assert data["summary"] is True
    row = data["chapters"][0]
    assert row["content_md"] == ""
    assert row["content_chars"] == full_row["content_chars"]
    assert row["status"] == full_row["status"]


def test_chapter_quality_flags_soft_markers() -> None:
    title = "质量保障措施"
    # target=100 → hard=max(120,400)=400；须超过硬上限才打 overshoot_gt_120
    overshoot = "字" * 450
    result = _chapter_quality_flags(
        f"# {title}\n\n含若干承诺，并按相关规定执行。\n\n{overshoot}",
        title,
        target_words=100,
    )
    flags = result["flags"]
    assert result["status"] == "failed"
    assert "overshoot_gt_120" in flags
    assert "leading_heading_eq_title" in flags or "forbidden_h1_or_h2" in flags
    assert "placeholder_若干" in flags
    assert "placeholder_相关规定" in flags

    clean = _chapter_quality_flags(
        "本节说明养护频次拟按计划执行。", title, target_words=100
    )
    # 无目标过短可能 warning，但不应 failed
    assert clean["status"] in ("pass", "warning")
    assert "leading_heading_eq_title" not in clean["flags"]


def test_overshoot_gt_120_is_repairable_only() -> None:
    """硬超限可走一次压缩修复；不得与不可修复 fatal 并存时仍开修。"""
    from app.domains.chapters.validators import (
        ChapterMarkdownValidation,
        is_repairable_only,
    )

    only = ChapterMarkdownValidation(status="failed", flags=["overshoot_gt_120"])
    assert is_repairable_only(only) is True
    mixed = ChapterMarkdownValidation(
        status="failed", flags=["overshoot_gt_120", "unsupported_number"]
    )
    assert is_repairable_only(mixed) is False


def test_slice_plan_for_chapter_prefers_heading() -> None:
    plan = (
        "# 总规划\n开篇概况若干。\n\n"
        "## 质量保障措施\n本章写质量闭环与抽检。\n"
        + ("续" * 50)
        + "\n\n## 其他\n无关。"
    )
    sliced = _slice_plan_for_chapter(plan, "质量保障措施", "第一章 / 质量保障措施")
    assert sliced.startswith("## 质量保障措施")
    assert "质量闭环" in sliced
    assert not sliced.startswith("# 总规划")

    # 无命中不回退规划文首，与 match_plan_section 纪律一致
    head = _slice_plan_for_chapter("无匹配标题的规划正文" + ("甲" * 2000), "无关章", "无关章")
    assert head == ""


def test_effective_score_refs_leaf_own_then_nearest_ancestor() -> None:
    """叶子有自身 refs 时只用叶子；无则取最近祖先，不整链合并。"""
    parent = OutlineNode(
        id="p",
        project_id="proj",
        parent_id=None,
        title="一级章",
        level=1,
        target_words=0,
        sort=0,
        score_refs_json='["s_parent", "s_shared"]',
    )
    child = OutlineNode(
        id="c",
        project_id="proj",
        parent_id="p",
        title="叶子节",
        level=2,
        target_words=0,
        sort=0,
        score_refs_json='["s_child", "s_shared"]',
    )
    nodes_map = {"p": parent, "c": child}
    refs = _effective_score_refs(child, nodes_map)
    assert refs == ["s_child", "s_shared"]

    bare = OutlineNode(
        id="b",
        project_id="proj",
        parent_id="p",
        title="无评分叶子",
        level=2,
        target_words=0,
        sort=1,
        score_refs_json="[]",
    )
    nodes_map["b"] = bare
    assert _effective_score_refs(bare, nodes_map) == ["s_parent", "s_shared"]
