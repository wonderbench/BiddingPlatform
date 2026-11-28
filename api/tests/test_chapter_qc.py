"""章节/全文质检规则与导出门禁（纯确定性，不触达 LLM）。"""
from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.domains.admin.models import ActivityLog
from app.domains.outline.models import OutlineNode
from app.domains.parse.models import ParseResult
from app.domains.projects.models import ProjectFact
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401

PARA_A = "本工程严格执行质量管理体系，对关键工序实行三检制度，并保留全部验收记录以备查验，监理单位可随时调阅原始资料。"
PARA_B = "安全生产责任制逐级落实到班组，每日开展班前教育并对危险作业实行许可审批管理，所有记录均由专职安全员签字留档。"


def _setup(client: TestClient) -> tuple[dict[str, str], str, str, str]:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    return headers, project_id, chapter_id, leaf_id


def _db(client: TestClient):
    return client.sync_session_factory()  # type: ignore[attr-defined]


def _set_text(client: TestClient, headers, pid: str, cid: str, text: str) -> None:
    version = client.get(f"/api/v1/projects/{pid}/chapters/{cid}", headers=headers).json()["data"]["version"]
    resp = client.patch(
        f"/api/v1/projects/{pid}/chapters/{cid}",
        headers=headers,
        json={"content_md": text, "expected_version": version},
    )
    assert resp.status_code == 200, resp.text


def _add_fact(client: TestClient, pid: str, key: str, value: str) -> None:
    db = _db(client)
    try:
        db.add(
            ProjectFact(
                id=str(uuid4()), project_id=pid, fact_key=key, fact_value=value, status="confirmed"
            )
        )
        db.commit()
    finally:
        db.close()


def _qc(client: TestClient, headers, pid: str, cid: str) -> dict[str, dict]:
    resp = client.post(f"/api/v1/projects/{pid}/chapters/{cid}/qc", headers=headers)
    assert resp.status_code == 200, resp.text
    return {f["rule_id"]: f for f in resp.json()["data"]["findings"]}


# 目标字数 800：填充正文使字数偏离规则不干扰其余用例
FILL = "".join(f"第{i}项要点说明内容各不相同。" for i in range(1, 60))


@pytest.mark.parametrize(
    ("fact", "text", "expect"),
    [
        ("18个月", "本项目总工期为24个月。", True),
        ("18个月", "本项目总工期为540日历天。", False),
        ("540日历天", "计划工期 18 个月，满足招标要求。", False),
        ("540日历天", "计划工期 400 日历天。", True),
        ("18个月", "质量保修期24个月，工期18个月。", False),
    ],
)
def test_duration_conflict(client: TestClient, fact: str, text: str, expect: bool) -> None:
    headers, pid, cid, _ = _setup(client)
    _add_fact(client, pid, "duration", fact)
    _set_text(client, headers, pid, cid, text + FILL)
    found = _qc(client, headers, pid, cid)
    assert ("fact_duration_conflict" in found) is expect
    if expect:
        assert found["fact_duration_conflict"]["severity"] == "error"


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        ("致“某某大桥改造工程施工项目”的承诺。", True),
        ("致“某某大桥改建工程施工项目”的承诺。", False),
        ("致“某某大桥改建工程”的承诺。", False),
    ],
)
def test_project_name_variant(client: TestClient, text: str, expect: bool) -> None:
    headers, pid, cid, _ = _setup(client)
    _add_fact(client, pid, "project_name", "某某大桥改建工程施工项目")
    _set_text(client, headers, pid, cid, text + "某某大桥改建工程施工项目。" + FILL)
    assert ("fact_name_variant" in _qc(client, headers, pid, cid)) is expect


def _seed_veto(client: TestClient, pid: str, leaf_id: str, refs: list[str]) -> None:
    db = _db(client)
    try:
        parse = db.get(ParseResult, pid)
        parse.veto_json = json.dumps(
            [{"id": "veto1", "name": "未提供有效营业执照", "detail": "须提供“营业执照”副本"}],
            ensure_ascii=False,
        )
        db.get(OutlineNode, leaf_id).score_refs_json = json.dumps(refs)
        db.commit()
    finally:
        db.close()


