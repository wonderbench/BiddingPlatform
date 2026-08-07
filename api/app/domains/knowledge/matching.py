"""知识库章节匹配：按标题关键词选文并截取短摘录（无向量库）。"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository

# 单篇摘录与总预算，避免撑爆章节 Prompt
EXCERPT_PER_ITEM = 1200
EXCERPT_TOTAL_BUDGET = 3200
MATCH_LIMIT = 3
CANDIDATE_LIMIT = 30

_TEXT_SUFFIXES = (".md", ".markdown", ".txt")
# 过短或无信息量的 token 不参与匹配
_STOP_BIGRAMS = frozenset(
    {
        "方案",
        "技术",
        "标书",
        "投标",
        "招标",
        "文件",
        "说明",
        "专篇",
        "章节",
        "内容",
        "要求",
    }
)


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text.lower())
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _score_title(chapter_title: str, item_title: str) -> int:
    ct = re.sub(r"\s+", "", chapter_title.strip().lower())
    it = re.sub(r"\s+", "", item_title.strip().lower())
    if not ct or not it:
        return 0
    # 整段包含：强相关
    if ct in it or it in ct:
        return 10
    grams = _bigrams(ct) - _STOP_BIGRAMS
    if not grams:
        return 0
    return sum(1 for g in grams if g in it)


def _is_text_path(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(suf) for suf in _TEXT_SUFFIXES)


def _read_excerpt(abs_path: Path, limit: int) -> str | None:
    if not abs_path.is_file():
        return None
    try:
        raw = abs_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        try:
            raw = abs_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    text = raw.strip()
    if not text:
        return None
    if len(text) > limit:
        return text[:limit] + "\n…（摘录已截断）"
    return text


def match_knowledge_excerpts(
    db: Session,
    user_id: str,
    chapter_title: str,
    *,
    limit: int = MATCH_LIMIT,
) -> str:
    """按章节标题匹配知识库条目，返回供 Prompt 使用的摘录文本。

    PDF 仅能靠标题匹配提示，不解析正文；无匹配时回退为标题列表。
    """
    repo = KnowledgeRepository(db)
    items = repo.list_ready_items(user_id, limit=CANDIDATE_LIMIT)
    if not items:
        return "（暂无知识库资料）"

    scored: list[tuple[int, KnowledgeItem]] = []
    for item in items:
        score = _score_title(chapter_title, item.title)
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda x: -x[0])
    matched = [item for _, item in scored[:limit]]

    files_root = Path(get_settings().FILES_ROOT)
    if not matched:
        # 无关键词命中：仍给标题列表，避免 Prompt 完全失去知识库提示
        titles = "\n".join(f"- {it.title}" for it in items[:10])
        return f"（未匹配到与本章强相关的资料，可供参考的标题）\n{titles}"

    blocks: list[str] = []
    used = 0
    for item in matched:
        remain = EXCERPT_TOTAL_BUDGET - used
        if remain <= 80:
            break
        per = min(EXCERPT_PER_ITEM, remain)
        if _is_text_path(item.path):
            excerpt = _read_excerpt(files_root / item.path, per)
            if excerpt:
                blocks.append(f"### {item.title}\n{excerpt}")
                used += len(excerpt) + len(item.title) + 8
                continue
        # PDF 或读失败：仅标题提示
        blocks.append(f"### {item.title}\n（该资料为非文本或无法读取，请结合标题自行引用）")
        used += len(item.title) + 40

    return "\n\n".join(blocks) if blocks else "（暂无知识库资料）"
