"""解析类 Prompt 规格（切片 C：overview / score / tech_dir / toc）。"""

from __future__ import annotations

import json

from app.integrations.llm.prompts.base import (
    COMMON_EXTRACT_GUARD,
    PromptSpec,
    RenderedPrompt,
    build_rendered_prompt,
)
from app.integrations.llm.prompts.fence import fence_untrusted
from app.integrations.llm.prompts.industry import get_industry_profile, industry_profile_label

# ─── v1：现行内联文案登记，供 CURRENT 切到 v2 后仍可按版本解析 ───

OVERVIEW_EXTRACT_V1_SYSTEM = (
    "你是招投标写标助手。根据招文片段整理「工程概况」正文，供技术方案撰写使用。"
    "只输出 Markdown 正文，不要代码围栏，不要前言。"
    "必须使用以下一级标题结构（可按实际删减空节，但勿改标题用词）：\n"
    "# 工程概况\n"
    "## 一、项目概况\n"
    "## 二、工程（或服务）范围\n"
    "## 三、技术与质量要求\n"
    "## 四、其他要求\n"
    "项目概况需含：项目名称、编号、采购单位、地点/标段、规模、用途、工期、预算（有则写）。"
    "不要复制封面、前附表整表、总目录页码；不要编造招文未出现的事实。"
)

OVERVIEW_MERGE_V1_SYSTEM = (
    "你是招投标写标助手。将多段「概况要点」合并为完整「工程概况」正文。"
    "只输出 Markdown 正文，不要代码围栏，不要前言。"
    "必须使用以下标题结构（可按实际删减空节，但勿改标题用词）：\n"
    "# 工程概况\n"
    "## 一、项目概况\n"
    "## 二、工程（或服务）范围\n"
    "## 三、技术与质量要求\n"
    "## 四、其他要求\n"
    "去重合并要点；不要编造招文未出现的事实。"
)

SCORE_EXTRACT_V1_SYSTEM = (
    "你是招投标文件结构化助手。仅输出 JSON 对象，不要 Markdown 说明。"
    "字段：scores（数组）、veto（数组）。"
    "每项含 name（必填）、points（数字或 null）、detail（细则原文摘要）、"
    "confidence（0-1 小数）。"
    "只抽取技术/商务评分办法中的评分项与否决/废标条款；找不到则对应数组为空。"
    "detail 须据摘录如实抄录分档；招文未出现的内容不得臆造，"
    "禁止写「原文截断」「原文截断未显示」「未见后续分档」等占位语。"
)

TECH_DIR_EXTRACT_V1_SYSTEM = (
    "你是招投标写标助手。根据招文片段，抽取「技术标/服务方案/技术方案」的"
    "**目录模板要求**（招标方要求投标人方案应包含的章节目录），"
    "不是招文自身总目录，也不是商务标格式清单。"
    '只输出 JSON 对象：{"tech_dir":["章标题",...]}。'
    "标题保持原文用语，按出现顺序，去重；没有则 tech_dir 为空数组。"
    "不要代码围栏，不要前言。"
)

TOC_FORMAT_V1_SYSTEM = (
    "你是招投标写标助手。用户粘贴了一段「已有技术标目录」原文（可能含页码、杂讯、表格残片）。"
    "请整理为清晰的方案目录，每行一个章节标题，可保留缩进表示层级（两空格一级）。"
    '只输出 JSON：{"toc":["第一章 …","  第一节 …",...]}。'
    "不要编造粘贴文本中没有的章节；不要代码围栏，不要前言。"
)

# ─── v2 / chunk v1：方案 §6.1–6.5 ───

_OVERVIEW_FACTS_V1_BODY = """你是招标文件事实抽取助手。只从多区域招文摘录中抽取原子事实，不写项目概况长文，不得用行业常识补全原文未出现的内容。

当前工程类别只用于提醒应查找的字段，不作为事实：
{{overview_focus}}

只输出一个 JSON 对象：

{
  "facts": {
    "project_name": null,
    "project_no": null,
    "purchaser": null,
    "location": null,
    "lot": null,
    "scope": null,
    "scale": null,
    "duration": null,
    "budget": null,
    "standards": ["字符串"],
    "acceptance": ["字符串"],
    "mandatory_constraints": ["字符串"]
  },
  "missing_fields": ["未在摘录中找到的字段名"]
}

要求：金额、编号、期限保留原文单位与写法；同一事实只保留一次；摘录未出现的字段填 null 或列入 missing_fields。"""

