"""规划正文篇幅：默认不硬截断；仅对异常超长稿做安全兜底。"""

from __future__ import annotations

# 历史产品口径曾用 8000；现改为软目标（prompt）+ 异常兜底，避免腰斩完整方案
PLAN_SAFETY_LIMIT = 50_000
# 兼容旧测试/引用名
PLAN_CHAR_LIMIT = PLAN_SAFETY_LIMIT
_CLOSURE = "\n\n（正文过长已做安全截断，后续细节见方案目录与正文展开。）"


def truncate_plan_markdown(text: str, *, limit: int = PLAN_SAFETY_LIMIT) -> tuple[str, bool]:
    """仅当超过安全上限时在段落边界截断；常规篇幅原样返回。"""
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
        keep = max(0, limit - len(_CLOSURE))
        out = cut[:keep].rstrip() + _CLOSURE
    return out, True
