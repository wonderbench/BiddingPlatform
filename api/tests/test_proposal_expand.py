"""已有方案扩写：标题归一化与映射、预览/确认写入、只填空白、待处理区（无真实 LLM）。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.handlers import handle_write_chapters
from app.domains.chapters.models import Chapter
from app.domains.chapters.proposal_match import match_leaves, normalize_title, split_sections
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401


@pytest.mark.parametrize(
    "raw",
    [
        "施工方案",
        "1.2.3 施工方案",
        "1.2.3施工方案",
        "第一章 施工方案",
        "第3节　施工方案",
        "（一）施工方案",
        "(二) 施工方案",
        "一、施工方案",
        "1、施工方案",
        "2) 施工方案",
        "施工 方案：",
        "## 施工方案".lstrip("# "),
    ],
)
def test_normalize_title_strips_numbering_and_punct(raw: str) -> None:
    assert normalize_title(raw) == "施工方案"


def test_normalize_title_keeps_year_prefix() -> None:
    assert normalize_title("2024年度计划") == "2024年度计划"


def test_match_leaves_order_exact_then_normalized_then_fuzzy() -> None:
    md = (
        "# 质量保证措施\n\nA\n\n"
        "# 1.2 进度计划\n\nB\n\n"
        "# 安全文明施工保障措施方案\n\nC\n\n"
        "# 完全无关的附录\n\nD\n"
    )
    sections = split_sections(md)
    leaves = [("l1", "质量保证措施"), ("l2", "进度计划"), ("l3", "安全文明施工保障措施"), ("l4", "设备配置")]
    matches = match_leaves(leaves, sections)
    assert (matches["l1"].kind, matches["l1"].confidence) == ("exact", 1.0)
    assert matches["l2"].kind == "normalized"
    assert matches["l3"].kind == "fuzzy" and matches["l3"].confidence >= 0.8
    assert "l4" not in matches


def test_match_leaves_section_used_once_and_empty_body_skipped() -> None:
    sections = split_sections("# 概述\n\n# 概述\n\n内容\n")
    matches = match_leaves([("a", "概述"), ("b", "概述")], sections)
    assert list(matches) == ["a"]
    assert sections[matches["a"].section_index].body == "内容"


def _add_leaves(client: TestClient, project_id: str, parent_id: str, titles: list[str]) -> list[str]:
    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        ids = []
        for i, title in enumerate(titles):
            node = OutlineNode(
                id=str(uuid4()),
                project_id=project_id,
                parent_id=parent_id,
                title=title,
                level=2,
                target_words=500,
                sort=10 + i,
            )
            session.add(node)
            ids.append(node.id)
        session.commit()
        return ids
    finally:
        session.close()


def _setup(client: TestClient):
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, parent_id, leaf_id = _seed_outline_leaves(client, headers)
    extra = _add_leaves(client, project_id, parent_id, ["第二节 进度", "第三节 安全"])
    base = f"/api/v1/projects/{project_id}"
    return headers, base, project_id, leaf_id, extra


MD = "# 1.1 质量\n\n质量原文。\n\n# 进度\n\n进度原文。\n\n# 附录一\n\n附录内容。\n"


def _preview(client, headers, base, md=MD):
    resp = client.post(f"{base}/chapters/import-proposal/preview", headers=headers, json={"content_md": md})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_preview_statuses_and_no_writes(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    # 质量叶子已有不同内容 -> conflict
    ch = client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    quality = next(c for c in ch if c["outline_node_id"] == leaf_id)
    client.patch(
        f"{base}/chapters/{quality['id']}",
        headers=headers,
        json={"content_md": "旧内容", "expected_version": quality["version"]},
    )
    before = client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    data = _preview(client, headers, base)
    by_node = {r["outline_node_id"]: r for r in data["leaves"]}
    assert by_node[leaf_id]["status"] == "conflict"
    assert by_node[leaf_id]["section_title"] == "1.1 质量"
    assert by_node[extra[0]]["status"] == "matched"
    assert by_node[extra[0]]["confidence"] > 0.9
    assert by_node[extra[1]]["status"] == "unmatched_leaf"
    assert [s["title"] for s in data["unmatched_sections"]] == ["附录一"]
    after = client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    assert {c["id"]: (c["version"], c["content_md"]) for c in before} == {
        c["id"]: (c["version"], c["content_md"]) for c in after
    }
    assert client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"] == []


def _item(row, section_index=None, on_conflict="keep"):
    return {
        "outline_node_id": row["outline_node_id"],
        "section_index": row["section_index"] if section_index is None else section_index,
        "expected_version": row["chapter_version"],
        "on_conflict": on_conflict,
    }


def test_apply_conflict_choices_locks_and_stores_pending(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    ch = client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    quality = next(c for c in ch if c["outline_node_id"] == leaf_id)
    client.patch(
        f"{base}/chapters/{quality['id']}",
        headers=headers,
        json={"content_md": "旧内容", "expected_version": quality["version"]},
    )
    data = _preview(client, headers, base)
    rows = {r["outline_node_id"]: r for r in data["leaves"]}

    keep = client.post(
        f"{base}/chapters/import-proposal",
        headers=headers,
        json={"content_md": MD, "items": [_item(rows[leaf_id]), _item(rows[extra[0]])]},
    )
    assert keep.status_code == 200, keep.text
    body = keep.json()["data"]
    assert body["matched"] == 1
    assert body["skipped_conflicts"] == ["第一节 质量"]
    # 被保留的章节与附录都进待处理区
    pending = client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"]
    assert {p["title"] for p in pending} == {"1.1 质量", "附录一"}
    chapters = {
        c["outline_node_id"]: c
        for c in client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    }
    assert chapters[leaf_id]["content_md"] == "旧内容"
    assert chapters[extra[0]]["content_md"] == "进度原文。"
    assert chapters[extra[0]]["locked_from_proposal"] is True
    assert chapters[extra[0]]["status"] == "draft"

    # 再次以 overwrite 导入同一叶子（版本取最新）
    fresh = {r["outline_node_id"]: r for r in _preview(client, headers, base)["leaves"]}
    over = client.post(
        f"{base}/chapters/import-proposal",
        headers=headers,
        json={"content_md": MD, "items": [_item(fresh[leaf_id], on_conflict="overwrite")]},
    )
    assert over.status_code == 200, over.text
    assert over.json()["data"]["skipped_conflicts"] == []
    quality_now = client.get(f"{base}/chapters/{quality['id']}", headers=headers).json()["data"]
    assert quality_now["content_md"] == "质量原文。"
    assert quality_now["locked_from_proposal"] is True
    # 同标题同正文不会在待处理区重复入库
    pending = client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"]
    assert [p["title"] for p in pending].count("附录一") == 1


def test_apply_version_conflict_is_atomic(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    rows = {r["outline_node_id"]: r for r in _preview(client, headers, base)["leaves"]}
    # 另一方先保存了叶子章节，版本前进
    ch = client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    quality = next(c for c in ch if c["outline_node_id"] == leaf_id)
    client.patch(
        f"{base}/chapters/{quality['id']}",
        headers=headers,
        json={"content_md": "他人修改", "expected_version": quality["version"]},
    )
    resp = client.post(
        f"{base}/chapters/import-proposal",
        headers=headers,
        json={"content_md": MD, "items": [_item(rows[extra[0]]), _item(rows[leaf_id], on_conflict="overwrite")]},
    )
    assert resp.status_code == 409
    chapters = {
        c["outline_node_id"]: c
        for c in client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    }
    assert chapters[leaf_id]["content_md"] == "他人修改"
    assert chapters[extra[0]]["content_md"] == ""
    assert client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"] == []


def test_apply_override_section_and_reject_duplicates(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    data = _preview(client, headers, base)
    rows = {r["outline_node_id"]: r for r in data["leaves"]}
    appendix = next(s for s in data["sections"] if s["title"] == "附录一")
    ok = client.post(
        f"{base}/chapters/import-proposal",
        headers=headers,
        json={"content_md": MD, "items": [_item(rows[extra[1]], section_index=appendix["index"])]},
    )
    assert ok.status_code == 200, ok.text
    dup = client.post(
        f"{base}/chapters/import-proposal",
        headers=headers,
        json={
            "content_md": MD,
            "items": [
                _item(rows[extra[0]], section_index=0),
                _item(rows[leaf_id], section_index=0),
            ],
        },
    )
    assert dup.status_code == 400


def test_legacy_auto_apply_without_items(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    resp = client.post(f"{base}/chapters/import-proposal", headers=headers, json={"content_md": MD})
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["matched"] == 2
    assert body["unmatched"] == ["附录一"]


def test_pending_attach_and_discard(client: TestClient) -> None:
    headers, base, _pid, leaf_id, extra = _setup(client)
    client.post(f"{base}/chapters/import-proposal", headers=headers, json={"content_md": MD})
    pending = client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"]
    assert [p["title"] for p in pending] == ["附录一"]
    target = next(
        r for r in _preview(client, headers, base)["leaves"] if r["outline_node_id"] == extra[1]
    )
    # 版本过期 -> 409
    stale = client.post(
        f"{base}/proposal-pending/{pending[0]['id']}/attach",
        headers=headers,
        json={"outline_node_id": extra[1], "expected_version": target["chapter_version"] + 5},
    )
    assert stale.status_code == 409
    attached = client.post(
        f"{base}/proposal-pending/{pending[0]['id']}/attach",
        headers=headers,
        json={"outline_node_id": extra[1], "expected_version": target["chapter_version"]},
    )
    assert attached.status_code == 200, attached.text
    chapters = {
        c["outline_node_id"]: c
        for c in client.get(f"{base}/chapters", headers=headers).json()["data"]["chapters"]
    }
    assert chapters[extra[1]]["content_md"] == "附录内容。"
    assert chapters[extra[1]]["locked_from_proposal"] is True
    assert client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"] == []

    # 追加模式 + 丢弃
    md2 = "# 其他一\n\n甲\n\n# 其他二\n\n乙\n"
    client.post(f"{base}/chapters/import-proposal", headers=headers, json={"content_md": md2})
    items = client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"]
    first = next(i for i in items if i["title"] == "其他一")
    second = next(i for i in items if i["title"] == "其他二")
    ver = chapters[extra[1]]["version"]
    appended = client.post(
        f"{base}/proposal-pending/{first['id']}/attach",
        headers=headers,
        json={"outline_node_id": extra[1], "expected_version": ver, "mode": "append"},
    )
    assert appended.status_code == 200
    ch = client.get(f"{base}/chapters/{chapters[extra[1]]['id']}", headers=headers).json()["data"]
    assert ch["content_md"] == "附录内容。\n\n甲"
    assert client.delete(f"{base}/proposal-pending/{second['id']}", headers=headers).status_code == 200
    assert client.delete(f"{base}/proposal-pending/{second['id']}", headers=headers).status_code == 404
    assert client.get(f"{base}/proposal-pending", headers=headers).json()["data"]["items"] == []


def test_write_job_skips_locked_chapters_unless_forced(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_stream(**kwargs: object) -> LlmResult:
        content = "AI 生成正文。"
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(content)
        return LlmResult(content=content, usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2))

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *a, **k: ResolvedLlm(
            model_ref="prov:m", model_id="deepseek-v4-flash", base_url="https://x", api_key="sk-test", protocol="openai"
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *a, **k: ResolvedLlm(
            model_ref="prov:m", model_id="deepseek-v4-flash", base_url="https://x", api_key="sk-test", protocol="openai"
        ),
    )
    monkeypatch.setattr("app.domains.chapters.handlers.write_chapters.require_publish", lambda *a, **k: None)
    monkeypatch.setattr("app.domains.chapters.handlers.rewrite_chapter.require_publish", lambda *a, **k: None)

    headers, base, project_id, leaf_id, extra = _setup(client)
    client.post(f"{base}/chapters/import-proposal", headers=headers, json={"content_md": MD})

    session: Session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        user = session.query(User).filter(User.username == "worker_chapters").one()
        node_ids = [extra[0], extra[1]]  # 进度(已导入锁定) + 安全(空白)

        def run(force: bool) -> dict:
            import json

            job = Job(
                id=str(uuid4()),
                type=JobType.WRITE_CHAPTERS.value,
                project_id=project_id,
                user_id=user.id,
                payload_json=json.dumps({"node_ids": node_ids, "force": force}),
                status=JobStatus.RUNNING.value,
                attempts=1,
                lease_owner="test-worker",
                claim_generation=1,
            )
            session.add(job)
            session.commit()
            result = handle_write_chapters(session, job, ExecutionClaim.from_job(job))
            session.commit()
            return result

        result = run(False)
        assert result["written"] == 1
        rows = {c.outline_node_id: c for c in session.query(Chapter).filter(Chapter.project_id == project_id)}
        assert rows[extra[0]].content_md == "进度原文。"
        assert rows[extra[1]].content_md == "AI 生成正文。"
    finally:
        session.close()
