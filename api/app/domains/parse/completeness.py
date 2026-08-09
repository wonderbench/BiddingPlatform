"""解析完成度：Job 可成功，但项目 parse_status 可为 partial。

门禁保持克制：仅在「已尝试抽取却缺关键评分/概况」时标 partial；
清单为空不单独触发（监理等服务类常无 BOQ）。
"""

from __future__ import annotations

from typing import Any

from app.domains.parse.enums import ParseStatus


def apply_parse_completeness(structure: dict[str, Any]) -> str:
    """写入 quality.completeness，返回应落库的 parse_status。"""
    structure = structure  # in-place
    quality = dict(structure.get("quality") or {})
    overview = structure.get("overview") if isinstance(structure.get("overview"), dict) else {}
    scores = structure.get("scores") if isinstance(structure.get("scores"), list) else []

    reasons: list[str] = []
    score_extract = quality.get("score_extract")
    # 已跑评分（表规则/LLM/明确失败）但仍无评分项
    if score_extract in ("llm", "failed", "llm_empty", "table") and len(scores) == 0:
        reasons.append("empty_scores")

    region_chars = quality.get("overview_region_chars")
    summary_source = overview.get("summary_source") if isinstance(overview, dict) else None
    overview_extract = quality.get("overview_extract")
    # 子模块失败不得被摘要成功掩盖（facts 截断 + summary 成功仍写 overview_extract=llm）
    if quality.get("overview_facts_error") or overview_extract == "llm_partial":
        reasons.append("overview_facts_failed")
    if overview_extract == "failed":
        reasons.append("overview_failed")
    elif overview_extract == "facts_only":
        # 事实已保留但正文未成：标 partial，便于人工确认
        reasons.append("overview_summary_failed")
    elif overview_extract in ("rule_facts", "skipped_no_model"):
        # AI 未成功，仅有规则硬事实或未跑模型 → 不得亮绿灯
        reasons.append("overview_ai_incomplete")
    elif (
        isinstance(region_chars, int)
        and region_chars < 800
        and summary_source != "llm"
        and overview_extract
        not in ("skipped_light", "preserved_llm", "preserved_on_score_refresh", "llm_partial")
    ):
        # 概况区域异常偏短且未产出 LLM 摘要（交叉引用误截的典型症状）
        reasons.append("overview_region_thin")

    if quality.get("score_extract") == "preserved_on_fail":
        reasons.append("scores_preserved_on_fail")

    # 表规则已抽评分但否决为空：提示 partial（不阻断确认）
    if (
        quality.get("score_extract") == "table"
        and quality.get("veto_extract") in ("rule_empty", None)
        and not (
            isinstance(structure.get("veto"), list) and structure.get("veto")
        )
    ):
        # 仅当明确记了 rule_empty 时提示；None 兼容旧数据不强加
        if quality.get("veto_extract") == "rule_empty":
            reasons.append("empty_veto")

    if reasons:
        quality["completeness"] = "partial"
        quality["completeness_reasons"] = reasons
        structure["quality"] = quality
        return ParseStatus.PARTIAL.value

    quality["completeness"] = "ok"
    quality.pop("completeness_reasons", None)
    structure["quality"] = quality
    return ParseStatus.SUCCEEDED.value
