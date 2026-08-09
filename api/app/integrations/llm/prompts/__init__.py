"""Prompt registry：CURRENT + SPECS；对外 get / render / list / 快照。"""

from __future__ import annotations

from app.integrations.llm.prompts.base import (
    COMMON_EXTRACT_GUARD,
    COMMON_SYSTEM_GUARD,
    ContextBlock,
    PromptSpec,
    PromptVersionUnavailableError,
    RenderedPrompt,
    assemble_context_blocks,
    build_rendered_prompt,
    compute_rendered_prompt_hash,
    compute_spec_hash,
    fill_common_system_guard,
    resolve_max_tokens,
    wrap_user_requirements,
)
from app.integrations.llm.prompts import chapter as chapter_mod
from app.integrations.llm.prompts import knowledge as knowledge_mod
from app.integrations.llm.prompts import outline as outline_mod
from app.integrations.llm.prompts import parse as parse_mod
from app.integrations.llm.prompts import plan as plan_mod
from app.integrations.llm.prompts.chapter import (
    render_chapter_image_keywords,
    render_chapter_rewrite,
    render_chapter_text_transform,
    render_chapter_write,
    render_chapter_write_assist,
)
from app.integrations.llm.prompts.fence import fence_untrusted
from app.integrations.llm.prompts.industry import (
    get_industry_profile,
    industry_profile_label,
)
from app.integrations.llm.prompts.knowledge import render_knowledge_enrich
from app.integrations.llm.prompts.outline import (
    build_outline_system,
    render_outline_ai_edit,
    render_outline_directions,
    render_outline_generate,
    render_outline_preview,
    render_outline_word_length,
)
from app.integrations.llm.prompts.plan import render_plan_generate
from app.integrations.llm.prompts.parse import (
    render_json_syntax_repair,
    render_overview_chunk,
    render_overview_extract,
    render_overview_merge,
    render_score_extract,
    render_tech_dir_extract,
    render_toc_format,
)

SPECS: dict[tuple[str, str], PromptSpec] = {}
SPECS.update(plan_mod.SPECS)
SPECS.update(outline_mod.SPECS)
SPECS.update(chapter_mod.SPECS)
SPECS.update(parse_mod.SPECS)
SPECS.update(knowledge_mod.SPECS)

CURRENT: dict[str, str] = {}
CURRENT.update(plan_mod.CURRENT)
CURRENT.update(outline_mod.CURRENT)
CURRENT.update(chapter_mod.CURRENT)
CURRENT.update(parse_mod.CURRENT)
CURRENT.update(knowledge_mod.CURRENT)


def get_prompt(key: str, version: str | None = None) -> PromptSpec:
    """取 PromptSpec。version=None 用 CURRENT；显式 version 必须精确命中。"""
    if version is None:
        current = CURRENT.get(key)
        if current is None:
            raise PromptVersionUnavailableError(key)
        version = current
    spec = SPECS.get((key, version))
    if spec is None:
        raise PromptVersionUnavailableError(key, version)
    return spec


def list_prompt_keys() -> list[str]:
    return sorted(CURRENT.keys())


def list_prompt_versions(key: str) -> list[str]:
    return sorted(v for (k, v) in SPECS if k == key)


def build_prompt_snapshot(
    key: str,
    *,
    version: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
) -> dict[str, str | None]:
    """Job payload 用版本快照（§9.3）；不含明文招文。"""
    spec = get_prompt(key, version)
    profile = get_industry_profile(biz_type)
    return {
        "key": spec.key,
        "version": spec.version,
        "effective_biz_type": biz_type,
        "effective_biz_subtype": biz_subtype,
        "effective_biz_detail": biz_detail,
        "industry_profile_version": profile.version if profile else None,
    }


__all__ = [
    "COMMON_EXTRACT_GUARD",
    "COMMON_SYSTEM_GUARD",
    "CURRENT",
    "ContextBlock",
    "PromptSpec",
    "PromptVersionUnavailableError",
    "RenderedPrompt",
    "SPECS",
    "assemble_context_blocks",
    "build_outline_system",
    "build_prompt_snapshot",
    "build_rendered_prompt",
    "compute_rendered_prompt_hash",
    "compute_spec_hash",
    "fence_untrusted",
    "fill_common_system_guard",
    "get_industry_profile",
    "get_prompt",
    "industry_profile_label",
    "list_prompt_keys",
    "list_prompt_versions",
    "render_chapter_image_keywords",
    "render_chapter_rewrite",
    "render_chapter_text_transform",
    "render_chapter_write",
    "render_chapter_write_assist",
    "render_json_syntax_repair",
    "render_knowledge_enrich",
    "render_outline_ai_edit",
    "render_outline_directions",
    "render_outline_generate",
    "render_outline_preview",
    "render_outline_word_length",
    "render_overview_chunk",
    "render_overview_extract",
    "render_overview_merge",
    "render_plan_generate",
    "render_score_extract",
    "render_tech_dir_extract",
    "render_toc_format",
    "resolve_max_tokens",
    "wrap_user_requirements",
]