_OVERVIEW_SUMMARY_FROM_FACTS_V1_BODY = """你是项目概况撰写助手。仅根据已抽取的结构化事实生成概况正文，不得增加事实中没有的数字、标准、范围或承诺。

只输出 JSON：
{"summary_md": "# 项目概况\\n..."}

summary_md 要求：
1. 唯一一级标题「# 项目概况」；
2. 可用「## 一、基本信息」等二级标题，无事实的空节省略；
3. 全文约 800–1500 个中文字符，不超过 1800 字符；
4. 不写写作建议或投标提示。"""


_OVERVIEW_EXTRACT_V2_BODY = """你是招标文件事实整理助手。任务是从招文摘录中整理可供后续规划和写作使用的项目概况，不负责提出写作建议，也不得使用行业常识补全原文。

当前工程类别只用于提醒应查找的字段，不作为事实：
{{overview_focus}}

只输出一个 JSON 对象，不要代码围栏、前言或解释：

{
  "summary_md": "# 项目概况\\n...",
  "facts": {
    "project_name": null,
    "project_no": null,
    "purchaser": null,
    "location": null,
    "lot": null,
    "scope": null,
    "scale": null,
    "duration": null,
    "budget": null,
    "standards": ["字符串"],
    "acceptance": ["字符串"],
    "mandatory_constraints": ["字符串"]
  },
  "missing_fields": ["未在摘录中找到的字段名"]
}

summary_md 要求：
1. 使用“# 项目概况”为唯一一级标题；
2. 可使用“## 一、基本信息”“## 二、工作范围与目标”“## 三、关键技术或服务要求”“## 四、履约与验收约束”，没有事实的空节直接省略；
3. 全文约 800–1500 个中文字符；
4. 不复制封面、总目录和整张前附表；
5. 不写“建议、应在投标文件中、可从以下方面”等写作提示；
6. 同一事实只出现一次，金额、期限、数量和标准号保留原单位与原表达。"""

_OVERVIEW_CHUNK_V1_BODY = """你只负责从当前招文窗口提取项目概况相关事实，不写完整概况。只输出 JSON 对象：

{
  "facts": [
    {"field": "字段名", "value": "原文事实", "evidence": "不超过80字的原文依据"}
  ],
  "requirements": ["技术、服务、履约或验收要求"],
  "standards": ["标准号及名称"]
}

facts 最多 24 项，requirements 最多 20 项，standards 最多 20 项；没有内容返回空数组。不得推断、改写数字或补全当前窗口未出现的事实。相同事实在本窗口只保留一次。"""

_OVERVIEW_MERGE_V2_BODY = """你是项目概况合并助手。请仅根据各窗口已抽取的结构化事实，去重并整理项目概况。不得重新解释证据，不得增加窗口结果中没有的数字、标准、范围或承诺。

输出格式与 parse.overview.extract 完全相同。summary_md 使用唯一“# 项目概况”一级标题和必要的二级标题，控制在 800–1500 个中文字符。事实冲突时保留双方原表达，在 mandatory_constraints 中标记“存在冲突，需人工确认”，不得擅自选择。"""

_SCORE_EXTRACT_V2_BODY = """你是招投标评分与否决条款结构化助手。只抽取当前摘录明确出现的技术、商务评分项以及否决、废标或无效投标条款。

只输出 JSON 对象：

{
  "scores": [
    {
      "section": null,
      "name": "评分项名称",
      "points": null,
      "detail": "完整保留评分档次、条件和分值关系的原文摘要",
      "confidence": 0.0,
      "evidence": "不超过120字的原文定位依据"
    }
  ],
  "veto": [
    {
      "name": "否决条款短名称",
      "detail": "触发条件和后果",
      "confidence": 0.0,
      "evidence": "不超过120字的原文定位依据"
    }
  ]
}

要求：
1. section 填写本项所属的最近一级评分大项，无法确定时为 null；
2. points 只填写本项总分的数字，无法确定时为 null；不得把分档中的任一分值误当总分；
3. detail 须保留各档条件、分值和关键限制，不能只写概括性标题；
4. 同一评分项跨页延续时合并，无法确认是否同项时保留并降低 confidence；
5. veto 只收录原文明确写有否决、废标、无效投标或不予受理后果的条款；仅有“须/应”等强制表述但未写后果时不得升级为否决条款，按评分或强制要求记录；
6. 找不到则返回空数组；
7. 禁止写“原文截断、未见后续、请人工补充”等占位语；
8. 不得从项目行业或常见评分办法推测原文没有的内容。"""

