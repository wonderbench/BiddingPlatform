"""Step4 选区变换：走 chapter.text_transform v2。"""

from __future__ import annotations

from typing import Literal

from app.integrations.llm.prompts.chapter import render_chapter_text_transform

TextTransformAction = Literal["expand", "shrink", "rewrite", "summarize_table"]

_ACTION_CAP: dict[TextTransformAction, int] = {
    "expand": 12000,
    "shrink": 4000,
    "rewrite": 7000,
    "summarize_table": 4000,
}


def build_text_transform_messages(
    *,
    action: TextTransformAction,
    node_title: str,
    plan_excerpt: str,
    selected_text: str,
    hint: str | None,
    path_titles: str = "",
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
):
    rendered = build_text_transform_rendered(
        action=action,
        node_title=node_title,
        plan_excerpt=plan_excerpt,
        selected_text=selected_text,
        hint=hint,
        path_titles=path_titles,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )
    return list(rendered.messages)


def build_text_transform_rendered(
    *,
    action: TextTransformAction,
    node_title: str,
    plan_excerpt: str,
    selected_text: str,
    hint: str | None,
    path_titles: str = "",
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
):
    meta = path_titles or node_title or "未命名"
    facts = (plan_excerpt or "").strip()
    if len(facts) > 800:
        facts = facts[:800] + "…"
    return render_chapter_text_transform(
        action=action,
        chapter_meta=meta,
        selected_text=selected_text,
        supporting_facts=facts,
        user_hint=(hint or "").strip(),
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )


def max_tokens_for_action(action: TextTransformAction) -> int:
    defaults = {
        "expand": 2048,
        "shrink": 1024,
        "rewrite": 1536,
        "summarize_table": 1024,
    }
    return defaults[action]


def cap_transform_text(action: TextTransformAction, text: str) -> str:
    limit = _ACTION_CAP[action]
    cleaned = (text or "").strip()
    if action == "summarize_table":
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"
