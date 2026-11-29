"""解析 Job：LLM 抽取并行度与旁路会话。"""

from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _bind_allows_concurrent_sessions(bind: Any) -> bool:
    """StaticPool 单连接下禁止双写 sidecar，回退串行（与「落库主线程」一致）。"""
    pool = getattr(bind, "pool", None)
    return not isinstance(pool, StaticPool)


def _sidecar_session(bind: Any) -> Session:
    """短会话：引擎须在主线程捕获后传入，勿在池线程触碰主 Session。"""
    return sessionmaker(bind=bind, autoflush=False, autocommit=False)()


def _run_enrich_sidecar(
    bind: Any,
    enrich_fn: Callable[..., dict[str, Any]],
    *,
    structure: dict,
    user_id: str | None,
    markdown_text: str,
    job_id: str | None,
    project_id: str | None,
    quality_tier: str,
    model_ref: str | None,
    score_chunk_parallelism: int | None = None,
) -> dict[str, Any]:
    """独立短会话跑单路 enrich（可写 Usage）；提交后关闭。"""
    side = _sidecar_session(bind)
    try:
        kwargs: dict[str, Any] = dict(
            user_id=user_id,
            markdown_text=markdown_text,
            structure=dict(structure),
            job_id=job_id,
            project_id=project_id,
            quality_tier=quality_tier,
            model_ref=model_ref,
        )
        # 嵌套在 overview||scores 时关闭分窗并行，避免突破 Job 内并发上限
        if score_chunk_parallelism is not None:
            kwargs["chunk_parallelism"] = score_chunk_parallelism
        result = enrich_fn(side, **kwargs)
        side.commit()
        return result
    except Exception:
        side.rollback()
        raise
    finally:
        side.close()


def _merge_overview_scores_structures(
    ov_struct: dict[str, Any], sc_struct: dict[str, Any]
) -> dict[str, Any]:
    """概况结果为底，叠加评分/否决及其 quality 字段。"""
    out = dict(ov_struct)
    out["scores"] = sc_struct.get("scores", out.get("scores"))
    out["veto"] = sc_struct.get("veto", out.get("veto"))
    q = dict(out.get("quality") or {})
    for key, value in (sc_struct.get("quality") or {}).items():
        if key.startswith("score_") or key.startswith("veto_"):
            q[key] = value
    out["quality"] = q
    return out