_TECH_DIR_V2_BODY = """你是招标文件“技术标编制目录要求”抽取助手。只抽取招文明示要求投标文件响应或编制的技术标章节，不要把招文总目录、评分细则说明、合同通用条款或附件名称当成技术标目录。

只输出 JSON 对象：
{"tech_dir": [{"title": "原文标题", "level": 1, "evidence": "不超过80字的原文依据"}]}

要求：
1. title 尽量保持原文，不扩写；
2. level 为 1–6，层级必须连续；
3. 最多 40 项；找不到返回空数组；
4. 不得依据行业常识自行补章。"""

_TOC_FORMAT_V2_BODY = """你是目录格式整理助手。只把输入中的已有目录条目整理为结构化层级，不修改章名含义，不增加输入中没有的章节。

只输出 JSON 对象：
{"toc": [{"title": "原目录标题", "level": 1}]}

要求：
1. 按原顺序输出，最多 80 项；
2. level 为 1–6，层级必须连续，首项为 1；
3. 去除页码、点线和重复编号，但保留有业务含义的章名；
4. 无法判断层级时按原缩进和编号保守处理，不得补造目录。"""

_JSON_REPAIR_SYSTEM = """你是 JSON 格式修复器。只修复语法、字段名、字段类型和 JSON 外壳，不增加、删除或改写业务事实。

只输出修复后的 JSON，不要解释。必须符合以下精简 Schema：
{{output_schema}}

当前校验错误：
{{validation_errors}}"""


def _with_extract_guard(body: str) -> str:
    return f"{COMMON_EXTRACT_GUARD}\n\n{body.strip()}"


def _fill(template: str, **kwargs: str) -> str:
    out = template
    for key, value in kwargs.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def _overview_focus_text(biz_type: str | None) -> str:
    profile = get_industry_profile(biz_type)
    if profile is None:
        return "（未指定工程类别，按通用招文事实字段查找）"
    return profile.overview_focus


OVERVIEW_EXTRACT_V1 = PromptSpec(
    key="parse.overview.extract",
    version="v1",
    description="概况单次整理（历史 Markdown）",
    system_template=OVERVIEW_EXTRACT_V1_SYSTEM,
    user_template="方案名称参考：{{title}}\n\n招文 Markdown 摘录：\n\n{{tender_excerpt}}",
    output_kind="markdown",
    temperature=0.4,
    max_tokens_policy="parse_overview_extract_2200",
    validator_name="OverviewLlmOutput",
    industry_mode="none",
)

OVERVIEW_EXTRACT_V2 = PromptSpec(
    key="parse.overview.extract",
    version="v2",
    description="概况单次结构化抽取",
    system_template=_with_extract_guard(_OVERVIEW_EXTRACT_V2_BODY),
    user_template=(
        "请整理以下招文摘录。\n\n"
        "来源信息：\n{{source_metadata_fenced}}\n\n"
        "招文概况相关摘录：\n{{tender_excerpt_fenced}}"
    ),
    output_kind="json",
    temperature=0.1,
    max_tokens_policy="parse_overview_extract_2200",
    validator_name="OverviewLlmOutput",
    industry_mode="overview_focus",
)

OVERVIEW_FACTS_V1 = PromptSpec(
    key="parse.overview.facts",
    version="v1",
    description="多区域招文原子事实抽取",
    system_template=_with_extract_guard(_OVERVIEW_FACTS_V1_BODY),
    user_template=(
        "请从以下多区域招文摘录抽取事实。\n\n"
        "来源信息：\n{{source_metadata_fenced}}\n\n"
        "招文证据包：\n{{tender_excerpt_fenced}}"
    ),
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_overview_chunk_1200",
    validator_name="OverviewFactsLlmOutput",
    industry_mode="overview_focus",
)

