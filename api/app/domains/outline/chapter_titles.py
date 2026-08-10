"""解析目录分章标题：优先 Step2 落库的 catalog_chapters，否则评分项/目录依据。"""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import load_catalog_basis
from app.domains.plan.models import WritingPlan

_NON_CHAPTER_SCORE_RE = re.compile(r"价格|报价|商务标|商务")
_QUALIFICATION_SCORE_RE = re.compile(
    r"负责人|技术人员|车辆情况|类似项目|体系认证|业绩|资质|认证|证明|人员证书"
)
# 细则以证明材料为主的资信项：不进技术方案正文「须响应」门禁
_PROOF_MATERIAL_DETAIL_RE = re.compile(
    r"证书复印件|证明材料|加盖公章|虚假投标|中标（成交）通知书"
)


def is_scheme_score_name(name: str) -> bool:
    """技术方案类评分项（可映射进目录）；材料/资信类返回 False。"""
    return _is_chapter_score_name(name)


def score_item_for_tech_body(item: dict) -> bool:
    """是否进入正文「须响应的评分点」。

    目录仍可映射「项目总监能力」等章名；但其细则若以证书/业绩复印件为主，
    不得绑架下属技术方案叶（如合同履行）的正文响应。
    """
    if not isinstance(item, dict):
        return False
    name = str(item.get("name") or "")
    detail = str(item.get("detail") or "")
    if not is_scheme_score_name(name):
        return False
    if _PROOF_MATERIAL_DETAIL_RE.search(detail):
        return False
    return True


def _is_chapter_score_name(name: str) -> bool:
    n = name.strip()
    if not n:
        return False
    if _NON_CHAPTER_SCORE_RE.search(n):
        return False
    if _QUALIFICATION_SCORE_RE.search(n):
        return False
    return True


def resolve_outline_chapter_titles(db: Session, project_id: str) -> list[str]:
    """与前端 resolveCatalogChapters 对齐的章名列表。"""
    plan = db.get(WritingPlan, project_id)
    if plan and plan.meta_json:
        try:
            meta = json.loads(plan.meta_json)
            if isinstance(meta, dict):
                raw = meta.get("catalog_chapters")
                if isinstance(raw, list):
                    titles = [
                        str(x).strip()[:200]
                        for x in raw[:80]
                        if isinstance(x, (str, int, float)) and str(x).strip()
                    ]
                    if titles:
                        return titles
        except json.JSONDecodeError:
            pass

    basis_mode, catalog = load_catalog_basis(db, project_id)
    if basis_mode == "score" or not catalog:
        row = db.get(ParseResult, project_id)
        if row and row.scores_json:
            try:
                scores = normalize_score_items(json.loads(row.scores_json))
            except (json.JSONDecodeError, TypeError):
                scores = []
            names = [
                str(s.get("name") or "").strip()
                for s in scores
                if isinstance(s, dict) and _is_chapter_score_name(str(s.get("name") or ""))
            ]
            names = [n for n in names if n]
            if names:
                return names
    if catalog:
        return [c.strip()[:200] for c in catalog if c and str(c).strip()][:80]
    return []
