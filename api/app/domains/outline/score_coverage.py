"""评分覆盖率：目录映射 / 叶节点继承有效覆盖；正文响应由调用方另计。"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.outline.chapter_titles import is_scheme_score_name
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items


@dataclass(frozen=True)
class ScoreCoverage:
    total: int
    mapped: int
    unmapped_ids: list[str]
    scheme_total: int = 0
    scheme_mapped: int = 0
    material_unmapped: list[dict[str, str]] = field(default_factory=list)
    # 叶节点自身引用覆盖（不含祖先）
    leaf_direct_mapped: int = 0
    # 叶节点继承祖先后的有效覆盖
    leaf_inherited_mapped: int = 0
    leaf_unmapped_ids: list[str] = field(default_factory=list)

    @property
    def coverage_ratio(self) -> float:
        if self.total <= 0:
            return 1.0
        return self.mapped / self.total

    @property
    def scheme_coverage_ratio(self) -> float:
        if self.scheme_total <= 0:
            return 1.0
        return self.scheme_mapped / self.scheme_total

    @property
    def leaf_inherited_ratio(self) -> float:
        if self.total <= 0:
            return 1.0
        return self.leaf_inherited_mapped / self.total

    def to_dict(self) -> dict:
        return {
            "score_total": self.total,
            "score_mapped": self.mapped,
            "score_coverage": round(self.coverage_ratio, 4),
            "unmapped_score_ids": list(self.unmapped_ids),
            "scheme_total": self.scheme_total,
            "scheme_mapped": self.scheme_mapped,
            "scheme_coverage": round(self.scheme_coverage_ratio, 4),
            "material_unmapped": list(self.material_unmapped),
            "leaf_direct_mapped": self.leaf_direct_mapped,
            "leaf_inherited_mapped": self.leaf_inherited_mapped,
            "leaf_inherited_coverage": round(self.leaf_inherited_ratio, 4),
            "leaf_unmapped_ids": list(self.leaf_unmapped_ids),
        }


def _node_refs(node: OutlineNode) -> list[str]:
    refs = OutlineRepository.loads_score_refs(node.score_refs_json) or []
    out: list[str] = []
    for rid in refs:
        s = str(rid).strip()
        if s and s not in out:
            out.append(s)
    return out


def _effective_leaf_refs(
    leaf: OutlineNode, nodes_map: dict[str, OutlineNode]
) -> tuple[set[str], set[str]]:
    """返回 (叶自身 refs, 继承后有效 refs)。"""
    own = set(_node_refs(leaf))
    effective = set(own)
    cur = leaf
    guard = 0
    while cur.parent_id and guard < 16:
        parent = nodes_map.get(cur.parent_id)
        if parent is None:
            break
        effective.update(_node_refs(parent))
        cur = parent
        guard += 1
    return own, effective


def _mapped_score_ids(nodes: list[OutlineNode]) -> set[str]:
    mapped: set[str] = set()
    for node in nodes:
        mapped.update(_node_refs(node))
    return mapped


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

    id_set = set(all_ids)
    nodes = list(db.scalars(select(OutlineNode).where(OutlineNode.project_id == project_id)))
    nodes_map = {n.id: n for n in nodes}
    children: set[str] = set()
    for n in nodes:
        if n.parent_id:
            children.add(n.parent_id)
    leaves = [n for n in nodes if n.id not in children]

    mapped = _mapped_score_ids(nodes) & id_set
    unmapped = sorted(id_set - mapped)

    leaf_direct: set[str] = set()
    leaf_effective: set[str] = set()
    for leaf in leaves:
        own, effective = _effective_leaf_refs(leaf, nodes_map)
        leaf_direct |= own
        leaf_effective |= effective
    leaf_direct &= id_set
    leaf_effective &= id_set
    leaf_unmapped = sorted(id_set - leaf_effective)

    scheme_ids: set[str] = set()
    material_unmapped: list[dict[str, str]] = []
    for s in scores:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "").strip()
        name = str(s.get("name") or "").strip()
        if not sid:
            continue
        if is_scheme_score_name(name):
            scheme_ids.add(sid)
        elif sid not in mapped:
            material_unmapped.append({"id": sid, "name": name or sid})

    scheme_mapped = len(scheme_ids & mapped)
    return ScoreCoverage(
        total=len(id_set),
        mapped=len(mapped),
        unmapped_ids=unmapped,
        scheme_total=len(scheme_ids),
        scheme_mapped=scheme_mapped,
        material_unmapped=material_unmapped,
        leaf_direct_mapped=len(leaf_direct),
        leaf_inherited_mapped=len(leaf_effective),
        leaf_unmapped_ids=leaf_unmapped,
    )