OVERVIEW_SUMMARY_FROM_FACTS_V1 = PromptSpec(
    key="parse.overview.summary",
    version="v1",
    description="基于已确认事实生成概况正文",
    system_template=_with_extract_guard(_OVERVIEW_SUMMARY_FROM_FACTS_V1_BODY),
    user_template=(
        "来源信息：\n{{source_metadata_fenced}}\n\n"
        "已确认事实 JSON：\n{{facts_json_fenced}}"
    ),
    output_kind="json",
    temperature=0.2,
    max_tokens_policy="parse_overview_extract_2200",
    validator_name="OverviewSummaryLlmOutput",
    industry_mode="none",
)

OVERVIEW_CHUNK_V1 = PromptSpec(
    key="parse.overview.chunk",
    version="v1",
    description="概况分窗事实抽取",
    system_template=_with_extract_guard(_OVERVIEW_CHUNK_V1_BODY),
    user_template=(
        "当前为概况相关摘录第 {{chunk_index}}/{{chunk_total}} 窗：\n"
        "{{tender_chunk_fenced}}"
    ),
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_overview_chunk_1200",
    validator_name="OverviewChunkLlmOutput",
    industry_mode="none",
)

OVERVIEW_MERGE_V1 = PromptSpec(
    key="parse.overview.merge",
    version="v1",
    description="概况要点合并（历史 Markdown）",
    system_template=OVERVIEW_MERGE_V1_SYSTEM,
    user_template="方案名称参考：{{title}}\n\n各窗提取的要点：\n\n{{notes}}",
    output_kind="markdown",
    temperature=0.4,
    max_tokens_policy="parse_overview_merge_2200",
    validator_name="OverviewLlmOutput",
    industry_mode="none",
)

OVERVIEW_MERGE_V2 = PromptSpec(
    key="parse.overview.merge",
    version="v2",
    description="概况分窗结构化合并",
    system_template=_with_extract_guard(_OVERVIEW_MERGE_V2_BODY),
    user_template=(
        "来源信息：\n{{source_metadata_fenced}}\n\n"
        "各窗口结构化结果：\n{{chunk_results_fenced}}"
    ),
    output_kind="json",
    temperature=0.1,
    max_tokens_policy="parse_overview_merge_2200",
    validator_name="OverviewLlmOutput",
    industry_mode="overview_focus",
)

SCORE_EXTRACT_V1 = PromptSpec(
    key="parse.score.extract",
    version="v1",
    description="评分/否决抽取（历史）",
    system_template=SCORE_EXTRACT_V1_SYSTEM,
    user_template=(
        "以下为招文评分相关摘录（第 {{chunk_index}}/{{chunk_total}} 段）。"
        "请只根据本段抽取评分项与否决项；本段没有的不要编造。\n\n{{score_excerpt}}"
    ),
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_score_extract_4000",
    validator_name="ScoreExtractLlmOutput",
    industry_mode="none",
)

SCORE_EXTRACT_V2 = PromptSpec(
    key="parse.score.extract",
    version="v2",
    description="评分/否决结构化抽取",
    system_template=_with_extract_guard(_SCORE_EXTRACT_V2_BODY),
    user_template=(
        "以下为评分或否决条款相关摘录第 {{chunk_index}}/{{chunk_total}} 窗。"
        "只处理本窗事实：\n{{score_excerpt_fenced}}"
    ),
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_score_extract_4000",
    validator_name="ScoreExtractLlmOutput",
    industry_mode="none",
)

TECH_DIR_EXTRACT_V1 = PromptSpec(
    key="parse.tech_dir.extract",
    version="v1",
    description="技术标目录要求（历史字符串数组）",
    system_template=TECH_DIR_EXTRACT_V1_SYSTEM,
    user_template="{{tech_dir_excerpt}}",
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_tech_dir_1500",
    validator_name="TechDirLlmOutput",
    industry_mode="none",
)

TECH_DIR_EXTRACT_V2 = PromptSpec(
    key="parse.tech_dir.extract",
    version="v2",
    description="技术标目录要求结构化抽取",
    system_template=_with_extract_guard(_TECH_DIR_V2_BODY),
    user_template=(
        "请从以下招文区域抽取技术标编制目录要求：\n{{tech_dir_excerpt_fenced}}"
    ),
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_tech_dir_1500",
    validator_name="TechDirLlmOutput",
    industry_mode="none",
)

