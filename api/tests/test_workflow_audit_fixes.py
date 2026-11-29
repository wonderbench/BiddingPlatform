"""后端主链路审核（2026-11-28）七项问题的回归用例：断言修复后的期望行为。"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.admin.models import ActivityLog
from app.domains.auth.models import User
from app.domains.chapters.models import Chapter
from app.domains.export.enums import ExportStatus
from app.domains.export.handlers import ExportJobError, handle_export_docx
from app.domains.export.models import Export
from app.domains.jobs.enums import JobStatus
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.parse.handlers import (
    ParseJobError,
    handle_extract_structure,
    handle_parse_markdown,
    handle_parse_mineru,
)
from app.domains.parse.models import ParseResult
from app.domains.plan.handlers import PlanJobError, handle_gen_plan
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project, ProjectRevisionSnapshot
from app.domains.projects.snapshots import write_snapshot
from tests.test_chapters import _seed_outline_leaves
from tests.test_gate_b_remaining import _seed_project_at_write, _token, client  # noqa: F401


def _session(client: TestClient) -> Session:
    return client.sync_session_factory()  # type: ignore[attr-defined]


def _headers(client: TestClient, username: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(client, username)}"}


def _user_id(client: TestClient, username: str) -> str:
    session = _session(client)
    try:
        return session.query(User).filter(User.username == username).one().id
    finally:
        session.close()


def _seed_write_project(client: TestClient, username: str) -> tuple[dict[str, str], str, str]:
    headers = _headers(client, username)
    session = _session(client)
    try:
        user = session.query(User).filter(User.username == username).one()
        pid = _seed_project_at_write(session, user.id)
        chapter_id = session.scalars(select(Chapter.id).where(Chapter.project_id == pid)).one()
    finally:
        session.close()
    return headers, pid, chapter_id


def _restore(client: TestClient, headers: dict[str, str], pid: str, snap_id: str):
    return client.post(
        f"/api/v1/projects/{pid}/revision-snapshots/{snap_id}/restore", headers=headers
    )


# ---------- 1. 换标段后恢复快照 ----------

_LOTS = [{"id": "lot-1", "name": "甲标段"}, {"id": "lot-2", "name": "乙标段"}]


def _seed_lots(client: TestClient, pid: str, chapter_id: str, *, lots: list[dict]) -> None:
    session = _session(client)
    try:
        session.add(
            ParseResult(
                project_id=pid,
                overview_json=json.dumps(
                    {"lots": lots, "selected_lot_id": lots[0]["id"], "lot_locked": True},
                    ensure_ascii=False,
                ),
                scores_json="[]",
                veto_json="[]",
                quality_json="{}",
            )
        )
        session.get(Chapter, chapter_id).content_md = "甲标段专用施工内容"
        session.commit()
    finally:
        session.close()


def test_restore_rejects_snapshot_from_other_lot(client: TestClient) -> None:
    headers, pid, chapter_id = _seed_write_project(client, "audit_lot")
    _seed_lots(client, pid, chapter_id, lots=_LOTS)

    switched = client.patch(
        f"/api/v1/projects/{pid}/parse-result",
        headers=headers,
        json={"overview": {"selected_lot_id": "lot-2"}, "relock_lot": True, "expected_revision": 1},
    )
    assert switched.status_code == 200, switched.text
    items = client.get(f"/api/v1/projects/{pid}/revision-snapshots", headers=headers).json()[
        "data"
    ]["items"]
    lot_a_snap = items[0]["id"]

    resp = _restore(client, headers, pid, lot_a_snap)
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == 40922
    assert "甲标段" in resp.json()["message"] and "乙标段" in resp.json()["message"]
    session = _session(client)
    try:
        assert session.get(Project, pid).current_step == "extract"
        assert not session.scalars(select(Chapter).where(Chapter.project_id == pid)).all()
    finally:
        session.close()

    # 切回甲标段后，同标段快照可以取回原文
    session = _session(client)
    try:
        row = session.get(ParseResult, pid)
        ov = json.loads(row.overview_json)
        ov["selected_lot_id"] = "lot-1"
        row.overview_json = json.dumps(ov, ensure_ascii=False)
        session.commit()
    finally:
        session.close()
    resp = _restore(client, headers, pid, lot_a_snap)
    assert resp.status_code == 200, resp.text
    session = _session(client)
    try:
        assert session.get(Chapter, chapter_id).content_md == "甲标段专用施工内容"
    finally:
        session.close()


@pytest.mark.parametrize(
    ("lots", "expected_status"),
    [(_LOTS, 409), (_LOTS[:1], 200)],
    ids=["multi_lot_rejected", "single_lot_allowed"],
)
def test_restore_legacy_snapshot_without_lot(
    client: TestClient, lots: list[dict], expected_status: int
) -> None:
    headers, pid, chapter_id = _seed_write_project(client, f"audit_legacy_{len(lots)}")
    _seed_lots(client, pid, chapter_id, lots=lots)
    session = _session(client)
    try:
        snap_id = write_snapshot(session, pid, from_step="write", to_step="outline", actor_user_id=None)
        row = session.get(ProjectRevisionSnapshot, snap_id)
        payload = json.loads(row.payload_json)
        payload["meta"].pop("selected_lot_id")
        row.payload_json = json.dumps(payload, ensure_ascii=False)
        session.commit()
    finally:
        session.close()

    resp = _restore(client, headers, pid, snap_id)
    assert resp.status_code == expected_status, resp.text


def _restore_confirm(client: TestClient, headers: dict[str, str], pid: str, snap_id: str):
    return client.post(
        f"/api/v1/projects/{pid}/revision-snapshots/{snap_id}/restore",
        headers=headers,
        json={"confirm_unknown_lot": True},
    )


def _legacy_snapshot(client: TestClient, pid: str) -> str:
    session = _session(client)
    try:
        snap_id = write_snapshot(session, pid, from_step="write", to_step="outline", actor_user_id=None)
        row = session.get(ProjectRevisionSnapshot, snap_id)
        payload = json.loads(row.payload_json)
        payload["meta"].pop("selected_lot_id")
        row.payload_json = json.dumps(payload, ensure_ascii=False)
        session.commit()
        return snap_id
    finally:
        session.close()


def _override_activity_count(client: TestClient, pid: str) -> int:
    session = _session(client)
    try:
        return session.query(ActivityLog).filter(
            ActivityLog.project_id == pid,
            ActivityLog.action == "project.restore_snapshot_unknown_lot",
        ).count()
    finally:
        session.close()


def test_restore_legacy_snapshot_multi_lot_needs_confirmation(client: TestClient) -> None:
    headers, pid, chapter_id = _seed_write_project(client, "audit_legacy_confirm")
    _seed_lots(client, pid, chapter_id, lots=_LOTS)
    snap_id = _legacy_snapshot(client, pid)

    refused = _restore(client, headers, pid, snap_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == 40922
    assert refused.json()["data"] == {"reason": "lot_unknown"}
    assert _override_activity_count(client, pid) == 0

    allowed = _restore_confirm(client, headers, pid, snap_id)
    assert allowed.status_code == 200, allowed.text
    assert _override_activity_count(client, pid) == 1


def test_restore_lot_mismatch_not_overridable(client: TestClient) -> None:
    headers, pid, chapter_id = _seed_write_project(client, "audit_mismatch_confirm")
    _seed_lots(client, pid, chapter_id, lots=_LOTS)
    switched = client.patch(
        f"/api/v1/projects/{pid}/parse-result",
        headers=headers,
        json={"overview": {"selected_lot_id": "lot-2"}, "relock_lot": True, "expected_revision": 1},
    )
    assert switched.status_code == 200, switched.text
    snap_id = client.get(f"/api/v1/projects/{pid}/revision-snapshots", headers=headers).json()[
        "data"
    ]["items"][0]["id"]

    resp = _restore_confirm(client, headers, pid, snap_id)
    assert resp.status_code == 409
    assert resp.json()["data"] == {"reason": "lot_mismatch"}
    assert _override_activity_count(client, pid) == 0


# ---------- 3. 恢复后旧编辑窗口不得覆盖新稿 ----------


def test_restore_invalidates_versions_issued_before_restore(client: TestClient) -> None:
    headers, pid, chapter_id = _seed_write_project(client, "audit_version")
    session = _session(client)
    try:
        snap_id = write_snapshot(session, pid, from_step="write", to_step="outline", actor_user_id=None)
        session.commit()
    finally:
        session.close()

    # 旧窗口从版本 3 存出版本 4
    old = client.patch(
        f"/api/v1/projects/{pid}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "旧窗口稿", "expected_version": 3},
    )
    assert old.status_code == 200, old.text
    stale_version = old.json()["data"]["version"]
    assert stale_version == 4

    assert _restore(client, headers, pid, snap_id).status_code == 200
    fresh = client.get(f"/api/v1/projects/{pid}/chapters", headers=headers).json()["data"][
        "chapters"
    ][0]
    assert fresh["version"] > stale_version
    saved = client.patch(
        f"/api/v1/projects/{pid}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "恢复后新稿", "expected_version": fresh["version"]},
    )
    assert saved.status_code == 200, saved.text

    single = client.patch(
        f"/api/v1/projects/{pid}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "旧窗口覆盖", "expected_version": stale_version},
    )
    assert single.status_code == 409, single.text
    batch = client.patch(
        f"/api/v1/projects/{pid}/chapters/batch",
        headers=headers,
        json={
            "changes": [
                {"chapter_id": chapter_id, "content_md": "旧窗口覆盖", "expected_version": stale_version}
            ]
        },
    )
    assert batch.status_code == 409, batch.text
    session = _session(client)
    try:
        assert session.get(Chapter, chapter_id).content_md == "恢复后新稿"
    finally:
        session.close()


# ---------- 2. 入队后改稿，导出不得超出预检放行范围 ----------


def _start_export(client: TestClient, headers: dict[str, str], body: dict | None = None):
    project_id, _parent, _leaf = _seed_outline_leaves(client, headers)
    chapter = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers).json()[
        "data"
    ]["chapters"][0]
    saved = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter['id']}",
        headers=headers,
        json={"content_md": "预检通过的正文。", "expected_version": chapter["version"]},
    )
    assert saved.status_code == 200, saved.text
    started = client.post(f"/api/v1/projects/{project_id}/export", headers=headers, json=body or {})
    assert started.status_code == 200, started.text
    return project_id, saved.json()["data"], started.json()["data"]


def _run_export(client: TestClient, job_id: str) -> dict:
    session = _session(client)
    try:
        job = session.get(Job, job_id)
        return handle_export_docx(session, job, ExecutionClaim.from_job(job))
    finally:
        session.close()


_MISSING_IMAGE = f"![示意图](/api/v1/images/images/{uuid4()}/file)"


def test_export_rejects_content_changed_after_enqueue(client: TestClient) -> None:
    headers = _headers(client, "audit_export")
    project_id, chapter, started = _start_export(client, headers)
    changed = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter['id']}",
        headers=headers,
        json={"content_md": f"新正文。\n\n{_MISSING_IMAGE}", "expected_version": chapter["version"]},
    )
    assert changed.status_code == 200, changed.text

    with pytest.raises(ExportJobError) as exc:
        _run_export(client, started["job_id"])
    assert exc.value.retryable is False
    status = client.get(f"/api/v1/exports/{started['export_id']}", headers=headers).json()["data"]
    assert status["status"] == "failed"
    assert "重新预检" in status["error"]
    assert status["download_ready"] is False


def test_export_rechecks_images_for_legacy_job_without_fingerprint(client: TestClient) -> None:
    headers = _headers(client, "audit_export_img")
    project_id, chapter, started = _start_export(client, headers)
    session = _session(client)
    try:
        job = session.get(Job, started["job_id"])
        payload = json.loads(job.payload_json)
        payload.pop("content_fingerprint")
        job.payload_json = json.dumps(payload, ensure_ascii=False)
        row = session.get(Chapter, chapter["id"])
        row.content_md = f"正文。\n\n{_MISSING_IMAGE}"
        session.commit()
    finally:
        session.close()
    with pytest.raises(ExportJobError, match="图片"):
        _run_export(client, started["job_id"])


def test_export_unchanged_content_still_succeeds(client: TestClient) -> None:
    headers = _headers(client, "audit_export_ok")
    _project_id, _chapter, started = _start_export(client, headers)
    result = _run_export(client, started["job_id"])
    assert result["formal_published"] is True


# ---------- 7. 取消分册导出须终态化全部分册 ----------


def test_cancel_split_export_finalizes_every_volume(client: TestClient) -> None:
    headers = _headers(client, "audit_split")
    user_id = _user_id(client, "audit_split")
    session = _session(client)
    try:
        pid = str(uuid4())
        session.add(Project(id=pid, user_id=user_id, title="分册取消", biz_type="其他", current_step="export"))
        ids = [str(uuid4()), str(uuid4())]
        for export_id in ids:
            session.add(Export(id=export_id, project_id=pid, status=ExportStatus.PENDING.value))
        job = JobService(session).create_job(
            JobCreateInput(
                type="export_docx",
                project_id=pid,
                user_id=user_id,
                payload={
                    "export_id": ids[0],
                    "export_ids": [
                        {"export_id": i, "l1_node_id": str(uuid4()), "title": f"第{n}册"}
                        for n, i in enumerate(ids)
                    ],
                },
            )
        )
        job_id = job.id
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == JobStatus.CANCELLED.value
    listed = client.get(f"/api/v1/projects/{pid}/exports", headers=headers).json()["data"]["items"]
    assert sorted(item["status"] for item in listed) == ["failed", "failed"]
    assert all(item["error"] == "用户取消" for item in listed)


# ---------- 4. 规划失败 / 取消后可手工保存 ----------


def _seed_plan_project(client: TestClient, username: str) -> tuple[dict[str, str], str]:
    headers = _headers(client, username)
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "规划接续", "biz_type": "道路工程", "current_step": "extract"},
    )
    pid = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{pid}/parse-result",
        headers=headers,
        json={"overview": {"title": "养护"}, "markdown_text": "# 招标", "expected_revision": 1},
    )
    client.post(
        f"/api/v1/projects/{pid}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    return headers, pid


def _save_plan(client: TestClient, headers: dict[str, str], pid: str, **extra):
    plan = client.get(f"/api/v1/projects/{pid}/plan", headers=headers).json()["data"]
    return plan, client.put(
        f"/api/v1/projects/{pid}/plan",
        headers=headers,
        json={"content_md": "手工规划", "expected_revision": plan["revision"], **extra},
    )


def test_plan_manual_save_after_missing_model_failure(client: TestClient) -> None:
    headers, pid = _seed_plan_project(client, "audit_plan_cfg")
    job_id = client.post(f"/api/v1/projects/{pid}/plan/generate", headers=headers, json={}).json()[
        "data"
    ]["job_id"]
    session = _session(client)
    try:
        job = session.get(Job, job_id)
        with pytest.raises(PlanJobError) as exc:
            handle_gen_plan(session, job, ExecutionClaim.from_job(job))
        assert exc.value.retryable is False
        assert "手工" in exc.value.message
    finally:
        session.close()

    plan, resp = _save_plan(client, headers, pid)
    assert plan["generating"] is False
    assert resp.status_code == 200, resp.text


def test_plan_manual_save_after_cancel_before_draft(client: TestClient) -> None:
    headers, pid = _seed_plan_project(client, "audit_plan_cancel")
    job_id = client.post(f"/api/v1/projects/{pid}/plan/generate", headers=headers, json={}).json()[
        "data"
    ]["job_id"]
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers).status_code == 200

    plan, resp = _save_plan(client, headers, pid)
    assert plan["generating"] is False and plan["draft_revision"] is None
    assert resp.status_code == 200, resp.text


def test_plan_cancel_with_partial_draft_keeps_conflict_guard(client: TestClient) -> None:
    headers, pid = _seed_plan_project(client, "audit_plan_draft")
    job_id = client.post(f"/api/v1/projects/{pid}/plan/generate", headers=headers, json={}).json()[
        "data"
    ]["job_id"]
    session = _session(client)
    try:
        row = session.get(WritingPlan, pid)
        meta = json.loads(row.meta_json)
        meta["draft_md"] = "已流出的部分草稿"
        row.meta_json = json.dumps(meta, ensure_ascii=False)
        session.commit()
    finally:
        session.close()
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers).status_code == 200

    plan, resp = _save_plan(client, headers, pid)
    assert plan["generating"] is False
    assert plan["draft_revision"] is not None
    assert resp.status_code == 409
    _plan, resp = _save_plan(
        client, headers, pid, expected_draft_revision=plan["draft_revision"]
    )
    # 草稿版本匹配后进入失败草稿的篇幅门禁（不再是版本冲突）
    assert resp.json()["code"] != 40941, resp.text


# ---------- 5. 主招文为 Markdown 时补遗参与重抽 ----------


def test_markdown_parse_keeps_addendum_for_preview_and_re_extract(client: TestClient) -> None:
    headers = _headers(client, "audit_addendum")
    pid = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "补遗重抽", "biz_type": "道路工程", "current_step": "extract"},
    ).json()["data"]["id"]
    main = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "md"},
        files={"file": ("tender.md", "# 招标文件\n\n## 工程概况\n道路养护。\n".encode(), "text/markdown")},
    ).json()["data"]
    for name, mark in (("add1.md", "专项沉降复测"), ("add2.md", "夜间施工许可")):
        resp = client.post(
            f"/api/v1/projects/{pid}/sources",
            headers=headers,
            data={"kind": "addendum"},
            files={"file": (name, f"## {mark}\n{mark}要求。\n".encode(), "text/markdown")},
        )
        assert resp.status_code == 200, resp.text

    job_id = client.post(
        f"/api/v1/projects/{pid}/parse",
        headers=headers,
        json={"mode": "markdown", "source_file_id": main["id"], "quality_tier": "light"},
    ).json()["data"]["job_id"]
    session = _session(client)
    try:
        job = session.get(Job, job_id)
        result = handle_parse_markdown(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        session.close()

    def _markdown() -> str:
        return client.get(
            f"/api/v1/projects/{pid}/parse-result/markdown?max_chars=100000", headers=headers
        ).json()["data"]["content_md"]

    first = _markdown()
    assert "专项沉降复测" in first and "夜间施工许可" in first
    assert "# 补遗 add1.md" in first

    for _ in range(2):
        resp = client.post(f"/api/v1/projects/{pid}/parse-result/re-extract", headers=headers, json={})
        assert resp.status_code == 200, resp.text
        session = _session(client)
        try:
            job = session.get(Job, resp.json()["data"]["job_id"])
            result = handle_extract_structure(session, job, ExecutionClaim.from_job(job))
            JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
        finally:
            session.close()
    again = _markdown()
    assert again == first
    assert again.count("专项沉降复测要求") == 1

    # 上传原件保持原样
    session = _session(client)
    try:
        from app.domains.sources.models import SourceFile

        assert session.get(ParseResult, pid).markdown_path != session.get(SourceFile, main["id"]).path
    finally:
        session.close()


# ---------- 6. 未配置 MinerU：任务失败即同步项目状态 ----------


def test_mineru_missing_token_marks_project_failed(client: TestClient) -> None:
    headers = _headers(client, "audit_mineru")
    pid = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "缺 MinerU", "biz_type": "道路工程", "current_step": "extract"},
    ).json()["data"]["id"]
    source = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "original"},
        files={"file": ("tender.pdf", b"%PDF-1.4\n%fake\n", "application/pdf")},
    )
    assert source.status_code == 200, source.text
    job_id = client.post(
        f"/api/v1/projects/{pid}/parse",
        headers=headers,
        json={"mode": "mineru", "source_file_id": source.json()["data"]["id"]},
    ).json()["data"]["job_id"]

    session = _session(client)
    try:
        job = session.get(Job, job_id)
        with pytest.raises(ParseJobError) as exc:
            handle_parse_mineru(session, job, ExecutionClaim.from_job(job))
        assert exc.value.retryable is False
        JobRepository(session).mark_failed(job, exc.value.message)
    finally:
        session.close()

    detail = client.get(f"/api/v1/projects/{pid}", headers=headers).json()["data"]
    assert detail["parse_status"] == "failed"

    # 改走手工补录后，旧任务的失败不得覆盖新状态
    patched = client.patch(
        f"/api/v1/projects/{pid}/parse-result",
        headers=headers,
        json={"overview": {"title": "补录"}, "markdown_text": "# 补录招文", "expected_revision": 1},
    )
    assert patched.status_code == 200, patched.text
    session = _session(client)
    try:
        job = session.get(Job, job_id)
        JobRepository(session).mark_failed(job, "迟到的失败")
    finally:
        session.close()
    assert client.get(f"/api/v1/projects/{pid}", headers=headers).json()["data"]["parse_status"] == "manual"
