"""目录父子引用校验：自引用/环须拒绝。"""

from __future__ import annotations

import pytest

from app.domains.outline.errors import OutlineGenerateError
from app.domains.outline.models import OutlineNode
from app.domains.outline.service import _validate_outline_parent_refs


def _node(node_id: str, parent_id: str | None) -> OutlineNode:
    return OutlineNode(
        id=node_id,
        project_id="p1",
        parent_id=parent_id,
        title=node_id,
        level=1,
        target_words=0,
        sort=0,
        score_refs_json=None,
    )


def test_rejects_self_parent() -> None:
    with pytest.raises(OutlineGenerateError, match="自身"):
        _validate_outline_parent_refs([_node("a", "a")])


def test_rejects_cycle() -> None:
    with pytest.raises(OutlineGenerateError, match="环"):
        _validate_outline_parent_refs([_node("a", "b"), _node("b", "a")])


def test_rejects_missing_parent() -> None:
    with pytest.raises(OutlineGenerateError, match="父节点"):
        _validate_outline_parent_refs([_node("a", "missing")])


def test_accepts_valid_tree() -> None:
    _validate_outline_parent_refs([_node("root", None), _node("child", "root")])
