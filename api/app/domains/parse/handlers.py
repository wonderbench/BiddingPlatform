"""解析 Job 处理器（供 Worker 同步调用）。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.domains.jobs.models import Job
from app.domains.parse.enums import ParseStatus
from app.domains.parse.models import ParseResult
from app.domains.parse.service import upsert_parse_result
from app.domains.parse.structure import extract_structure_from_markdown
from app.domains.parse.score_extract import enrich_structure_with_llm_scores
from app.domains.parse.score_items import normalize_score_items
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.sources.models import SourceFile
from app.integrations.mineru import MineruError, parse_document_to_markdown

logger = logging.getLogger(__name__)


class ParseJobError(Exception):
    """可转为 Job FAILED 的业务错误。"""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def handle_parse_markdown(db: Session, job: Job) -> dict:
    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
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
    structure = extract_structure_from_markdown(text, source.original_name)
    structure = enrich_structure_with_llm_scores(
        db,
        user_id=job.user_id,
        markdown_text=text,
        structure=structure,
        job_id=job.id,
        project_id=project_id,
        quality_tier=quality_tier,
    )

    # MD 路径直接复用已上传文件作为 markdown_path
    upsert_parse_result(
        db,
        project_id,
        overview=structure["overview"],
        scores=structure["scores"],
        veto=structure["veto"],
        quality=structure["quality"],
        boq=structure.get("boq"),
        markdown_path=source.path,
        parse_status=ParseStatus.SUCCEEDED.value,
    )
    return {
        "project_id": project_id,
        "markdown_path": source.path,
        "section_count": structure["quality"].get("section_count", 0),
    }


def handle_extract_structure(db: Session, job: Job) -> dict:
    """对已落盘 Markdown 仅重抽结构（toc/clauses/boq）。

    默认 light + 保留已有 scores/veto，不调 MinerU / DeepSeek。
    """
    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    markdown_path = payload.get("markdown_path")
    quality_tier = payload.get("quality_tier") or "light"
    preserve_scores = payload.get("preserve_scores", True)
    if not markdown_path:
        raise ParseJobError("Job payload 缺少 markdown_path")

    files_root = Path(get_settings().FILES_ROOT)
    abs_path = files_root / markdown_path
    if not abs_path.is_file():
        raise ParseJobError(f"Markdown 文件缺失: {markdown_path}")

    text = abs_path.read_text(encoding="utf-8", errors="replace")
    structure = extract_structure_from_markdown(text, abs_path.name)
    existing = db.get(ParseResult, project_id)

    if preserve_scores and existing is not None:
        try:
            scores = json.loads(existing.scores_json or "[]")
        except json.JSONDecodeError:
            scores = []
        try:
            veto = json.loads(existing.veto_json or "[]")
        except json.JSONDecodeError:
            veto = []
        structure["scores"] = normalize_score_items(scores)
        structure["veto"] = normalize_score_items(veto)
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "preserved"
        quality["re_extract"] = True
        quality["quality_tier"] = quality_tier
        structure["quality"] = quality
    else:
        structure = enrich_structure_with_llm_scores(
            db,
            user_id=job.user_id,
            markdown_text=text,
            structure=structure,
            job_id=job.id,
            project_id=project_id,
            quality_tier=quality_tier,
        )
        quality = dict(structure.get("quality") or {})
        quality["re_extract"] = True
        structure["quality"] = quality

    upsert_parse_result(
        db,
        project_id,
        overview=structure["overview"],
        scores=structure["scores"],
        veto=structure["veto"],
        quality=structure["quality"],
        boq=structure.get("boq"),
        markdown_path=markdown_path,
        parse_status=ParseStatus.SUCCEEDED.value,
    )
    return {
        "project_id": project_id,
        "markdown_path": markdown_path,
        "section_count": structure["quality"].get("section_count", 0),
        "boq_chars": structure["quality"].get("boq_chars", 0),
        "score_count": len(structure.get("scores") or []),
    }


def handle_parse_mineru(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")
    if not user_id:
        raise ParseJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
    if not source_file_id:
        raise ParseJobError("Job payload 缺少 source_file_id")

    source = db.get(SourceFile, source_file_id)
    if source is None or source.project_id != project_id:
        raise ParseJobError("源文件不存在或不属于该项目")

    settings = get_settings()
    mineru_row = SettingsAiRepository(db).get_mineru()
    if mineru_row is None or not mineru_row.token_enc:
        raise ParseJobError(
            "未配置 MinerU Token。请到「AI 设置」填写 Token，或改用 Markdown 上传 / 手动补录。"
        )

    try:
        token = decrypt_secret(mineru_row.token_enc, settings.SECRET_KEY)
    except Exception as exc:  # noqa: BLE001 — 解密失败转为可读错误
        raise ParseJobError("MinerU Token 解密失败，请重新保存 Token") from exc

    if not token.strip():
        raise ParseJobError(
            "MinerU Token 为空。请到「AI 设置」配置，或改用 Markdown 上传 / 手动补录。"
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
    md_abs = files_root / md_rel
    md_abs.parent.mkdir(parents=True, exist_ok=True)
    md_abs.write_text(md_text, encoding="utf-8")

    structure = extract_structure_from_markdown(md_text, source.original_name)
    structure["quality"]["source"] = "mineru"
    structure = enrich_structure_with_llm_scores(
        db,
        user_id=user_id,
        markdown_text=md_text,
        structure=structure,
        job_id=job.id,
        project_id=project_id,
        quality_tier=quality_tier,
    )
    upsert_parse_result(
        db,
        project_id,
        overview=structure["overview"],
        scores=structure["scores"],
        veto=structure["veto"],
        quality=structure["quality"],
        boq=structure.get("boq"),
        markdown_path=md_rel,
        parse_status=ParseStatus.SUCCEEDED.value,
    )
    return {"project_id": project_id, "markdown_path": md_rel}
