"""标书审核异步 Job 处理器。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.admin.logging import record_usage
from app.domains.audit.enums import AuditFindingSeverity, AuditProjectStatus
from app.domains.audit.models import AuditFinding, AuditProject
from app.domains.audit.report_docx import build_audit_report_docx, save_audit_report_docx
from app.domains.audit.repository import AuditRepository
from app.domains.audit.service import AuditService
from app.domains.audit.text_extract import read_stored_text, truncate_for_llm
from app.domains.auth.models import User
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import gateway as llm_gateway
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_json_array, extract_json_object

logger = logging.getLogger(__name__)


class AuditJobError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _assert_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        raise AuditJobError(exc.message) from exc


def _default_model_ref(db: Session, user_id: str) -> str | None:
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    if defaults is None:
        return None
    ref = defaults.write_model_ref or defaults.plan_model_ref
    return ref


def _resolve_llm(db: Session, user_id: str, model_ref_override: str | None):
    try:
        return resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=_default_model_ref(db, user_id),
        )
    except LlmError:
        return None


def _normalize_framework(data: dict, *, source: str, tender_hint: str) -> dict:
    groups_out: list[dict] = []
    for key, title in (
        ("reject", "废标风险条款"),
        ("response", "资格与响应完整性"),
        ("blind", "暗标与格式规范"),
    ):
        raw_group = None
        for g in data.get("groups") or []:
            if isinstance(g, dict) and g.get("key") == key:
                raw_group = g
                break
        items_in = []
        if raw_group:
            items_in = raw_group.get("items") or []
        items_norm: list[dict] = []
        for it in items_in:
            if isinstance(it, str):
                items_norm.append(
                    {
                        "title": it,
                        "severity_hint": "medium",
                        "rule_text": it,
                    }
                )
            elif isinstance(it, dict):
                items_norm.append(
                    {
                        "title": str(it.get("title") or "未命名条款"),
                        "severity_hint": str(it.get("severity_hint") or "medium"),
                        "rule_text": str(it.get("rule_text") or it.get("title") or ""),
                    }
                )
        groups_out.append(
            {
                "key": key,
                "title": str(raw_group.get("title") if raw_group else title),
                "count": len(items_norm),
                "items": items_norm,
            }
        )
    return {
        "source": source,
        "tender_hint": tender_hint,
        "groups": groups_out,
    }


def handle_audit_extract_framework(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    payload = json.loads(job.payload_json or "{}")
    project_id = payload.get("project_id")
    user_id = job.user_id
    if not project_id or not user_id:
        raise AuditJobError("Job 缺少 project_id 或 user_id")

    row = db.get(AuditProject, project_id)
    if row is None:
        raise AuditJobError("质检项目不存在")

    files_root = Path(get_settings().FILES_ROOT)
    tender_name = row.tender_name or "招标文件"
    text = read_stored_text(files_root, row.tender_text_path)
    if not text.strip() and row.tender_path:
        tender_file = files_root / row.tender_path
        from app.domains.audit.text_extract import extract_plain_text

        text = extract_plain_text(tender_file, tender_name)

    excerpt = truncate_for_llm(text)
    framework: dict
    framework_source = "heuristic"

    resolved = _resolve_llm(db, user_id, payload.get("model_ref"))
    if resolved is not None:
        messages = [
            ChatMessage(
                role="system",
                content=(
                    "你是招投标合规顾问。根据招标文件摘录，输出 JSON 检查框架，"
                    "结构为 {\"groups\":[{\"key\":\"reject|response|blind\",\"title\":\"...\","
                    "\"items\":[{\"title\":\"...\",\"severity_hint\":\"high|medium|low\","
                    "\"rule_text\":\"...\"}]}]}。只输出 JSON，不要编造与原文无关的硬性数值。"
                ),
            ),
            ChatMessage(
                role="user",
                content=f"招标文件名：{tender_name}\n\n摘录：\n{excerpt}",
            ),
        ]
        try:
            llm_out = llm_gateway.chat(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                max_tokens=4000,
                timeout_sec=90.0,
            )
            parsed = extract_json_object(llm_out.content, kind="质检检查框架")
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=None,
                job_id=job.id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="audit_extract_framework",
                prompt_tokens=llm_out.usage.prompt_tokens,
                completion_tokens=llm_out.usage.completion_tokens,
                total_tokens=llm_out.usage.total_tokens,
                status="succeeded",
            )
            if parsed.get("groups"):
                framework = _normalize_framework(parsed, source="llm", tender_hint=tender_name)
                framework_source = "llm"
            else:
                framework = AuditService.build_heuristic_framework(tender_name)
                framework_source = "heuristic"
        except LlmError as exc:
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=None,
                job_id=job.id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="audit_extract_framework",
                status="failed",
                error_code="llm_error",
            )
            logger.warning("audit extract llm failed: %s", exc.message)
            framework = AuditService.build_heuristic_framework(tender_name)
            framework_source = "heuristic"
    else:
        framework = AuditService.build_heuristic_framework(tender_name)
        framework_source = "heuristic"

    _assert_publish(db, job, claim)
    row.framework_json = json.dumps(framework, ensure_ascii=False)
    row.framework_source = framework_source
    row.framework_confirmed_at = None
    row.status = AuditProjectStatus.READY_CHECK.value
    row.step = 2
    db.commit()

    return {
        "project_id": project_id,
        "framework_source": framework_source,
    }


def handle_audit_content_qc(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    payload = json.loads(job.payload_json or "{}")
    project_id = payload.get("project_id")
    user_id = job.user_id
    if not project_id or not user_id:
        raise AuditJobError("Job 缺少 project_id 或 user_id")

    row = db.get(AuditProject, project_id)
    if row is None:
        raise AuditJobError("质检项目不存在")

    files_root = Path(get_settings().FILES_ROOT)
    check_types = AuditService.parse_check_types(row.check_types_json)
    framework = AuditService.load_json_dict(row.framework_json) or {}
    bid_name = row.bid_name or "投标文件"
    bid_text = read_stored_text(files_root, row.bid_text_path)
    if not bid_text.strip() and row.bid_path:
        from app.domains.audit.text_extract import extract_plain_text

        bid_text = extract_plain_text(files_root / row.bid_path, bid_name)

    findings: list[AuditFinding] = []
    used_llm = False
    resolved = _resolve_llm(db, user_id, payload.get("model_ref"))

    if resolved is not None and "content" in check_types:
        framework_snippet = json.dumps(framework, ensure_ascii=False)[:8000]
        bid_excerpt = truncate_for_llm(bid_text)
        messages = [
            ChatMessage(
                role="system",
                content=(
                    "你是投标文件质检专家。对照检查框架审阅投标摘录，输出 JSON 数组，"
                    "每项字段：severity(high|medium|low)、category(reject|response|blind|format|seal)、"
                    "title、detail、suggestion、可选 chapter_title（对应投标稿中最近章节标题）。"
                    "只输出 JSON 数组。"
                ),
            ),
            ChatMessage(
                role="user",
                content=(
                    f"检查框架：\n{framework_snippet}\n\n"
                    f"投标摘录（{bid_name}）：\n{bid_excerpt}"
                ),
            ),
        ]
        try:
            llm_out = llm_gateway.chat(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                max_tokens=6000,
                timeout_sec=120.0,
            )
            parsed = extract_json_array(llm_out.content, kind="质检问题列表")
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=None,
                job_id=job.id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="audit_content_qc",
                prompt_tokens=llm_out.usage.prompt_tokens,
                completion_tokens=llm_out.usage.completion_tokens,
                total_tokens=llm_out.usage.total_tokens,
                status="succeeded",
            )
            if parsed:
                used_llm = True
                for item in parsed:
                    raw_chapter = item.get("chapter_title")
                    chapter_title = (
                        str(raw_chapter).strip()[:512] if raw_chapter else None
                    ) or None
                    if not chapter_title and bid_text:
                        # 无显式章节时：用 detail 片段在投标稿中定位 ATX 归属
                        detail_s = str(item.get("detail") or "")
                        for n in (24, 16, 10):
                            if len(detail_s) < n:
                                continue
                            hit = bid_text.find(detail_s[:n])
                            if hit >= 0:
                                chapter_title = AuditService._nearest_atx_heading_title(
                                    bid_text, hit
                                )
                                break
                    findings.append(
                        AuditService.new_finding(
                            project_id,
                            str(item.get("severity") or AuditFindingSeverity.MEDIUM.value),
                            str(item.get("category") or "response"),
                            str(item.get("title") or "未命名问题"),
                            str(item.get("detail") or ""),
                            str(item.get("suggestion") or ""),
                            chapter_title=chapter_title,
                        )
                    )
        except LlmError as exc:
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=None,
                job_id=job.id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="audit_content_qc",
                status="failed",
                error_code="llm_error",
            )
            logger.warning("audit qc llm failed: %s", exc.message)

    if not findings:
        svc = AuditService(db)
        findings = svc.scan_bid_heuristic(row, check_types)

    if "seal" in check_types and not any(f.category == "seal" for f in findings):
        findings.append(
            AuditService.new_finding(
                project_id,
                AuditFindingSeverity.LOW.value,
                "seal",
                "签章齐全性待人工复核",
                "签章质检通道尚未接入多模态识别，本项为占位提示。",
                "逐页核对投标函、授权书、报价表等关键页公章与法人章。",
            )
            )

    _assert_publish(db, job, claim)
    repo = AuditRepository(db)
    repo.replace_findings(project_id, findings)

    by_severity = {"high": 0, "medium": 0, "low": 0}
    for f in findings:
        sev = f.severity if f.severity in by_severity else "medium"
        by_severity[sev] = by_severity.get(sev, 0) + 1

    summary = {
        "conclusion": AuditService.conclusion_text(by_severity),
        "by_severity": by_severity,
        "check_types": check_types,
        "qc_source": "llm" if used_llm else "heuristic",
    }
    row.report_summary_json = json.dumps(summary, ensure_ascii=False)
    row.risk_count = len(findings)
    row.status = AuditProjectStatus.DONE.value
    row.step = 3

    report_rel = f"audit/{row.user_id}/{project_id}/report_{uuid4().hex[:8]}.docx"
    doc = build_audit_report_docx(
        project_name=row.name,
        conclusion=summary["conclusion"],
        findings=[
            {
                "severity": f.severity,
                "category": f.category,
                "title": f.title,
                "detail": f.detail,
                "suggestion": f.suggestion,
            }
            for f in findings
        ],
    )
    save_audit_report_docx(doc, files_root, report_rel)
    row.report_docx_path = report_rel

    db.commit()

    return {
        "project_id": project_id,
        "risk_count": len(findings),
        "qc_source": summary["qc_source"],
    }