@pytest.mark.parametrize(
    ("refs", "text", "expect"),
    [
        (["veto1"], "我司严格按招标文件编制方案。", True),
        (["veto1"], "我司提供有效的营业执照副本。", False),
        (["other"], "我司严格按招标文件编制方案。", False),
        ([], "我司严格按招标文件编制方案。", False),
    ],
)
def test_veto_response_missing(client: TestClient, refs: list[str], text: str, expect: bool) -> None:
    headers, pid, cid, leaf_id = _setup(client)
    _seed_veto(client, pid, leaf_id, refs)
    _set_text(client, headers, pid, cid, text + FILL)
    found = _qc(client, headers, pid, cid)
    assert ("veto_response_missing" in found) is expect
    if expect:
        assert found["veto_response_missing"]["severity"] == "error"


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        ("我司曾因未提供有效营业执照被质疑。", True),
        ("我司承诺不得出现未提供有效营业执照的情形。", False),
        ("我司严格按招标文件编制方案。", False),
    ],
)
def test_veto_mention_kept(client: TestClient, text: str, expect: bool) -> None:
    headers, pid, cid, leaf_id = _setup(client)
    _seed_veto(client, pid, leaf_id, [])
    _set_text(client, headers, pid, cid, text + FILL)
    assert ("veto_mention" in _qc(client, headers, pid, cid)) is expect


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        (f"{PARA_A}\n\n{PARA_B}\n\n{PARA_A}", True),
        (f"{PARA_A}\n\n{PARA_B}", False),
        ("短句重复内容。\n\n短句重复内容。\n\n" + PARA_A, False),
        (f"{PARA_A}\n\n{PARA_A[:-1]}。", True),
    ],
)
def test_duplicate_paragraph(client: TestClient, text: str, expect: bool) -> None:
    headers, pid, cid, _ = _setup(client)
    _set_text(client, headers, pid, cid, text + "\n\n" + FILL)
    assert ("duplicate_paragraph" in _qc(client, headers, pid, cid)) is expect


@pytest.mark.parametrize(
    ("ratio", "rule"),
    [(0.3, "word_count_low"), (2.5, "word_count_high"), (1.0, None)],
)
def test_word_count_deviation(client: TestClient, ratio: float, rule: str | None) -> None:
    headers, pid, cid, leaf_id = _setup(client)
    db = _db(client)
    try:
        target = db.get(OutlineNode, leaf_id).target_words
    finally:
        db.close()
    # 用不重复的编号句填充到目标字数的指定倍数
    body = "".join(f"第{i}条。" for i in range(1, 5000))[: int(target * ratio)]
    _set_text(client, headers, pid, cid, body)
    found = _qc(client, headers, pid, cid)
    for r in ("word_count_low", "word_count_high"):
        assert (r in found) is (r == rule)


def test_project_qc_endpoint_totals(client: TestClient) -> None:
    headers, pid, cid, _ = _setup(client)
    empty = client.post(f"/api/v1/projects/{pid}/chapters/qc", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["data"]["chapter_count"] == 0

    _add_fact(client, pid, "duration", "18个月")
    _set_text(client, headers, pid, cid, "总工期为24个月。" + FILL)
    resp = client.post(f"/api/v1/projects/{pid}/chapters/qc", headers=headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["chapter_count"] == 1
    assert data["error_count"] == 1
    assert data["total_findings"] == data["error_count"] + data["warning_count"] + data["info_count"]
    item = data["chapters"][0]
    assert item["chapter_id"] == cid
    assert item["chapter_title"] == "第一节 质量"
    assert client.post(f"/api/v1/projects/{pid}/chapters/qc").status_code == 401


def test_export_gate_blocks_qc_errors_until_acknowledged(client: TestClient) -> None:
    headers, pid, cid, _ = _setup(client)
    _add_fact(client, pid, "duration", "18个月")
    _set_text(client, headers, pid, cid, "总工期为24个月。" + FILL)

    pre = client.get(f"/api/v1/projects/{pid}/export/preflight", headers=headers).json()["data"]
    assert pre["qc_error_count"] == 1
    assert pre["can_export"] is False
    assert any(c["id"] == "qc" and c["ok"] is False for c in pre["checks"])

    blocked = client.post(f"/api/v1/projects/{pid}/export", headers=headers, json={})
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40074
    assert blocked.json()["data"]["qc_error_count"] == 1

    started = client.post(
        f"/api/v1/projects/{pid}/export", headers=headers, json={"acknowledge_qc_errors": True}
    )
    assert started.status_code == 200
    export_id = started.json()["data"]["export_id"]
    db = _db(client)
    try:
        rows = list(db.scalars(select(ActivityLog).where(ActivityLog.action == "export.qc_override")))
        assert len(rows) == 1
        assert rows[0].resource_id == export_id
        assert rows[0].project_id == pid
        assert json.loads(rows[0].detail_json)["qc_error_count"] == 1
    finally:
        db.close()


def test_export_without_qc_errors_needs_no_ack(client: TestClient) -> None:
    headers, pid, cid, _ = _setup(client)
    _set_text(client, headers, pid, cid, FILL)
    pre = client.get(f"/api/v1/projects/{pid}/export/preflight", headers=headers).json()["data"]
    assert pre["qc_error_count"] == 0
    assert pre["can_export"] is True
    assert client.post(f"/api/v1/projects/{pid}/export", headers=headers, json={}).status_code == 200
    db = _db(client)
    try:
        assert not list(db.scalars(select(ActivityLog).where(ActivityLog.action == "export.qc_override")))
    finally:
        db.close()
