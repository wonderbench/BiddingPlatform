"""评分覆盖率：mapped / total + 未映射 id 列表。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items


@dataclass(frozen=True)
class ScoreCoverage:
    total: int
    mapped: int
    unmapped_ids: list[str]

    @property
    def coverage_ratio(self) -> float:
        if self.total <= 0:
            return 1.0
        return self.mapped / self.total

    def to_dict(self) -> dict:
        return {
            "score_total": self.total,
            "score_mapped": self.mapped,
            "score_coverage": round(self.coverage_ratio, 4),
            "unmapped_score_ids": list(self.unmapped_ids),
        }


def compute_score_coverage(db: Session, project_id: str) -> ScoreCoverage:
    row = db.get(ParseResult, project_id)
    raw: object = []
    if row and row.scores_json:
        try:
            import json

            raw = json.loads(row.scores_json)
        except json.JSONDecodeError:
            raw = []
    scores = normalize_score_items(raw)
    all_ids = [
        str(s.get("id") or "").strip()
        for s in scores
        if isinstance(s, dict) and str(s.get("id") or "").strip()
    ]
    if not all_ids:
        return ScoreCoverage(total=0, mapped=0, unmapped_ids=[])

    mapped: set[str] = set()
    nodes = list(db.scalars(select(OutlineNode).where(OutlineNode.project_id == project_id)))
    for node in nodes:
        refs = OutlineRepository.loads_score_refs(node.score_refs_json) or []
        for rid in refs:
            rid_s = str(rid).strip()
            if rid_s:
                mapped.add(rid_s)

    id_set = set(all_ids)
    mapped &= id_set
    unmapped = sorted(id_set - mapped)
    return ScoreCoverage(total=len(id_set), mapped=len(mapped), unmapped_ids=unmapped)
