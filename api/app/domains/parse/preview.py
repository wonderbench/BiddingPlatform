"""解析 Job 中间 preview：按模块发布，供 SSE/轮询渐进展示。

不落正式业务结论；终态仍以 upsert_parse_result + completeness 为准。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.progress import publish_job_progress

# 模块状态（写入 preview.modules.*.status）
# pending | running | done | empty | absent | failed
# absent = 原文未发现（非抽取失败）


def _module(
    status: str,
    *,
    label: str | None = None,
    count: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {"status": status}
    if label:
        row["label"] = label
    if count is not None:
        row["count"] = count
    if note:
        row["note"] = note
    return row


def classify_boq_module(structure: dict[str, Any]) -> dict[str, Any]:
    """清单：有条目为 done；否则标 absent（源文件未包含），不标 failed。"""
    items = structure.get("boq_items") if isinstance(structure.get("boq_items"), list) else []
    boq = structure.get("boq") if isinstance(structure.get("boq"), str) else ""
    n = len(items)
    if n > 0 or (boq and len(boq.strip()) > 40):
        return _module("done", label="工程量清单", count=n or None)
    return _module(
        "absent",
        label="工程量清单",
        count=0,
        note="源文件未包含清单明细，可上传附件或手工补录",
    )


def classify_dark_module(structure: dict[str, Any]) -> dict[str, Any]:
    """暗标：当前未做专项抽取；有正文则 done，否则 absent（原文未明确）。"""
    overview = structure.get("overview") if isinstance(structure.get("overview"), dict) else {}
    dark = str(overview.get("dark_create") or overview.get("dark_requirements") or "").strip()
    if dark:
        return _module("done", label="暗标要求")
    return _module(
        "absent",
        label="暗标要求",
        note="原文未明确暗标要求，待人工确认",
    )


def build_parse_preview(
    structure: dict[str, Any],
    *,
    stage: str,
    running: str | None = None,
) -> dict[str, Any]:
    """从当前 structure 拼装可序列化的 parse_preview。"""
    overview = structure.get("overview") if isinstance(structure.get("overview"), dict) else {}
    scores = structure.get("scores") if isinstance(structure.get("scores"), list) else []
    veto = structure.get("veto") if isinstance(structure.get("veto"), list) else []
    quality = structure.get("quality") if isinstance(structure.get("quality"), dict) else {}

    summary = str(overview.get("summary") or "").strip()
    facts = overview.get("facts") if isinstance(overview.get("facts"), dict) else {}
    fact_count = sum(1 for v in facts.values() if isinstance(v, str) and v.strip())
    tech_dir = overview.get("tech_dir") if isinstance(overview.get("tech_dir"), list) else []
    tech_n = len([x for x in tech_dir if str(x).strip()])

    ov_extract = quality.get("overview_extract")
    if running == "overview":
        ov_mod = _module("running", label="项目概况")
    elif ov_extract == "failed":
        ov_mod = _module("failed", label="项目概况", note="概况整理失败")
    elif summary and (ov_extract in ("llm", "preserved_llm", "preserved_on_score_refresh") or len(summary) >= 80):
        ov_mod = _module("done", label="项目概况", count=fact_count or None)
    elif summary:
        ov_mod = _module("done", label="项目概况")
    elif stage in ("heuristic", "start"):
        ov_mod = _module("pending", label="项目概况")
    else:
        ov_mod = _module("empty", label="项目概况")

    sc_extract = quality.get("score_extract")
    if running == "scores":
        sc_mod = _module("running", label="技术评分项")
    elif sc_extract == "failed":
        sc_mod = _module("failed", label="技术评分项", note="评分抽取失败")
    elif len(scores) > 0:
        sc_mod = _module("done", label="技术评分项", count=len(scores))
    elif sc_extract in ("llm", "llm_empty", "preserved", "table"):
        sc_mod = _module("empty", label="技术评分项", note="未抽到评分项")
    else:
        sc_mod = _module("pending" if stage != "done" else "empty", label="技术评分项")

    td_extract = quality.get("tech_dir_extract")
    if running == "tech_dir":
        td_mod = _module("running", label="技术标目录依据")
    elif tech_n > 0:
        td_mod = _module("done", label="技术标目录依据", count=tech_n)
    elif td_extract in ("llm_empty", "from_scores", "heuristic", "region_no_items"):
        td_mod = _module("empty" if tech_n == 0 else "done", label="技术标目录依据")
    else:
        td_mod = _module("pending" if stage != "done" else "empty", label="技术标目录依据")

    modules = {
        "overview": ov_mod,
        "scores": sc_mod,
        "tech_dir": td_mod,
        "boq": classify_boq_module(structure),
        "dark": classify_dark_module(structure),
    }
    if running and running in modules and modules[running].get("status") != "running":
        modules[running] = {**modules[running], "status": "running"}

    done_n = sum(1 for m in modules.values() if m.get("status") in ("done", "absent", "empty"))
    preview: dict[str, Any] = {
        "kind": "parse_preview",
        "stage": stage,
        "modules": modules,
        "progress": {"done": done_n, "total": len(modules)},
        "veto_count": len(veto),
    }
    # 已完成块带上可展示正文（控制体积）
    if summary:
        preview["overview_summary"] = summary[:4000]
    if facts:
        preview["overview_facts"] = facts
    if scores:
        preview["scores"] = scores[:40]
    if veto:
        preview["veto"] = veto[:40]
    if tech_n:
        preview["tech_dir"] = [str(x) for x in tech_dir if str(x).strip()][:40]
    boq_items = structure.get("boq_items") if isinstance(structure.get("boq_items"), list) else []
    if boq_items:
        preview["boq_items"] = boq_items[:80]
    elif isinstance(structure.get("boq"), str) and structure["boq"].strip():
        preview["boq"] = structure["boq"][:6000]
    return preview


def publish_parse_preview(
    db: Session,
    job: Job,
    structure: dict[str, Any],
    *,
    claim: ExecutionClaim,
    stage: str,
    running: str | None = None,
) -> None:
    """RUNNING 态写入 Job.result_json，前端 onUpdate 合并。"""
    publish_job_progress(
        db,
        job,
        build_parse_preview(structure, stage=stage, running=running),
        claim=claim,
    )
