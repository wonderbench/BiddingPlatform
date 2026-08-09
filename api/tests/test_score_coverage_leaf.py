"""叶节点继承评分：父挂分不得冒充叶自身直接覆盖。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.outline.score_coverage import _effective_leaf_refs


def test_leaf_inherited_refs_include_parent_only() -> None:
    parent = SimpleNamespace(id="p1", parent_id=None, score_refs_json='["S-Q"]')
    leaf = SimpleNamespace(id="c1", parent_id="p1", score_refs_json="[]")
    nodes_map = {"p1": parent, "c1": leaf}
    own, effective = _effective_leaf_refs(leaf, nodes_map)  # type: ignore[arg-type]
    assert own == set()
    assert effective == {"S-Q"}


def test_leaf_own_refs_without_parent() -> None:
    leaf = SimpleNamespace(id="c1", parent_id=None, score_refs_json='["S-A", "S-A"]')
    own, effective = _effective_leaf_refs(leaf, {"c1": leaf})  # type: ignore[arg-type]
    assert own == {"S-A"}
    assert effective == {"S-A"}
