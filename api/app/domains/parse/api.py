"""解析相关 HTTP：上传源文件、启动解析、结果读写。"""

import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.parse.schemas import (
    FormatExistingTocRequest,
    FormatExistingTocResponse,
    ParseConfirmRequest,
    ParseMarkdownPublic,
    ParseReExtractRequest,
    ParseResultPatchRequest,
    ParseResultPublic,
    ParseStartRequest,
    ParseStartResponse,
)
from app.domains.parse.service import ParseService
from app.domains.sources.errors import SourceUploadError
from app.domains.sources.schemas import SourceFilePublic
from app.domains.sources.service import MAX_UPLOAD_BYTES, SourceService

router = APIRouter(prefix="/projects", tags=["parse"])

_UPLOAD_CHUNK_BYTES = 1024 * 1024


@router.get("/{project_id}/sources", response_model=ApiResponse[list[SourceFilePublic]])
def list_sources(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = SourceService(db).list_sources(user, project_id)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/{project_id}/sources", response_model=ApiResponse[SourceFilePublic])
async def upload_source(
    project_id: str,
    kind: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "upload.bin"
    ext = Path(filename).suffix.lower()
    files_root = Path(get_settings().FILES_ROOT)
    tmp_dir = files_root / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    staging_id = uuid4().hex
    tmp_path = tmp_dir / f"upload-{staging_id}{ext}"

    hasher = hashlib.sha256()
    size = 0
    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await file.read(_UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise SourceUploadError("单文件最大 200MB")
                hasher.update(chunk)
                out.write(chunk)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    if size == 0:
        tmp_path.unlink(missing_ok=True)
        raise SourceUploadError("文件内容为空")

    try:
        data = SourceService(db).upload_from_temp_file(
            user,
            project_id,
            kind=kind,
            filename=filename,
            tmp_path=tmp_path,
            size=size,
            sha256=hasher.hexdigest(),
        )
    except Exception:
        # 校验失败或落库前异常时清理暂存，避免攻击者刷盘
        tmp_path.unlink(missing_ok=True)
        raise
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse", response_model=ApiResponse[ParseStartResponse])
def start_parse(
    project_id: str,
    payload: ParseStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).start_parse(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse-result/re-extract", response_model=ApiResponse[ParseStartResponse])
def re_extract_structure(
    project_id: str,
    payload: ParseReExtractRequest = ParseReExtractRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """复用已落盘 MD 重抽目录/清单；quality 档额外整理概况（默认保留评分）。"""
    data = ParseService(db).start_re_extract_structure(
        user,
        project_id,
        quality_tier=payload.quality_tier,
        model_tier=payload.model_tier,
        refresh_scores=payload.refresh_scores,
    )
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse-result/format-existing-toc", response_model=ApiResponse[FormatExistingTocResponse])
def format_existing_toc(
    project_id: str,
    payload: FormatExistingTocRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """粘贴已有目录 → 智能提取覆盖（对齐小晓「提取已有目录」弹层）。"""
    data = ParseService(db).format_existing_toc(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/parse-result", response_model=ApiResponse[ParseResultPublic])
def get_parse_result(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).get_result(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/parse-result/markdown", response_model=ApiResponse[ParseMarkdownPublic])
def get_parse_markdown(
    project_id: str,
    cursor: int = 0,
    max_chars: int = 50_000,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).get_markdown(
        user, project_id, cursor=cursor, max_chars=max_chars
    )
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/parse-result", response_model=ApiResponse[ParseResultPublic])
def patch_parse_result(
    project_id: str,
    payload: ParseResultPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).patch_result(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse-result/confirm", response_model=ApiResponse[ParseResultPublic])
def confirm_parse_result(
    project_id: str,
    payload: ParseConfirmRequest = ParseConfirmRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).confirm_result(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))