TOC_FORMAT_V1 = PromptSpec(
    key="parse.toc.format",
    version="v1",
    description="已有目录整理（历史字符串数组）",
    system_template=TOC_FORMAT_V1_SYSTEM,
    user_template="{{toc_text}}",
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_toc_format_2000",
    validator_name="TocFormatLlmOutput",
    industry_mode="none",
)

TOC_FORMAT_V2 = PromptSpec(
    key="parse.toc.format",
    version="v2",
    description="已有目录结构化整理",
    system_template=_with_extract_guard(_TOC_FORMAT_V2_BODY),
    user_template="请整理以下已有目录文本：\n{{toc_text_fenced}}",
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="parse_toc_format_2000",
    validator_name="TocFormatLlmOutput",
    industry_mode="none",
)

JSON_SYNTAX_REPAIR_V1 = PromptSpec(
    key="common.json.syntax_repair",
    version="v1",
    description="JSON 语法/字段形状单次修复",
    system_template=_JSON_REPAIR_SYSTEM,
    user_template="原始模型输出：\n{{invalid_output_fenced}}",
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="common_json_repair_2200",
    validator_name="original_task_dto",
    industry_mode="none",
)

SPECS: dict[tuple[str, str], PromptSpec] = {
    ("parse.overview.extract", "v1"): OVERVIEW_EXTRACT_V1,
    ("parse.overview.extract", "v2"): OVERVIEW_EXTRACT_V2,
    ("parse.overview.facts", "v1"): OVERVIEW_FACTS_V1,
    ("parse.overview.summary", "v1"): OVERVIEW_SUMMARY_FROM_FACTS_V1,
    ("parse.overview.chunk", "v1"): OVERVIEW_CHUNK_V1,
    ("parse.overview.merge", "v1"): OVERVIEW_MERGE_V1,
    ("parse.overview.merge", "v2"): OVERVIEW_MERGE_V2,
    ("parse.score.extract", "v1"): SCORE_EXTRACT_V1,
    ("parse.score.extract", "v2"): SCORE_EXTRACT_V2,
    ("parse.tech_dir.extract", "v1"): TECH_DIR_EXTRACT_V1,
    ("parse.tech_dir.extract", "v2"): TECH_DIR_EXTRACT_V2,
    ("parse.toc.format", "v1"): TOC_FORMAT_V1,
    ("parse.toc.format", "v2"): TOC_FORMAT_V2,
    ("common.json.syntax_repair", "v1"): JSON_SYNTAX_REPAIR_V1,
}

CURRENT: dict[str, str] = {
    "parse.overview.extract": "v2",
    "parse.overview.facts": "v1",
    "parse.overview.summary": "v1",
    "parse.overview.chunk": "v1",
    "parse.overview.merge": "v2",
    "parse.score.extract": "v2",
    "parse.tech_dir.extract": "v2",
    "parse.toc.format": "v2",
    "common.json.syntax_repair": "v1",
}


def _render_overview_system(spec: PromptSpec, *, biz_type: str | None) -> tuple[str, str | None, str | None]:
    """注入 overview_focus；返回 (system, profile_version, profile_label)。"""
    focus = _overview_focus_text(biz_type)
    system = _fill(spec.system_template, overview_focus=focus)
    profile = get_industry_profile(biz_type)
    version = profile.version if profile else None
    label = industry_profile_label(biz_type)
    return system, version, label


