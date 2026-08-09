"""Step4 段落设置 AI 帮写：走 chapter.write_assist v2。"""

from __future__ import annotations

from typing import Literal

from app.integrations.llm.prompts.chapter import render_chapter_write_assist

WriteAssistField = Literal["direction", "require"]

DIRECTION_MAX_CHARS = 500
REQUIRE_MAX_CHARS = 700


def build_write_assist_messages(
    *,
    field: WriteAssistField,
    node_title: str,
    path_titles: str,
    plan_excerpt: str,
    score_snippet: str,
    hint: str | None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
):
    """兼容旧接口：返回 messages；同时可取 RenderedPrompt 属性见 build_write_assist_rendered。"""
    rendered = build_write_assist_rendered(
        field=field,
        node_title=node_title,
        path_titles=path_titles,
        plan_excerpt=plan_excerpt,
        score_snippet=score_snippet,
        hint=hint,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )
    return list(rendered.messages)


def build_write_assist_rendered(
    *,
    field: WriteAssistField,
    node_title: str,
    path_titles: str,
    plan_excerpt: str,
    score_snippet: str,
    hint: str | None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
):
    plan = (plan_excerpt or "").strip()
    if len(plan) > 1200:
        plan = plan[:1200] + "\n…（规划已截断）"
    path = path_titles or node_title or "未命名"
    return render_chapter_write_assist(
        field=field,
        chapter_path=path,
        score_items=score_snippet or "",
        plan_excerpt=plan,
        user_hint=(hint or "").strip(),
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )


def cap_assist_text(field: WriteAssistField, text: str) -> str:
    limit = DIRECTION_MAX_CHARS if field == "direction" else REQUIRE_MAX_CHARS
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"
