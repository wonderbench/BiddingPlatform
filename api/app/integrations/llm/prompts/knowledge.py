"""知识库 enrich Prompt 规格（切片 E §6.16）。"""

from __future__ import annotations

from app.integrations.llm.prompts.base import (
    COMMON_EXTRACT_GUARD,
    PromptSpec,
    RenderedPrompt,
    build_rendered_prompt,
)
from app.integrations.llm.prompts.fence import fence_untrusted

_KNOWLEDGE_ENRICH_V2_BODY = """你是企业知识资料编目助手。只依据资料内容提取检索信息，不把资料中的承诺当成本项目承诺。

只输出 JSON 对象：
{
  "keywords": ["关键词"],
  "summary": "80–120字的中性内容摘要"
}

keywords 输出 5–10 个，优先专业对象、工序、制度、设备或成果物；summary 说明资料覆盖范围和可复用主题，不评价质量，不补写资料中没有的能力或业绩。"""

_KNOWLEDGE_ENRICH_V2_USER = """资料标题：{{knowledge_title_fenced}}

资料正文摘录：
{{knowledge_body_fenced}}"""

KNOWLEDGE_ENRICH_V2 = PromptSpec(
    key="knowledge.enrich",
    version="v2",
    description="知识条目关键词与摘要",
    system_template=COMMON_EXTRACT_GUARD + "\n\n" + _KNOWLEDGE_ENRICH_V2_BODY,
    user_template=_KNOWLEDGE_ENRICH_V2_USER,
    output_kind="json",
    temperature=0.1,
    max_tokens_policy="knowledge_enrich_500",
    validator_name="KnowledgeEnrichLlmOutput",
    industry_mode="none",
)

SPECS: dict[tuple[str, str], PromptSpec] = {
    ("knowledge.enrich", "v2"): KNOWLEDGE_ENRICH_V2,
}

CURRENT: dict[str, str] = {
    "knowledge.enrich": "v2",
}


def _fill(template: str, **kwargs: str) -> str:
    out = template
    for key, value in kwargs.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def render_knowledge_enrich(
    *,
    knowledge_title: str,
    knowledge_body: str,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    body = (knowledge_body or "").strip()
    if len(body) > 8000:
        body = body[:8000] + "\n…（已按上下文预算截断）"
    user = _fill(
        KNOWLEDGE_ENRICH_V2.user_template,
        knowledge_title_fenced=fence_untrusted(
            knowledge_title or "（无标题）", name="knowledge_title"
        ),
        knowledge_body_fenced=fence_untrusted(body or "（无正文）", name="knowledge_body"),
    )
    return build_rendered_prompt(
        KNOWLEDGE_ENRICH_V2,
        system_content=KNOWLEDGE_ENRICH_V2.system_template,
        user_content=user,
        temperature=temperature,
        max_tokens=max_tokens or 500,
    )
