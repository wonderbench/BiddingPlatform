"""知识库 Job 处理器：解析正文与关键词摘要 enrichment。"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.audit.text_extract import _docx_plain
from app.domains.jobs.enums import JobType
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, assert_can_publish
from app.domains.jobs.models import Job
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.knowledge import chunking
from app.domains.knowledge.enums import KnowledgeEnrichStatus, KnowledgeStatus
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_and_validate_object
from app.integrations.llm.prompts.knowledge import render_knowledge_enrich
from app.domains.knowledge.llm_schemas import KnowledgeEnrichLlmOutput
from app.integrations.mineru import MineruError, parse_document_to_markdown

logger = logging.getLogger(__name__)


class KnowledgeJobError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _assert_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    try:
        assert_can_publish(db, job, claim_generation=claim.claim_generation)
    except LeaseLostError as exc:
        raise KnowledgeJobError(exc.message) from exc


def _normalize_keywords(raw: Any) -> str | None:
    if raw is None:
        return None
    parts: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            s = str(item).strip()
            if s:
                parts.append(s)
    elif isinstance(raw, str):
        for part in re.split(r"[,，;\s]+", raw):
            s = part.strip()
            if s:
                parts.append(s)
    else:
        return None
    if not parts:
        return None
    joined = " ".join(parts)
    return joined[:512]


def _normalize_summary(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    return text[:512]


def _enqueue_enrich(db: Session, *, user_id: str | None, item_id: str) -> None:
    item = db.get(KnowledgeItem, item_id)
    if item is not None:
        item.enrich_status = KnowledgeEnrichStatus.ENRICHING.value
        db.flush()
    JobService(db).create_job(
        JobCreateInput(
            type=JobType.ENRICH_KNOWLEDGE.value,
            project_id=None,
            user_id=user_id,
            payload={"knowledge_item_id": item_id},
        )
    )


def handle_enrich_knowledge(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    payload = json.loads(job.payload_json or "{}")
    item_id = payload.get("knowledge_item_id")
    if not item_id:
        raise KnowledgeJobError("Job payload 缺少 knowledge_item_id")

    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise KnowledgeJobError("知识库条目不存在")

    files_root = Path(get_settings().FILES_ROOT)
    body = resolve_item_body(files_root, item)
    if not body.strip():
        # 无正文：保留标题索引，不阻断上传路径
        item.enrich_status = KnowledgeEnrichStatus.READY.value
        db.commit()
        return {"knowledge_item_id": item_id, "skipped": True, "reason": "empty_body"}

    user_id = job.user_id or item.user_id
    if not user_id:
        item.enrich_status = KnowledgeEnrichStatus.FAILED.value
        db.commit()
        return {
            "knowledge_item_id": item_id,
            "degraded": True,
            "reason": "missing_user_id",
        }

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = None
    if defaults:
        default_ref = defaults.plan_model_ref or defaults.write_model_ref

    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=None,
            default_ref=default_ref,
        )
    except LlmError as exc:
        logger.warning("enrich_knowledge skip llm resolve item=%s: %s", item_id, exc.message)
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            job_id=job.id,
            operation="enrich_knowledge",
            status="failed",
            error_code="llm_config",
        )
        item.enrich_status = KnowledgeEnrichStatus.FAILED.value
        db.commit()
        return {"knowledge_item_id": item_id, "degraded": True, "reason": exc.message}

    rendered = render_knowledge_enrich(
        knowledge_title=item.title or "",
        knowledge_body=body,
    )
    try:
        llm_out = openai_compat.chat(
            messages=list(rendered.messages),
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
        )
    except LlmError as exc:
        logger.warning("enrich_knowledge llm failed item=%s: %s", item_id, exc.message)
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="enrich_knowledge",
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
        )
        item.enrich_status = KnowledgeEnrichStatus.FAILED.value
        db.commit()
        return {"knowledge_item_id": item_id, "degraded": True, "reason": exc.message}

    if (llm_out.finish_reason or "").strip().lower() == "length":
        db.commit()
        return {
            "knowledge_item_id": item_id,
            "degraded": True,
            "reason": "finish_reason=length",
        }

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="enrich_knowledge",
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(llm_out.content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
    )

    try:
        dto = extract_and_validate_object(
            llm_out.content, model=KnowledgeEnrichLlmOutput, kind="知识摘要"
        )
        keywords = _normalize_keywords(dto.keywords)
        summary = _normalize_summary(dto.summary)
    except LlmError as exc:
        try:
            from app.integrations.llm.json_util import extract_json_object

            data = extract_json_object(llm_out.content, kind="知识摘要")
            keywords = _normalize_keywords(data.get("keywords"))
            summary = _normalize_summary(data.get("summary"))
        except LlmError:
            logger.warning("enrich_knowledge parse json failed item=%s: %s", item_id, exc)
            item.enrich_status = KnowledgeEnrichStatus.FAILED.value
            db.commit()
            return {"knowledge_item_id": item_id, "degraded": True, "reason": "bad_json"}

    if keywords:
        item.keywords = keywords
    if summary:
        item.summary = summary
    item.enrich_status = KnowledgeEnrichStatus.READY.value

    _assert_publish(db, job, claim)
    chunking.index_item_text(db, item, body=body)
    db.commit()

    return {
        "knowledge_item_id": item_id,
        "keywords": item.keywords,
        "summary": item.summary,
        "model_ref": resolved.model_ref,
    }


def handle_parse_knowledge(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    payload = json.loads(job.payload_json or "{}")
    item_id = payload.get("knowledge_item_id")
    if not item_id:
        raise KnowledgeJobError("Job payload 缺少 knowledge_item_id")

    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise KnowledgeJobError("知识库条目不存在")

    user_id = job.user_id or item.user_id
    settings = get_settings()
    files_root = Path(settings.FILES_ROOT)
    abs_path = files_root / item.path
    if not abs_path.is_file():
        item.status = KnowledgeStatus.FAILED.value
        db.commit()
        raise KnowledgeJobError(f"源文件缺失: {item.path}")

    ext = abs_path.suffix.lower()
    md_text = ""

    if ext == ".pdf":
        mineru_row = SettingsAiRepository(db).get_mineru()
        if mineru_row is None or not mineru_row.token_enc:
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError(
                "未配置 MinerU Token。请到「AI 设置」填写 Token，或改用 Markdown/Word 上传。"
            )
        try:
            token = decrypt_secret(mineru_row.token_enc, settings.credential_encryption_key)
        except Exception as exc:  # noqa: BLE001
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError("MinerU Token 解密失败，请重新保存 Token") from exc
        if not token.strip():
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError("MinerU Token 为空。请到「AI 设置」配置。")

        try:
            md_text = parse_document_to_markdown(
                token=token,
                file_path=abs_path,
                model_version=mineru_row.model_version or "pipeline",
            )
        except MineruError as exc:
            actor = db.get(User, user_id) if user_id else None
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                job_id=job.id,
                operation="mineru_parse",
                status="failed",
                error_code="mineru_error",
            )
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError(str(exc)) from exc

        actor = db.get(User, user_id) if user_id else None
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            job_id=job.id,
            operation="mineru_parse",
            status="succeeded",
        )

    elif ext == ".docx":
        try:
            md_text = _docx_plain(abs_path)
        except Exception as exc:  # noqa: BLE001
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError(f"Word 抽取失败: {exc}") from exc
        if not md_text.strip():
            item.status = KnowledgeStatus.FAILED.value
            db.commit()
            raise KnowledgeJobError("Word 文件无可抽取正文")
    else:
        item.status = KnowledgeStatus.FAILED.value
        db.commit()
        raise KnowledgeJobError(f"不支持的解析格式: {ext}")

    owner = item.user_id or user_id or "_anon"
    md_rel = f"knowledge/{owner}/{item.id}_parsed.md"
    md_abs = files_root / md_rel
    md_abs.parent.mkdir(parents=True, exist_ok=True)
    md_abs.write_text(md_text, encoding="utf-8")

    _assert_publish(db, job, claim)
    item.parsed_md_path = md_rel
    item.status = KnowledgeStatus.READY.value
    chunking.index_item_text(db, item, body=md_text)
    db.flush()

    # create_job 会 commit；解析成功后再排队关键词摘要
    _enqueue_enrich(db, user_id=user_id, item_id=item.id)

    return {
        "knowledge_item_id": item_id,
        "parsed_md_path": md_rel,
        "chars": len(md_text),
    }
