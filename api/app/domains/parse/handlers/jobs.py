"""解析 Job 处理器：Markdown 解析、结构重抽取、MinerU 解析。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.core.files import atomic_publish_text
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.parse.enums import ParseStatus
from app.domains.parse.structure import extract_structure_from_markdown
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.sources.models import SourceFile
from app.integrations.mineru import MineruError, parse_document_to_markdown
from app.domains.parse.handlers.enrich import _enrich_after_heuristic
from app.domains.parse.handlers.postprocess import _publish_parse_result

logger = logging.getLogger(__name__)


class ParseJobError(Exception):
    """可转为 Job FAILED 的业务错误。retryable=False 表示配置缺失等确定性错误，勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _assert_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        db.rollback()
        raise ParseJobError(exc.message) from exc


def handle_parse_markdown(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
    model_ref = payload.get("model_ref")
    if not source_file_id:
        raise ParseJobError("Job payload 缺少 source_file_id")

    source = db.get(SourceFile, source_file_id)
    if source is None or source.project_id != project_id:
        raise ParseJobError("源文件不存在或不属于该项目")

    files_root = Path(get_settings().FILES_ROOT)
    abs_path = files_root / source.path
    if not abs_path.is_file():
        raise ParseJobError(f"源文件缺失: {source.path}")

    text = abs_path.read_text(encoding="utf-8", errors="replace")
    from app.domains.parse.source_set import merge_addendum_markdown

    merged = merge_addendum_markdown(db, project_id, files_root, text, skip_source_id=source.id)
    markdown_path = source.path
    if merged != text:
        # 补遗参与了解析：另存合并稿（带「# 补遗」来源标记）供原文预览、重抽与规划共用；上传原件不动
        markdown_path = f"projects/{project_id}/parse_md_{uuid4().hex[:8]}.md"
        atomic_publish_text(files_root, markdown_path, merged)
    text = merged
    structure = extract_structure_from_markdown(text, source.original_name)
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        markdown_path=markdown_path,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality

    # 无补遗时直接复用已上传文件作为 markdown_path
    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=markdown_path, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": markdown_path,
        "section_count": structure["quality"].get("section_count", 0),
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }


def handle_extract_structure(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """对已落盘 Markdown 仅重抽结构（toc/clauses/boq）。

    默认 light + 保留已有 scores/veto；quality 档额外整理概况。
    """
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    markdown_path = payload.get("markdown_path")
    quality_tier = payload.get("quality_tier") or "light"
    preserve_scores = payload.get("preserve_scores", True)
    refresh_scores = bool(payload.get("refresh_scores"))
    model_ref = payload.get("model_ref")
    if not markdown_path:
        raise ParseJobError("Job payload 缺少 markdown_path")

    files_root = Path(get_settings().FILES_ROOT)
    abs_path = files_root / markdown_path
    if not abs_path.is_file():
        raise ParseJobError(f"Markdown 文件缺失: {markdown_path}")

    text = abs_path.read_text(encoding="utf-8", errors="replace")
    structure = extract_structure_from_markdown(text, abs_path.name)
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        preserve_scores=preserve_scores,
        refresh_scores=refresh_scores,
        markdown_path=markdown_path,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality

    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=markdown_path, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": markdown_path,
        "section_count": structure["quality"].get("section_count", 0),
        "boq_chars": structure["quality"].get("boq_chars", 0),
        "score_count": len(structure.get("scores") or []),
        "title": (structure.get("overview") or {}).get("title"),
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }


def handle_parse_mineru(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")
    if not user_id:
        raise ParseJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
    model_ref = payload.get("model_ref")
    if not source_file_id:
        raise ParseJobError("Job payload 缺少 source_file_id")

    source = db.get(SourceFile, source_file_id)
    if source is None or source.project_id != project_id:
        raise ParseJobError("源文件不存在或不属于该项目")

    settings = get_settings()
    mineru_row = SettingsAiRepository(db).get_mineru()
    if mineru_row is None or not mineru_row.token_enc:
        raise ParseJobError(
            "未配置 MinerU Token。请到「AI 设置」填写 Token，或改用 Markdown 上传 / 手动补录。",
            retryable=False,
        )

    try:
        token = decrypt_secret(mineru_row.token_enc, settings.credential_encryption_key)
    except Exception as exc:  # noqa: BLE001 — 解密失败转为可读错误
        raise ParseJobError("MinerU Token 解密失败，请重新保存 Token", retryable=False) from exc

    if not token.strip():
        raise ParseJobError(
            "MinerU Token 为空。请到「AI 设置」配置，或改用 Markdown 上传 / 手动补录。",
            retryable=False,
        )

    files_root = Path(settings.FILES_ROOT)
    abs_path = files_root / source.path
    if not abs_path.is_file():
        raise ParseJobError(f"源文件缺失: {source.path}")

    try:
        md_text = parse_document_to_markdown(
            token=token,
            file_path=abs_path,
            model_version=mineru_row.model_version or "pipeline",
        )
    except MineruError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            operation="mineru_parse",
            status="failed",
            error_code="mineru_error",
        )
        # 标记项目失败，便于前端展示兜底入口
        from app.domains.projects.models import Project

        project = db.get(Project, project_id)
        if project is not None:
            project.parse_status = ParseStatus.FAILED.value
            db.commit()
        raise ParseJobError(str(exc)) from exc

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        operation="mineru_parse",
        status="succeeded",
    )

    md_rel = f"projects/{project_id}/parse_mineru_{uuid4().hex[:8]}.md"
    atomic_publish_text(files_root, md_rel, md_text)
    from app.domains.parse.source_set import merge_addendum_markdown

    md_text = merge_addendum_markdown(db, project_id, files_root, md_text)
    atomic_publish_text(files_root, md_rel, md_text)

    structure = extract_structure_from_markdown(md_text, source.original_name)
    structure["quality"]["source"] = "mineru"
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=md_text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        markdown_path=md_rel,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality
    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=md_rel, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": md_rel,
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }
