"""规划正文篇幅截断（对齐小晓约 8000 字口径）。"""

from __future__ import annotations

PLAN_CHAR_LIMIT = 8000
PLAN_SOFT_HINT = 7800
_CLOSURE = "\n\n（篇幅已达上限，后续细节见方案目录与正文展开。）"


def truncate_plan_markdown(text: str, *, limit: int = PLAN_CHAR_LIMIT) -> tuple[str, bool]:
    """在段落边界截断超长规划；返回 (正文, 是否截断)。"""
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw, False

    cut = raw[:limit]
    # 优先落在空行或 Markdown 标题前
    best = -1
    for sep in ("\n\n", "\n### ", "\n## ", "\n# "):
        idx = cut.rfind(sep)
        if idx > limit // 2:
            best = max(best, idx)
    if best > 0:
        cut = cut[:best].rstrip()
    else:
        cut = cut.rstrip()

    out = cut + _CLOSURE
    if len(out) > limit:
        # 收束句优先保留
        keep = max(0, limit - len(_CLOSURE))
        out = cut[:keep].rstrip() + _CLOSURE
    return out, True
