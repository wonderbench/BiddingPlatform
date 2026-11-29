"""Q1：已确认事实注入撰写 Prompt；事实改值只标引用旧值的章节；按新事实批量重写。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.handlers import _generate_chapter_content
from app.domains.chapters.models import Chapter
from app.domains.chapters.service import STALE_REWRITE_REQUIREMENT
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode
from app.domains.projects.enums import FactStatus
from app.domains.projects.models import ProjectFact
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
from app.worker import process_one
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401

_RESOLVED = ResolvedLlm(
    model_ref="p:m",
    model_id="deepseek-v4-flash",
    base_url="https://api.deepseek.com",
    api_key="sk-test",
    protocol="openai",
)


@pytest.fixture()
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> list:
    captured: list = []

    def fake_stream(**kwargs: object) -> LlmResult:
        captured.append(kwargs.get("messages"))
        body = "### 工期安排\n\n本项目工期为18个月，" + "按计划组织实施。" * 40
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(body)
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=5, completion_tokens=10, total_tokens=15),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(openai_compat, "chat", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user", lambda *a, **k: _RESOLVED
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user", lambda *a, **k: _RESOLVED
    )
    return captured


def _session(client: TestClient) -> Session:
    return client.sync_session_factory()  # type: ignore[attr-defined]


def _add_fact(client: TestClient, project_id: str, key: str, value: str, status: str) -> str:
    session = _session(client)
    try:
        row = ProjectFact(
            id=str(uuid4()),
            project_id=project_id,
            fact_key=key,
            fact_value=value,
            status=status,
            scope="project",
            revision=1,
        )
        session.add(row)
        session.commit()
        return row.id
    finally:
        session.close()


def _user_prompt(messages: list) -> str:
    return next(m.content for m in messages if m.role == "user")


def test_confirmed_facts_injected_into_chapter_prompt(client: TestClient, fake_llm: list) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent, leaf_id = _seed_outline_leaves(client, headers)
    _add_fact(client, project_id, "duration", "18个月", FactStatus.CONFIRMED.value)
    _add_fact(client, project_id, "budget", "999万元", FactStatus.EXTRACTED.value)

    session = _session(client)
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

    prompt = _user_prompt(fake_llm[0])
    assert "【已确认项目事实】" in prompt
    assert "工期/服务期：18个月" in prompt
    # 未确认的事实不得进入 Prompt
    assert "999万元" not in prompt


def _seed_two_chapters(client: TestClient, project_id: str, leaf_id: str) -> tuple[str, str]:
    session = _session(client)
    try:
        leaf = session.get(OutlineNode, leaf_id)
        assert leaf is not None
        other_node = OutlineNode(
            id=str(uuid4()),
            project_id=project_id,
            parent_id=leaf.parent_id,
            title="第二节 安全",
            level=2,
            target_words=800,
            sort=2,
        )
        session.add(other_node)
        first = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        first.content_md = "本项目工期为12个月，分三阶段实施。"
        first.status = "draft"
        second = Chapter(
            id=str(uuid4()),
            project_id=project_id,
            outline_node_id=other_node.id,
            content_md="安全文明施工措施，不涉及工期。",
            status="draft",
            version=1,
        )
        session.add(second)
        session.commit()
        return first.id, second.id
    finally:
        session.close()


def _stale_map(client: TestClient, headers: dict[str, str], project_id: str) -> dict[str, bool]:
    rows = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers).json()["data"][
        "chapters"
    ]
    return {r["id"]: r["content_stale"] for r in rows}


def test_fact_value_change_marks_only_referencing_chapters(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent, leaf_id = _seed_outline_leaves(client, headers)
    first_id, second_id = _seed_two_chapters(client, project_id, leaf_id)
    fact_id = _add_fact(client, project_id, "duration", "12个月", FactStatus.CONFIRMED.value)

    # 仅改状态不影响正文
    resp = client.patch(
        f"/api/v1/projects/{project_id}/facts/{fact_id}",
        headers=headers,
        json={"status": FactStatus.CONFIRMED.value},
    )
    assert resp.status_code == 200, resp.text
    stale = _stale_map(client, headers, project_id)
    assert stale[first_id] is False and stale[second_id] is False

    resp = client.patch(
        f"/api/v1/projects/{project_id}/facts/{fact_id}",
        headers=headers,
        json={"fact_value": "18个月"},
    )
    assert resp.status_code == 200, resp.text
    stale = _stale_map(client, headers, project_id)
    assert stale[first_id] is True
    assert stale[second_id] is False

    # 人工保存正文即解除 stale
    detail = client.get(f"/api/v1/projects/{project_id}/chapters/{first_id}", headers=headers).json()[
        "data"
    ]
    resp = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{first_id}",
        headers=headers,
        json={"content_md": "本项目工期为18个月。", "expected_version": detail["version"]},
    )
    assert resp.status_code == 200, resp.text
    assert _stale_map(client, headers, project_id)[first_id] is False


def test_rewrite_stale_enqueues_and_clears_after_job(client: TestClient, fake_llm: list) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent, leaf_id = _seed_outline_leaves(client, headers)
    first_id, second_id = _seed_two_chapters(client, project_id, leaf_id)
    fact_id = _add_fact(client, project_id, "duration", "12个月", FactStatus.CONFIRMED.value)
    client.patch(
        f"/api/v1/projects/{project_id}/facts/{fact_id}",
        headers=headers,
        json={"fact_value": "18个月"},
    )

    resp = client.post(f"/api/v1/projects/{project_id}/chapters/rewrite-stale", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["chapter_ids"] == [first_id]
    assert len(body["job_ids"]) == 1

    session = _session(client)
    try:
        job = session.get(Job, body["job_ids"][0])
        assert job is not None
        assert STALE_REWRITE_REQUIREMENT in (job.payload_json or "")
        assert process_one(session, "test-worker") is True
    finally:
        session.close()

    prompt = _user_prompt(fake_llm[-1])
    assert "工期/服务期：18个月" in prompt
    stale = _stale_map(client, headers, project_id)
    assert stale[first_id] is False
    assert stale[second_id] is False
    detail = client.get(f"/api/v1/projects/{project_id}/chapters/{first_id}", headers=headers).json()[
        "data"
    ]
    assert "18个月" in detail["content_md"]
