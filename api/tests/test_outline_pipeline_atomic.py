"""Outline pipeline：失败不擦正式方向；取消→cancelled；成功原子发布。"""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.outline import handlers as outline_handlers
from app.domains.outline.handlers import OutlineJobError, handle_gen_outline_pipeline
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.plan.models import WritingPlan
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
from app.main import app
from app.models import Base
from app.worker import process_one
from tests.auth_helpers import create_user


STRUCTURED_DIR = (
    "1. 质量体系\n"
    "(1) 组织架构\n"
    "(2) 制度流程\n"
    "2. 验收闭环\n"
    "(1) 过程检查\n"
    "(2) 资料归档\n"
)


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


def _seed_project(session: Session) -> tuple[str, str]:
    user = create_user(session, "pipe_worker", UserRole.WORKER.value, password="Passw0rd1")
    pid = str(uuid4())
    session.add(
        Project(
            id=pid,
            user_id=user.id,
            title="流水线原子性",
            biz_type="道路工程",
            current_step=ProjectStep.OUTLINE.value,
        )
    )
    session.add(
        WritingPlan(
            project_id=pid,
            content_md="规划正文",
            meta_json=json.dumps({"catalog_chapters": ["章A", "章B"]}),
            confirmed=True,
            revision=1,
        )
    )
    session.add(
        OutlineDirection(
            id="prior-dir-0",
            project_id=pid,
            sort=0,
            title="章A",
            content_md="既有正式方向A",
        )
    )
    session.add(
        OutlineDirection(
            id="prior-dir-1",
            project_id=pid,
            sort=1,
            title="章B",
            content_md="既有正式方向B",
        )
    )
    session.commit()
    return pid, user.id


def _dir_items_for_keys(pairs: list[tuple[str, str]]) -> str:
    return json.dumps(
        {
            "items": [
                {"chapter_key": ck, "title": title, "content": STRUCTURED_DIR}
                for ck, title in pairs
            ]
        },
        ensure_ascii=False,
    )


def _tree_payload_for_keys(pairs: list[tuple[str, str]]) -> str:
    """L1 标题/key 与方向一致，满足有序映射与节点预算。"""
    nodes: list[dict] = []
    for idx, (ck, title) in enumerate(pairs):
        nodes.append(
            {
                "node_key": f"l1-{idx}",
                "parent_key": None,
                "title": title,
                "level": 1,
                "score_refs": [],
                "chapter_key": ck,
            }
        )
    for i in range(3, 14):
        parent = f"l1-{0 if i % 2 else 1}"
        nodes.append(
            {
                "node_key": f"n{i}",
                "parent_key": parent,
                "title": f"子节{i}",
                "level": 2,
                "score_refs": [],
            }
        )
    return json.dumps({"nodes": nodes}, ensure_ascii=False)


def _tree_payload(*, titles: tuple[str, str] = ("章A", "章B")) -> str:
    return _tree_payload_for_keys([(str(uuid4()), titles[0]), (str(uuid4()), titles[1])])


def _dir_items_body() -> str:
    return _dir_items_for_keys([(str(uuid4()), "章A"), (str(uuid4()), "章B")])


def _adaptive_fake(session: Session, job_id: str):
    """按 Job 草稿 chapter_key 生成方向/目录假响应（遵守 key 协议）。"""

    def fake(**kwargs: object) -> LlmResult:
        import re

        drafts: list[tuple[str, str]] = []
        job = session.get(Job, job_id)
        if job and job.result_json:
            try:
                data = json.loads(job.result_json)
                raw = data.get("draft_directions") or []
                if isinstance(raw, list):
                    for d in raw:
                        if not isinstance(d, dict):
                            continue
                        ck = str(d.get("chapter_key") or "").strip()
                        title = str(d.get("title") or "").strip()
                        if ck and title:
                            drafts.append((ck, title))
            except json.JSONDecodeError:
                drafts = []
        msgs = kwargs.get("messages") or []
        parts: list[str] = []
        for m in msgs:
            if hasattr(m, "content"):
                parts.append(str(getattr(m, "content", "") or ""))
            elif isinstance(m, dict):
                parts.append(str(m.get("content") or ""))
            else:
                parts.append(str(m))
        blob = "\n".join(parts)
        if not drafts:
            keys = re.findall(r"chapter_key=([0-9a-fA-F-]{36})", blob)
            if len(keys) >= 2:
                drafts = [(keys[0], "章A"), (keys[1], "章B")]
            elif len(keys) == 1:
                # 单章串行兜底：标题从「章X」或 payload 难取，用章A
                drafts = [(keys[0], "章A")]
            else:
                drafts = [(str(uuid4()), "章A"), (str(uuid4()), "章B")]

        on_delta = kwargs.get("on_delta")
        is_dir = (
            "请为以下章节生成编写方向" in blob
            or "不是最终正文，也不是目录树" in blob
        )
        if is_dir:
            # 按 prompt 中出现顺序的 key 对齐标题
            keys_in_prompt = re.findall(r"chapter_key=([0-9a-fA-F-]{36})", blob)
            if keys_in_prompt:
                by_key = {ck: title for ck, title in drafts}
                ordered = [
                    (k, by_key.get(k) or next((t for ck, t in drafts if ck == k), "章"))
                    for k in keys_in_prompt
                ]
                # 去重保序
                seen: set[str] = set()
                pairs: list[tuple[str, str]] = []
                for k, t in ordered:
                    if k in seen:
                        continue
                    seen.add(k)
                    pairs.append((k, t if t != "章" else (by_key.get(k) or "章A")))
                drafts = pairs or drafts
            body = _dir_items_for_keys(drafts[:3])
        else:
            body = _tree_payload_for_keys(drafts if len(drafts) >= 2 else drafts + drafts)
        if callable(on_delta):
            on_delta(body)
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=1, completion_tokens=2, total_tokens=3),
        )

    return fake


