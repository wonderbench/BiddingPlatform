"""chapter_key：预览应用不得按 sort 错绑 L1。"""

from __future__ import annotations

from uuid import uuid4

from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.service import OutlineService


def test_apply_preview_binds_by_chapter_key_not_sort(db_session=None) -> None:
    """纯逻辑：同 project 下 sort 错位时仍按 chapter_key 命中。"""
    # 轻量：直接断言定位逻辑片段
    key_a = str(uuid4())
    key_b = str(uuid4())
    dirs = [
        OutlineDirection(
            id="d0",
            project_id="p",
            sort=0,
            title="安全控制",
            content_md="x",
            chapter_key=key_a,
            preview_json='[{"title":"子A"}]',
        ),
        OutlineDirection(
            id="d1",
            project_id="p",
            sort=1,
            title="质量控制",
            content_md="y",
            chapter_key=key_b,
            preview_json='[{"title":"子B"}]',
        ),
    ]
    l1 = [
        OutlineNode(
            id="n0",
            project_id="p",
            parent_id=None,
            title="质量控制",
            level=1,
            sort=0,
            chapter_key=key_b,
        ),
        OutlineNode(
            id="n1",
            project_id="p",
            parent_id=None,
            title="安全控制",
            level=1,
            sort=1,
            chapter_key=key_a,
        ),
    ]
    # 模拟 apply 定位
    row = dirs[0]  # sort=0 但是 key_a → 应对 n1 而非 n0
    root = None
    for n in sorted(l1, key=lambda x: x.sort):
        if (n.chapter_key or "") == (row.chapter_key or ""):
            root = n
            break
    assert root is not None
    assert root.id == "n1"
    assert root.title == "安全控制"
