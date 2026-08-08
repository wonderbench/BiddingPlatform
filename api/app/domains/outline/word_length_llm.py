"""智能篇幅：LLM 批量为叶子选离散档并写 basis。"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.jobs.models import Job
from app.domains.jobs.progress import publish_job_progress
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.word_length import SEGMENT_WORD_GEARS, snap_gear
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_json_array

logger = logging.getLogger(__name__)

_BATCH_SIZE = 10
_GEARS_CSV = ", ".join(str(g) for g in SEGMENT_WORD_GEARS)


def _leaf_path(node: OutlineNode, by_id: dict[str, OutlineNode]) -> str:
    parts: list[str] = []
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parts.append(cur.title)
        cur = by_id.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    parts.reverse()
    return " / ".join(parts)


def _score_catalog(db: Session, project_id: str) -> list[dict[str, Any]]:
    row = db.get(ParseResult, project_id)
    if row is None or not row.scores_json:
        return []
    try:
        raw = json.loads(row.scores_json)
    except json.JSONDecodeError:
        return []
    if not isinstance(raw, list):
        return []
    items = normalize_score_items(raw)
    out: list[dict[str, Any]] = []
    for it in items:
        out.append(
            {
                "id": str(it.get("id") or ""),
                "name": str(it.get("name") or ""),
                "points": it.get("points") or 0,
            }
        )
    return [x for x in out if x["id"]]


def assign_gears_via_llm(
    db: Session,
    job: Job,
    *,
    project_id: str,
    user_id: str,
    leaves: list[OutlineNode],
    score_points: dict[str, float],
    load_refs: Callable[[str | None], list[str] | None],
) -> dict[str, tuple[int, str]]:
    """分批调用 LLM；返回 node_id → (gear, basis)。失败批跳过由调用方降级。"""
    if not leaves:
        return {}

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = None
    if defaults:
        default_ref = defaults.write_model_ref or defaults.plan_model_ref
    resolved = resolve_llm_for_user(db, user_id, model_ref=None, default_ref=default_ref)

    by_id = {n.id: n for n in leaves}
    all_by_id = {n.id: n for n in OutlineRepository(db).list_flat(project_id)}
    scores = _score_catalog(db, project_id)
    score_name = {s["id"]: s["name"] for s in scores}
    actor = db.get(User, user_id)

    assignments: dict[str, tuple[int, str]] = {}
    total_batches = max(1, (len(leaves) + _BATCH_SIZE - 1) // _BATCH_SIZE)

    for bi, start in enumerate(range(0, len(leaves), _BATCH_SIZE)):
        chunk = leaves[start : start + _BATCH_SIZE]
        payload_leaves = []
        for n in chunk:
            refs = load_refs(n.score_refs_json) or []
            ref_desc = [
                {"id": rid, "name": score_name.get(rid, ""), "points": score_points.get(rid, 0)}
                for rid in refs
            ]
            payload_leaves.append(
                {
                    "id": n.id,
                    "path": _leaf_path(n, all_by_id),
                    "title": n.title,
                    "score_refs": ref_desc,
                }
            )

        system = (
            "你是投标技术方案篇幅规划助手。为每个正文叶子选择离散字数档位，并给出简短中文依据。"
            f"可选档位只能是：[{_GEARS_CSV}]。"
            "默认优先 1200–3600；评分红线/结构安全/考核重项可到 4500+；内容单一用 900 或 1200。"
            "只输出 JSON 数组，每项含 id、gear（整数）、basis（≤80字中文）。"
        )
        user = json.dumps(
            {"score_catalog": scores[:40], "leaves": payload_leaves},
            ensure_ascii=False,
        )
        try:
            llm_out = openai_compat.chat(
                messages=[
                    ChatMessage(role="system", content=system),
                    ChatMessage(role="user", content=user),
                ],
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
            )
            raw = llm_out.content or ""
            items = extract_json_array(raw, kind="篇幅档位")
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=project_id,
                job_id=job.id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="alloc_word_length",
                prompt_tokens=llm_out.usage.prompt_tokens,
                completion_tokens=llm_out.usage.completion_tokens,
                total_tokens=llm_out.usage.total_tokens,
                status="succeeded",
            )
        except (LlmError, Exception) as exc:  # noqa: BLE001
            logger.warning(
                "alloc_word_length batch failed project=%s batch=%s: %s",
                project_id,
                bi,
                exc,
            )
            publish_job_progress(
                db,
                job,
                {
                    "stream": "alloc_word_length",
                    "batch": bi + 1,
                    "total_batches": total_batches,
                    "error": str(exc)[:200],
                },
            )
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            nid = str(item.get("id") or "").strip()
            if not nid or nid not in by_id:
                continue
            try:
                gear = snap_gear(int(item.get("gear") or 0))
            except (TypeError, ValueError):
                continue
            basis = str(item.get("basis") or "").strip()
            assignments[nid] = (gear, basis)

        publish_job_progress(
            db,
            job,
            {
                "stream": "alloc_word_length",
                "batch": bi + 1,
                "total_batches": total_batches,
                "assigned": len(assignments),
            },
        )
        db.commit()

    return assignments
