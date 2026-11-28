"""回退快照恢复：回退 → 恢复后正文/目录/规划一字不差，恢复本身可撤销。"""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.outline.models import OutlineNode
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project, ProjectRevisionSnapshot
from app.domains.projects.snapshots import SNAPSHOT_KEEP, write_snapshot
from tests.test_gate_b_remaining import _seed_project_at_write, _token, client  # noqa: F401


def _setup(client: TestClient, username: str) -> tuple[dict[str, str], str]:
    headers = {"Authorization": f"Bearer {_token(client, username)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        user = session.query(User).filter(User.username == username).one()
        pid = _seed_project_at_write(session, user.id)
    finally:
        session.close()
    return headers, pid


def _state(client: TestClient, pid: str) -> dict:
    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        project = session.get(Project, pid)
        plan = session.get(WritingPlan, pid)
        nodes = sorted(
            (n.id, n.parent_id, n.title, n.level, n.sort)
            for n in session.scalars(select(OutlineNode).where(OutlineNode.project_id == pid))
        )
        chapters = sorted(
            (c.id, c.outline_node_id, c.content_md, c.status)
            for c in session.scalars(select(Chapter).where(Chapter.project_id == pid))
        )
        return {
            "step": project.current_step if project else None,
            "plan": (plan.content_md, plan.confirmed) if plan else None,
            "nodes": nodes,
            "chapters": chapters,
        }
    finally:
        session.close()


def test_rollback_then_restore_roundtrip(client: TestClient) -> None:
    headers, pid = _setup(client, "restore_u1")
    before = _state(client, pid)
    assert before["chapters"] and before["chapters"][0][2] == "已有正文"

    resp = client.post(f"/api/v1/projects/{pid}/rollback", headers=headers, json={"to": "extract"})
    assert resp.status_code == 200, resp.text
    snap_id = resp.json()["data"]["snapshot_id"]
    wiped = _state(client, pid)
    assert wiped["nodes"] == [] and wiped["chapters"] == []
    assert wiped["plan"] == ("", False)

    listed = client.get(f"/api/v1/projects/{pid}/revision-snapshots", headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    assert items[0]["id"] == snap_id
    assert items[0]["reason"] == "rollback"
    assert items[0]["chapters_with_content"] == 1
    assert items[0]["outline_nodes"] == 2
    assert items[0]["has_plan"] is True

    resp = client.post(
        f"/api/v1/projects/{pid}/revision-snapshots/{snap_id}/restore", headers=headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["restored_step"] == "write"
    assert body["restored_chapters"] == 1
    assert body["restored_outline_nodes"] == 2
    assert body["restored_plan"] is True

    after = _state(client, pid)
    assert after == before

    # 恢复前自动拍的快照可再恢复回"已回退"状态
    pre_id = body["pre_restore_snapshot_id"]
    items = client.get(f"/api/v1/projects/{pid}/revision-snapshots", headers=headers).json()[
        "data"
    ]["items"]
    assert items[0]["id"] == pre_id and items[0]["reason"] == "pre_restore"
    resp = client.post(f"/api/v1/projects/{pid}/revision-snapshots/{pre_id}/restore", headers=headers)
    assert resp.status_code == 200, resp.text
    assert _state(client, pid) == wiped


def test_restore_normalizes_generating_and_legacy_payload(client: TestClient) -> None:
    headers, pid = _setup(client, "restore_u2")
    node_id = str(uuid4())
    legacy = {
        "plan": {"content_md": "旧规划", "meta_json": None, "model_ref": None, "confirmed": True, "revision": 1},
        "outline_nodes": [
            {"id": node_id, "parent_id": None, "title": "旧章", "level": 1, "target_words": 50, "sort": 0}
        ],
        "directions": [],
        "chapters": [
            {
                "id": str(uuid4()),
                "outline_node_id": node_id,
                "content_md": "半截正文",
                "status": ChapterStatus.GENERATING.value,
                "version": 1,
            }
        ],
        "node_knowledge_refs": [
            {"outline_node_id": node_id, "knowledge_item_id": "gone", "sort_order": 0, "selected_by": "user"}
        ],
        "chapter_image_refs": [],
        "chapter_knowledge_evidence": [],
    }
    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        snap = ProjectRevisionSnapshot(
            id=str(uuid4()),
            project_id=pid,
            from_step="write",
            to_step="extract",
            payload_json=json.dumps(legacy, ensure_ascii=False),
        )
        session.add(snap)
        session.commit()
        snap_id = snap.id
    finally:
        session.close()

    resp = client.post(f"/api/v1/projects/{pid}/revision-snapshots/{snap_id}/restore", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["skipped_refs"] == 1
    state = _state(client, pid)
    assert state["plan"] == ("旧规划", True)
    assert [n[2] for n in state["nodes"]] == ["旧章"]
    assert state["chapters"][0][2:] == ("半截正文", ChapterStatus.DRAFT.value)


def test_restore_access_and_not_found(client: TestClient) -> None:
    headers, pid = _setup(client, "restore_u3")
    snap_id = client.post(
        f"/api/v1/projects/{pid}/rollback", headers=headers, json={"to": "outline"}
    ).json()["data"]["snapshot_id"]

    other = {"Authorization": f"Bearer {_token(client, 'restore_other')}"}
    resp = client.post(f"/api/v1/projects/{pid}/revision-snapshots/{snap_id}/restore", headers=other)
    assert resp.status_code in (403, 404)
    resp = client.get(f"/api/v1/projects/{pid}/revision-snapshots", headers=other)
    assert resp.status_code in (403, 404)

    resp = client.post(f"/api/v1/projects/{pid}/revision-snapshots/{uuid4()}/restore", headers=headers)
    assert resp.status_code == 404
    assert resp.json()["code"] == 40404


def test_snapshots_pruned_to_keep_limit(client: TestClient) -> None:
    _headers, pid = _setup(client, "restore_u4")
    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        for _ in range(SNAPSHOT_KEEP + 5):
            write_snapshot(session, pid, from_step="write", to_step="outline", actor_user_id=None)
        session.commit()
        count = len(
            list(
                session.scalars(
                    select(ProjectRevisionSnapshot.id).where(ProjectRevisionSnapshot.project_id == pid)
                )
            )
        )
    finally:
        session.close()
    assert count == SNAPSHOT_KEEP
