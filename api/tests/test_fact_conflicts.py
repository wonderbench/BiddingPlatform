"""Q3：补遗作为一等来源；事实冲突保留候选、人工裁决。"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.admin.models import ActivityLog
from app.domains.chapters.models import Chapter
from app.domains.chapters.service import STALE_REWRITE_REQUIREMENT  # noqa: F401
from app.domains.projects.facts_service import format_confirmed_facts_block
from app.domains.projects.enums import FactStatus
from app.domains.projects.models import ProjectFact, ProjectFactCandidate
from app.domains.auth.models import UserRole
from tests.auth_helpers import create_user, login_token
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401
from tests.test_facts_prompt import _add_fact, _seed_two_chapters, _stale_map


def _session(client: TestClient) -> Session:
    return client.sync_session_factory()  # type: ignore[attr-defined]


def _upload_addendum(client: TestClient, headers: dict, pid: str, text: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "addendum"},
        files={"file": ("补遗1.md", text.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text


def _facts(client: TestClient, headers: dict, pid: str) -> dict[str, dict]:
    resp = client.get(f"/api/v1/projects/{pid}/facts", headers=headers)
    assert resp.status_code == 200, resp.text
    return {f["fact_key"]: f for f in resp.json()["data"]["items"]}


def _conflict_setup(client: TestClient) -> tuple[dict, str, str, str, str, str]:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    pid, _parent, leaf_id = _seed_outline_leaves(client, headers)
    first_id, second_id = _seed_two_chapters(client, pid, leaf_id)
    fact_id = _add_fact(client, pid, "duration", "12个月", FactStatus.CONFIRMED.value)
    _upload_addendum(client, headers, pid, "# 补遗\n\n工期：18个月\n")
    return headers, pid, fact_id, first_id, second_id, leaf_id


def test_addendum_conflict_keeps_confirmed_value_and_candidate(client: TestClient) -> None:
    headers, pid, fact_id, first_id, _second, _leaf = _conflict_setup(client)
    fact = _facts(client, headers, pid)["duration"]
    assert fact["status"] == FactStatus.CONFLICT.value
    assert fact["fact_value"] == "12个月"
    assert fact["revision"] == 1
    assert len(fact["candidates"]) == 1
    cand = fact["candidates"][0]
    assert cand["candidate_value"] == "18个月"
    assert cand["source_kind"] == "addendum"
    assert cand["source_label"] == "补遗"
    assert cand["source_file_name"] == "补遗1.md"
    # 未裁决：章节不被标 stale，已确认旧值仍注入 Prompt
    assert _stale_map(client, headers, pid)[first_id] is False
    session = _session(client)
    try:
        block = format_confirmed_facts_block(session, pid)
    finally:
        session.close()
    assert "工期/服务期：12个月" in block and "18个月" not in block


def test_addendum_same_value_no_conflict(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    pid, _p, _leaf = _seed_outline_leaves(client, headers)
    _add_fact(client, pid, "duration", "18个月", FactStatus.CONFIRMED.value)
    _upload_addendum(client, headers, pid, "工期：18个月\n")
    fact = _facts(client, headers, pid)["duration"]
    assert fact["status"] == FactStatus.CONFIRMED.value
    assert fact["candidates"] == []


def test_addendum_docx_creates_candidate(client: TestClient) -> None:
    import io

    from docx import Document

    headers = {"Authorization": f"Bearer {_token(client)}"}
    pid, _p, _leaf = _seed_outline_leaves(client, headers)
    _add_fact(client, pid, "duration", "12个月", FactStatus.CONFIRMED.value)
    doc = Document()
    doc.add_paragraph("补遗通知")
    doc.add_paragraph("工期：18个月")
    buf = io.BytesIO()
    doc.save(buf)
    resp = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "addendum"},
        files={"file": ("补遗2.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp.status_code == 200, resp.text
    fact = _facts(client, headers, pid)["duration"]
    assert fact["status"] == FactStatus.CONFLICT.value
    assert fact["fact_value"] == "12个月"
    assert [c["candidate_value"] for c in fact["candidates"]] == ["18个月"]
    assert fact["candidates"][0]["source_file_name"] == "补遗2.docx"


def test_addendum_pdf_upload_ok_without_facts(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    pid, _p, _leaf = _seed_outline_leaves(client, headers)
    _add_fact(client, pid, "duration", "12个月", FactStatus.CONFIRMED.value)
    resp = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "addendum"},
        files={"file": ("补遗3.pdf", "%PDF-1.4 工期：18个月".encode("utf-8"), "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    assert _facts(client, headers, pid)["duration"]["candidates"] == []


def test_resolve_with_candidate(client: TestClient) -> None:
    headers, pid, fact_id, first_id, second_id, _leaf = _conflict_setup(client)
    cand_id = _facts(client, headers, pid)["duration"]["candidates"][0]["id"]
    resp = client.post(
        f"/api/v1/projects/{pid}/facts/{fact_id}/resolve",
        headers=headers,
        json={"candidate_id": cand_id},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["fact_value"] == "18个月"
    assert data["status"] == FactStatus.CONFIRMED.value
    assert data["revision"] == 2
    assert data["candidates"] == []
    assert data["source_file_id"] is not None
    stale = _stale_map(client, headers, pid)
    assert stale[first_id] is True and stale[second_id] is False
    session = _session(client)
    try:
        assert session.query(ProjectFactCandidate).count() == 0
        log = session.query(ActivityLog).filter(ActivityLog.action == "project.fact.resolve").one()
        assert log.project_id == pid and "candidate:addendum" in (log.detail_json or "")
    finally:
        session.close()


def test_resolve_keep_current_and_custom(client: TestClient) -> None:
    headers, pid, fact_id, first_id, _second, _leaf = _conflict_setup(client)
    resp = client.post(
        f"/api/v1/projects/{pid}/facts/{fact_id}/resolve",
        headers=headers,
        json={"keep_current": True},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["fact_value"] == "12个月" and data["status"] == FactStatus.CONFIRMED.value
    assert data["revision"] == 2 and data["candidates"] == []
    assert _stale_map(client, headers, pid)[first_id] is False

    # 再造一次冲突，自定义值
    _upload_addendum(client, headers, pid, "工期：24个月\n")
    resp = client.post(
        f"/api/v1/projects/{pid}/facts/{fact_id}/resolve",
        headers=headers,
        json={"custom_value": " 20个月 "},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["fact_value"] == "20个月" and data["source_anchor"] == "manual"
    assert _stale_map(client, headers, pid)[first_id] is True


def test_resolve_validation_and_access(client: TestClient) -> None:
    headers, pid, fact_id, _f, _s, _leaf = _conflict_setup(client)
    url = f"/api/v1/projects/{pid}/facts/{fact_id}/resolve"
    assert client.post(url, headers=headers, json={}).status_code == 422
    assert (
        client.post(url, headers=headers, json={"keep_current": True, "custom_value": "x"}).status_code
        == 422
    )
    assert client.post(url, headers=headers, json={"candidate_id": str(uuid4())}).status_code == 404

    session = _session(client)
    try:
        create_user(session, "outsider_q3", UserRole.WORKER.value, password="Passw0rd1")
    finally:
        session.close()
    other = {"Authorization": f"Bearer {login_token(client, 'outsider_q3', 'Passw0rd1')}"}
    denied = client.post(url, headers=other, json={"keep_current": True})
    assert denied.status_code in (403, 404)
    # 越权失败不改变事实
    assert _facts(client, headers, pid)["duration"]["status"] == FactStatus.CONFLICT.value