def _patch_llm(monkeypatch: pytest.MonkeyPatch, fake_stream) -> None:
    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    for target in ("common", "tree"):
        monkeypatch.setattr(
            f"app.domains.outline.handlers.{target}.resolve_llm_for_user",
            lambda *a, **k: ResolvedLlm(
                model_ref="p:m",
                model_id="deepseek-v4-flash",
                base_url="https://x",
                api_key="sk",
                protocol="openai",
            ),
        )
    for target in ("directions", "pipeline", "tree_support"):
        monkeypatch.setattr(
            f"app.domains.outline.handlers.{target}.require_publish",
            lambda *a, **k: None,
        )
    monkeypatch.setattr(
        "app.domains.jobs.fencing.cas_claim_for_publish",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "app.domains.outline.handlers.tree.load_catalog_basis",
        lambda *a, **k: ("score", []),
    )
    monkeypatch.setattr(
        "app.domains.outline.handlers.directions.build_parse_context",
        lambda *a, **k: "",
    )


def test_pipeline_fail_after_directions_keeps_formal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps(
                {"chapter_titles": ["章A", "章B"], "include_alloc": False},
                ensure_ascii=False,
            ),
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="t",
            claim_generation=1,
        )
        session.add(job)
        session.commit()
        call_n = {"n": 0}
        base = _adaptive_fake(session, job.id)

        def fake_stream(**kwargs: object) -> LlmResult:
            call_n["n"] += 1
            if call_n["n"] == 1:
                return base(**kwargs)
            raise LlmError("模拟目录树阶段失败")

        _patch_llm(monkeypatch, fake_stream)
        original_payload = job.payload_json

        with pytest.raises(OutlineJobError, match="目录树"):
            handle_gen_outline_pipeline(session, job, ExecutionClaim.from_job(job))

        session.refresh(job)
        assert job.payload_json == original_payload

        dirs = OutlineRepository(session).list_directions(pid)
        assert len(dirs) == 2
        assert {d.content_md for d in dirs} == {"既有正式方向A", "既有正式方向B"}
        assert session.scalar(select(OutlineNode).where(OutlineNode.project_id == pid)) is None
    finally:
        session.close()


def test_pipeline_cancel_marks_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)

        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps(
                {"chapter_titles": ["章A", "章B"], "include_alloc": False},
                ensure_ascii=False,
            ),
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="worker-1",
            claim_generation=1,
            cancel_requested=False,
        )
        session.add(job)
        session.commit()
        _patch_llm(monkeypatch, _adaptive_fake(session, job.id))

        # 第一次（批内）放行；第二次（方向结束后）置取消
        calls = {"n": 0}
        orig = outline_handlers.common._raise_if_cancelled

        def _raise_spy(db: Session, j: Job) -> None:
            calls["n"] += 1
            if calls["n"] >= 2:
                j.cancel_requested = True
                db.commit()
            orig(db, j)

        for _mod in (
            outline_handlers.directions,
            outline_handlers.pipeline,
            outline_handlers.tree,
            outline_handlers.tree_support,
        ):
            monkeypatch.setattr(_mod, "_raise_if_cancelled", _raise_spy)

        with pytest.raises(OutlineJobError, match="用户取消"):
            handle_gen_outline_pipeline(session, job, ExecutionClaim.from_job(job))

        JobRepository(session).mark_failed_or_retry(job, "用户取消", max_attempts=5)
        session.refresh(job)
        assert job.status == JobStatus.CANCELLED.value

        dirs = OutlineRepository(session).list_directions(pid)
        assert {d.content_md for d in dirs} == {"既有正式方向A", "既有正式方向B"}
    finally:
        session.close()


