"""概况 || 评分 enrich 并行（短会话，零实调）。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.parse.handlers import enrich as enrich_mod, postprocess as postprocess_mod
from app.domains.projects.models import Project
from app.models import Base
from tests.auth_helpers import create_user


@pytest.fixture()
def db_session(tmp_path: Path):
    # 文件库 + 默认连接池，才能真正跑 overview||scores 双写 sidecar（StaticPool 会被生产路径禁用）
    db_path = tmp_path / "enrich_parallel.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_enrich_overview_scores_run_in_parallel(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    user = create_user(db_session, "enrich_par", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="并行 enrich",
        biz_type="道路工程",
        current_step="parse",
    )
    db_session.add(project)
    job = Job(
        id=str(uuid4()),
        type=JobType.EXTRACT_STRUCTURE.value,
        project_id=project.id,
        user_id=user.id,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="test-worker",
    )
    db_session.add(job)
    db_session.commit()

    monkeypatch.setattr(enrich_mod, "_checkpoint", lambda *_a, **_k: None)
    monkeypatch.setattr(enrich_mod, "publish_parse_preview", lambda *_a, **_k: None)
    monkeypatch.setattr(postprocess_mod, "publish_parse_preview", lambda *_a, **_k: None)
    monkeypatch.setattr(
        enrich_mod, "_preserve_user_overview_fields", lambda structure, _ex: structure
    )
    monkeypatch.setattr(enrich_mod, "_annotate_absent_modules", lambda structure: structure)
    monkeypatch.setattr(postprocess_mod, "_annotate_absent_modules", lambda structure: structure)

    lock = threading.Lock()
    active = 0
    peak = 0
    seen: list[str] = []

    def fake_overview(db, **kwargs):  # noqa: ARG001
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            seen.append("overview")
        time.sleep(0.2)
        with lock:
            active -= 1
        structure = dict(kwargs["structure"])
        overview = dict(structure.get("overview") or {})
        overview["summary"] = "概况并行摘要" + ("字" * 40)
        overview["summary_source"] = "llm"
        quality = dict(structure.get("quality") or {})
        quality["overview_extract"] = "llm"
        structure["overview"] = overview
        structure["quality"] = quality
        return structure

    def fake_scores(db, **kwargs):  # noqa: ARG001
        nonlocal active, peak
        # 嵌套路径须关掉分窗并行，避免突破 Job 内并发上限
        assert kwargs.get("chunk_parallelism") == 1
        with lock:
            active += 1
            peak = max(peak, active)
            seen.append("scores")
        time.sleep(0.2)
        with lock:
            active -= 1
        structure = dict(kwargs["structure"])
        structure["scores"] = [{"id": "s1", "name": "了解", "points": 6, "detail": "d"}]
        structure["veto"] = []
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "llm"
        quality["score_count"] = 1
        quality["veto_count"] = 0
        structure["quality"] = quality
        return structure

    # sidecar 直接调 enrich_fn；patch 模块级引用
    monkeypatch.setattr(enrich_mod, "enrich_structure_with_llm_overview", fake_overview)
    monkeypatch.setattr(enrich_mod, "enrich_structure_with_llm_scores", fake_scores)

    out = enrich_mod._enrich_after_heuristic(
        db_session,
        job=job,
        claim=ExecutionClaim.from_job(job),
        text="# 招文\n正文",
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
        model_ref=None,
        preserve_scores=False,
        refresh_scores=False,
    )

    assert set(seen) == {"overview", "scores"}
    assert peak >= 2
    # 并发由 peak>=2 证明；不再断言墙钟耗时（CI/本机负载下阈值会偶发失败）
    assert out["overview"]["summary_source"] == "llm"
    assert out["quality"]["overview_extract"] == "llm"
    assert out["quality"]["score_extract"] == "llm"
    assert out["scores"][0]["name"] == "了解"
    get_settings.cache_clear()


def test_enrich_refresh_scores_stays_serial(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    user = create_user(db_session, "enrich_ser", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="串行 refresh",
        biz_type="道路工程",
        current_step="parse",
    )
    db_session.add(project)
    from app.domains.parse.models import ParseResult
    import json

    db_session.add(
        ParseResult(
            project_id=project.id,
            overview_json=json.dumps(
                {"summary": "旧概况" + ("字" * 40), "summary_source": "llm"},
                ensure_ascii=False,
            ),
            scores_json="[]",
            veto_json="[]",
        )
    )
    job = Job(
        id=str(uuid4()),
        type=JobType.EXTRACT_STRUCTURE.value,
        project_id=project.id,
        user_id=user.id,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="test-worker",
    )
    db_session.add(job)
    db_session.commit()

    monkeypatch.setattr(enrich_mod, "_checkpoint", lambda *_a, **_k: None)
    monkeypatch.setattr(enrich_mod, "publish_parse_preview", lambda *_a, **_k: None)
    monkeypatch.setattr(postprocess_mod, "publish_parse_preview", lambda *_a, **_k: None)
    monkeypatch.setattr(
        enrich_mod, "_preserve_user_overview_fields", lambda structure, _ex: structure
    )
    monkeypatch.setattr(enrich_mod, "_annotate_absent_modules", lambda structure: structure)
    monkeypatch.setattr(postprocess_mod, "_annotate_absent_modules", lambda structure: structure)

    order: list[str] = []

    def fake_overview(**_k):
        order.append("overview")
        raise AssertionError("refresh_scores 不应跑概况 LLM")

    def fake_scores(db, **kwargs):  # noqa: ARG001
        order.append("scores")
        structure = dict(kwargs["structure"])
        structure["scores"] = [{"id": "s1", "name": "新", "points": 1, "detail": "d"}]
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "llm"
        structure["quality"] = quality
        return structure

    monkeypatch.setattr(enrich_mod, "enrich_structure_with_llm_overview", fake_overview)
    monkeypatch.setattr(enrich_mod, "enrich_structure_with_llm_scores", fake_scores)

    out = enrich_mod._enrich_after_heuristic(
        db_session,
        job=job,
        claim=ExecutionClaim.from_job(job),
        text="# 招文",
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
        model_ref=None,
        preserve_scores=False,
        refresh_scores=True,
    )
    assert order == ["scores"]
    assert out["quality"].get("overview_extract") == "preserved_on_score_refresh"
    get_settings.cache_clear()
