"""章方向编辑弹窗：字段往返、应用预览与 prompt（零 LLM）。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.enums import UserRole
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.schemas import (
    OutlineDirectionApplyPreviewRequest,
    OutlineDirectionUpdateRequest,
)
from app.domains.outline.service import OutlineService
from app.domains.plan.context import (
    chapter_preview_user_prompt,
    direction_one_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from tests.auth_helpers import create_user
from tests.test_outline_directions import client as directions_client


@pytest.fixture()
def client(directions_client: TestClient) -> TestClient:
    return directions_client


def _seed_project(session: Session, project_id: str, user_id: str) -> Project:
    project = Project(
        id=project_id,
        user_id=user_id,
        title="方向编辑",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    session.add(
        WritingPlan(
            project_id=project_id,
            content_md="# 规划",
            meta_json=json.dumps({"catalog_chapters": ["第一章 概况", "第二章 质量"]}),
        )
    )
    session.commit()
    return project


def test_update_direction_fields_roundtrip(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = create_user(session, "dir_edit_worker", UserRole.WORKER.value, password="Passw0rd1")
        project = _seed_project(session, "proj-dir-edit-1", user.id)
        direction = OutlineDirection(
            id="dir-edit-1",
            project_id=project.id,
            sort=0,
            title="第一章 概况",
            content_md="旧内容",
        )
        session.add(direction)
        session.commit()
        svc = OutlineService(session)
        updated = svc.update_direction(
            user,
            project.id,
            direction.id,
            OutlineDirectionUpdateRequest(
                content_md="1. 突出工程概况。\n2. 响应评分要点。",
                catalog_style="专业",
                catalog_level=5,
                extra_require="强调数据与规范",
            ),
        )
        assert updated.catalog_style == "专业"
        assert updated.catalog_level == 5
        assert "评分要点" in updated.content_md
        assert updated.extra_require == "强调数据与规范"
        listed = svc.list_directions(user, project.id)
        assert listed.items[0].catalog_level == 5
    finally:
        session.close()


def test_apply_preview_merges_subtree_without_llm(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = create_user(session, "dir_apply_worker", UserRole.WORKER.value, password="Passw0rd1")
        project = _seed_project(session, "proj-dir-edit-2", user.id)
        direction = OutlineDirection(
            id="dir-apply-1",
            project_id=project.id,
            sort=0,
            title="第一章 概况",
            content_md="编写方向",
            preview_json=json.dumps(
                [
                    {"title": "第一章 概况", "level": 1},
                    {"title": "一、工程概况", "level": 2},
                    {"title": "二、建设目标", "level": 2},
                ],
                ensure_ascii=False,
            ),
        )
        session.add(direction)
        old_child = OutlineNode(
            id="node-old-1",
            project_id=project.id,
            parent_id=None,
            title="第一章 概况",
            level=1,
            target_words=0,
            sort=0,
        )
        session.add(old_child)
        session.add(
            OutlineNode(
                id="node-old-2",
                project_id=project.id,
                parent_id=old_child.id,
                title="旧小节",
                level=2,
                target_words=0,
                sort=0,
            )
        )
        session.commit()

        svc = OutlineService(session)
        result = svc.apply_direction_preview(
            user,
            project.id,
            direction.id,
            OutlineDirectionApplyPreviewRequest(catalog_style="简洁"),
        )
        assert result.direction.catalog_style == "简洁"
        flat = session.scalars(select(OutlineNode).where(OutlineNode.project_id == project.id)).all()
        titles = {n.title for n in flat}
        assert "旧小节" not in titles
        assert "一、工程概况" in titles
        assert "二、建设目标" in titles
        assert len(result.outline.nodes) == 1
        assert len(result.outline.nodes[0].children) == 2
    finally:
        session.close()


def test_apply_preview_blocks_when_descendant_has_chapter(client: TestClient) -> None:
    from app.domains.chapters.models import Chapter
    from app.domains.outline.errors import OutlineNodeDeleteBlockedError

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = create_user(session, "dir_block_worker", UserRole.WORKER.value, password="Passw0rd1")
        project = _seed_project(session, "proj-dir-block-1", user.id)
        direction = OutlineDirection(
            id="dir-block-1",
            project_id=project.id,
            sort=0,
            title="第一章 概况",
            content_md="方向",
            preview_json=json.dumps(
                [
                    {"title": "第一章 概况", "level": 1},
                    {"title": "一、新小节", "level": 2},
                ],
                ensure_ascii=False,
            ),
        )
        session.add(direction)
        root = OutlineNode(
            id="node-block-root",
            project_id=project.id,
            parent_id=None,
            title="第一章 概况",
            level=1,
            target_words=0,
            sort=0,
        )
        child = OutlineNode(
            id="node-block-child",
            project_id=project.id,
            parent_id=root.id,
            title="旧小节",
            level=2,
            target_words=0,
            sort=0,
        )
        session.add(root)
        session.add(child)
        session.add(
            Chapter(
                id="ch-block-1",
                project_id=project.id,
                outline_node_id=child.id,
                content_md="已有正式正文，不可级联删除",
                status="ready",
            )
        )
        session.commit()
        svc = OutlineService(session)
        with pytest.raises(OutlineNodeDeleteBlockedError):
            svc.apply_direction_preview(
                user,
                project.id,
                direction.id,
                OutlineDirectionApplyPreviewRequest(),
            )
        # 正文与旧节点仍在
        assert session.get(Chapter, "ch-block-1") is not None
        assert session.get(OutlineNode, "node-block-child") is not None
    finally:
        session.close()


def test_direction_one_user_prompt_numbered_style() -> None:
    text = direction_one_user_prompt(
        "第二章 质量",
        "规划摘录",
        "招文 ctx",
        current_content="旧方向",
        extra_require="补充",
    )
    assert "强制格式" in text
    assert "(1)" in text
    assert "280-650" in text
    assert "六维" in text
    assert "禁止把多个" in text
    assert "第二章 质量" in text
    assert "旧方向" in text
    assert "补充" in text
    assert "400-1200" not in text


def test_chapter_preview_user_prompt_contains_level_hint() -> None:
    text = chapter_preview_user_prompt(
        "第一章",
        "方向正文",
        "规划",
        "ctx",
        catalog_style="拆解",
        catalog_level=6,
        extra_require="更细",
    )
    assert "JSON 数组" in text
    assert "拆解" in text
    assert "6 级" in text
    assert "更细" in text