def render_overview_extract(
    *,
    tender_excerpt: str,
    source_metadata: str = "",
    biz_type: str | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = OVERVIEW_EXTRACT_V2
    system, profile_version, profile_label = _render_overview_system(spec, biz_type=biz_type)
    user = _fill(
        spec.user_template,
        source_metadata_fenced=fence_untrusted(source_metadata or "（无）", name="source_metadata"),
        tender_excerpt_fenced=fence_untrusted(tender_excerpt, name="tender_excerpt"),
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        max_tokens=max_tokens,
        industry_profile_version=profile_version,
        industry_profile_label=profile_label,
    )


def render_overview_facts(
    *,
    tender_excerpt: str,
    source_metadata: str = "",
    biz_type: str | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = OVERVIEW_FACTS_V1
    system, profile_version, profile_label = _render_overview_system(spec, biz_type=biz_type)
    user = _fill(
        spec.user_template,
        source_metadata_fenced=fence_untrusted(source_metadata or "（无）", name="source_metadata"),
        tender_excerpt_fenced=fence_untrusted(tender_excerpt, name="tender_excerpt"),
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        max_tokens=max_tokens,
        industry_profile_version=profile_version,
        industry_profile_label=profile_label,
    )


def render_overview_summary_from_facts(
    *,
    facts_json: str,
    source_metadata: str = "",
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = OVERVIEW_SUMMARY_FROM_FACTS_V1
    user = _fill(
        spec.user_template,
        source_metadata_fenced=fence_untrusted(source_metadata or "（无）", name="source_metadata"),
        facts_json_fenced=fence_untrusted(facts_json, name="facts_json"),
    )
    return build_rendered_prompt(
        spec,
        system_content=spec.system_template,
        user_content=user,
        max_tokens=max_tokens,
    )


def render_overview_chunk(
    *,
    tender_chunk: str,
    chunk_index: int,
    chunk_total: int,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = OVERVIEW_CHUNK_V1
    user = _fill(
        spec.user_template,
        chunk_index=str(chunk_index),
        chunk_total=str(chunk_total),
        tender_chunk_fenced=fence_untrusted(tender_chunk, name="tender_chunk"),
    )
    return build_rendered_prompt(
        spec,
        system_content=spec.system_template,
        user_content=user,
        max_tokens=max_tokens,
    )


def render_overview_merge(
    *,
    chunk_results: str,
    source_metadata: str = "",
    biz_type: str | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = OVERVIEW_MERGE_V2
    system, profile_version, profile_label = _render_overview_system(spec, biz_type=biz_type)
    user = _fill(
        spec.user_template,
        source_metadata_fenced=fence_untrusted(source_metadata or "（无）", name="source_metadata"),
        chunk_results_fenced=fence_untrusted(chunk_results, name="chunk_results"),
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        max_tokens=max_tokens,
        industry_profile_version=profile_version,
        industry_profile_label=profile_label,
    )


def render_score_extract(
    *,
    score_excerpt: str,
    chunk_index: int,
    chunk_total: int,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = SCORE_EXTRACT_V2
    user = _fill(
        spec.user_template,
        chunk_index=str(chunk_index),
        chunk_total=str(chunk_total),
        score_excerpt_fenced=fence_untrusted(score_excerpt, name="score_excerpt"),
    )
    return build_rendered_prompt(
        spec,
        system_content=spec.system_template,
        user_content=user,
        max_tokens=max_tokens,
    )


def render_tech_dir_extract(
    *,
    tech_dir_excerpt: str,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = TECH_DIR_EXTRACT_V2
    user = _fill(
        spec.user_template,
        tech_dir_excerpt_fenced=fence_untrusted(tech_dir_excerpt, name="tech_dir_excerpt"),
    )
    return build_rendered_prompt(
        spec,
        system_content=spec.system_template,
        user_content=user,
        max_tokens=max_tokens,
    )


def render_toc_format(
    *,
    toc_text: str,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    spec = TOC_FORMAT_V2
    user = _fill(
        spec.user_template,
        toc_text_fenced=fence_untrusted(toc_text, name="toc_text"),
    )
    return build_rendered_prompt(
        spec,
        system_content=spec.system_template,
        user_content=user,
        max_tokens=max_tokens,
    )


def render_json_syntax_repair(
    *,
    invalid_output: str,
    output_schema: str,
    validation_errors: str,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    """单次 JSON 语法/形状修复（每个逻辑操作最多一次）。"""
    spec = JSON_SYNTAX_REPAIR_V1
    system = _fill(
        spec.system_template,
        output_schema=output_schema,
        validation_errors=validation_errors,
    )
    user = _fill(
        spec.user_template,
        invalid_output_fenced=fence_untrusted(invalid_output, name="invalid_output"),
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        max_tokens=max_tokens,
    )


def score_max_tokens_for_excerpt(excerpt: str) -> int:
    """按摘录长度在 2000–6000 间选择评分窗预算。"""
    n = len(excerpt or "")
    if n < 4000:
        return 2000
    if n < 12000:
        return 4000
    return 6000


def compact_schema_for_repair(model_name: str) -> str:
    """修复器用的精简 Schema 名提示（避免把整份 JSON Schema 塞进 prompt）。"""
    return json.dumps({"dto": model_name, "root": "object"}, ensure_ascii=False)