def test_pipeline_success_publishes_directions_and_nodes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps(
                {"chapter_titles": ["章A", "章B"], "include_alloc": False},
                ensure_ascii=False,
            ),
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="t",
            claim_generation=1,
        )
        session.add(job)
        session.commit()
        original_payload = job.payload_json
        _patch_llm(monkeypatch, _adaptive_fake(session, job.id))

        result = handle_gen_outline_pipeline(session, job, ExecutionClaim.from_job(job))
        assert result.get("pipeline") is True
        assert result.get("node_count", 0) >= 12
        assert job.payload_json == original_payload

        dirs = OutlineRepository(session).list_directions(pid)
        assert len(dirs) == 2
        assert all("质量体系" in (d.content_md or "") for d in dirs)
        assert "既有正式方向A" not in {d.content_md for d in dirs}

        nodes = OutlineRepository(session).list_flat(pid)
        assert len(nodes) >= 12
        titles = {n.title for n in nodes}
        assert "章A" in titles and "章B" in titles
        l1 = sorted([n for n in nodes if n.level == 1], key=lambda n: n.sort)
        assert len(l1) == 2
        assert {d.chapter_key for d in dirs} == {n.chapter_key for n in l1}
    finally:
        session.close()


def test_worker_cancel_retryable_false_still_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Worker：retryable=False + 用户取消 → mark_cancelled（非 failed）。"""
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps({"chapter_titles": ["章A", "章B"]}, ensure_ascii=False),
            status=JobStatus.PENDING.value,
            attempts=0,
            cancel_requested=True,
        )
        session.add(job)
        session.flush()
        from app.domains.outline.write_lock import acquire_outline_write_lock

        acquire_outline_write_lock(session, pid, job.id)
        session.commit()

        def boom(_db: Session, _j: Job, _claim: ExecutionClaim) -> dict:
            raise OutlineJobError("用户取消", retryable=False)

        monkeypatch.setattr(
            "app.worker.HANDLERS",
            {JobType.GEN_OUTLINE_PIPELINE.value: boom},
        )
        ok = process_one(session, "w-cancel")
        assert ok is True
        session.refresh(job)
        assert job.status == JobStatus.CANCELLED.value
        assert "用户取消" in (job.error or "")
    finally:
        session.close()


def test_pipeline_replace_all_fail_keeps_formal_directions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """replace_directions flush 后 replace_all 抛错 → 正式方向保持先验种子。"""
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps(
                {"chapter_titles": ["章A", "章B"], "include_alloc": False},
                ensure_ascii=False,
            ),
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="t",
            claim_generation=1,
        )
        session.add(job)
        session.commit()
        _patch_llm(monkeypatch, _adaptive_fake(session, job.id))

        def boom_replace_all(self: OutlineRepository, project_id: str, nodes: list) -> None:
            raise RuntimeError("模拟 replace_all 失败")

        monkeypatch.setattr(OutlineRepository, "replace_all", boom_replace_all)

        with pytest.raises(RuntimeError, match="replace_all"):
            handle_gen_outline_pipeline(session, job, ExecutionClaim.from_job(job))

        dirs = OutlineRepository(session).list_directions(pid)
        assert len(dirs) == 2
        assert {d.content_md for d in dirs} == {"既有正式方向A", "既有正式方向B"}
        assert session.scalar(select(OutlineNode).where(OutlineNode.project_id == pid)) is None
    finally:
        session.close()


def test_mark_succeeded_cas_skips_when_cancel_requested(
    client: TestClient,
) -> None:
    """cancel_requested 时 mark_succeeded CAS 不生效，避免成功终态与取消竞态。"""
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="w1",
            claim_generation=2,
            cancel_requested=True,
        )
        session.add(job)
        session.commit()

        JobRepository(session).mark_succeeded(
            job,
            json.dumps({"outcome": "succeeded"}, ensure_ascii=False),
            claim_generation=2,
        )
        session.refresh(job)
        assert job.status == JobStatus.RUNNING.value
        assert job.lease_owner == "w1"

        dirs = OutlineRepository(session).list_directions(pid)
        assert {d.content_md for d in dirs} == {"既有正式方向A", "既有正式方向B"}
    finally:
        session.close()


def test_worker_cancel_before_success_mark_is_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Handler 成功返回后、mark_succeeded 前若已 cancel → cancelled，不 succeeded。"""
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        pid, uid = _seed_project(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=pid,
            user_id=uid,
            payload_json=json.dumps({"chapter_titles": ["章A", "章B"]}, ensure_ascii=False),
            status=JobStatus.PENDING.value,
            attempts=0,
            cancel_requested=False,
        )
        session.add(job)
        session.flush()
        from app.domains.outline.write_lock import acquire_outline_write_lock

        acquire_outline_write_lock(session, pid, job.id)
        session.commit()

        def ok_then_flag_cancel(db: Session, j: Job, _claim: ExecutionClaim) -> dict:
            j.cancel_requested = True
            db.commit()
            return {"pipeline": True, "node_count": 0}

        monkeypatch.setattr(
            "app.worker.HANDLERS",
            {JobType.GEN_OUTLINE_PIPELINE.value: ok_then_flag_cancel},
        )
        ok = process_one(session, "w-cancel-race")
        assert ok is True
        session.refresh(job)
        assert job.status == JobStatus.CANCELLED.value
        dirs = OutlineRepository(session).list_directions(pid)
        assert {d.content_md for d in dirs} == {"既有正式方向A", "既有正式方向B"}
    finally:
        session.close()
