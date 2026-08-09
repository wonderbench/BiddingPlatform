"""Step4 插图关键词：走 chapter.image_keywords v2 + DTO。"""

from __future__ import annotations

from app.domains.chapters.llm_schemas import ImageKeywordsLlmOutput
from app.integrations.llm.json_util import extract_and_validate_object
from app.integrations.llm.prompts.chapter import render_chapter_image_keywords

KEYWORD_LIMIT = 16
KEYWORD_MAX_LEN = 16


def build_image_keywords_messages(
    *,
    node_title: str,
    path_titles: str,
    content_excerpt: str,
):
    rendered = build_image_keywords_rendered(
        node_title=node_title,
        path_titles=path_titles,
        content_excerpt=content_excerpt,
    )
    return list(rendered.messages)


def build_image_keywords_rendered(
    *,
    node_title: str,
    path_titles: str,
    content_excerpt: str,
):
    excerpt = (content_excerpt or "").strip()
    if len(excerpt) > 3000:
        excerpt = excerpt[:3000] + "…"
    title = node_title or path_titles or "未命名"
    return render_chapter_image_keywords(
        chapter_title=title,
        chapter_excerpt=excerpt,
    )


def parse_image_keywords(text: str) -> list[str]:
    try:
        dto = extract_and_validate_object(
            text, model=ImageKeywordsLlmOutput, kind="插图关键词"
        )
        return list(dto.keywords)[:KEYWORD_LIMIT]
    except Exception:
        # 宽松回落：兼容略少于 4 个的模型输出
        from app.integrations.llm.json_util import extract_json_object

        data = extract_json_object(text, kind="插图关键词")
        raw = data.get("keywords")
        if not isinstance(raw, list):
            return []
        seen: set[str] = set()
        out: list[str] = []
        for item in raw:
            kw = str(item).strip().replace("\n", "")
            if len(kw) < 2 or len(kw) > KEYWORD_MAX_LEN:
                continue
            if kw in seen:
                continue
            seen.add(kw)
            out.append(kw)
            if len(out) >= KEYWORD_LIMIT:
                break
        return out
