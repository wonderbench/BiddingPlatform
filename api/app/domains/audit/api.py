"""标书审核 HTTP。"""

import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import success
from app.core.uploads import stage_upload
from app.domains.audit.schemas import (
    AuditFindingUpdateRequest,
    AuditFrameworkConfirmRequest,
    AuditFrameworkUpdateRequest,
    AuditProjectCreateRequest,
)
from app.domains.audit.errors import AuditUploadError
from app.domains.audit.service import MAX_UPLOAD_BYTES, AuditService
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/projects")
def list_audit_projects(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = AuditService(db).list_projects(user)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/projects")
def create_audit_project(
    payload: AuditProjectCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).create_project(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/projects/from-writing/{project_id}")
def create_audit_from_writing(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).create_from_writing(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}")
def get_audit_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).get_project(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.delete("/projects/{project_id}")
def delete_audit_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    AuditService(db).delete_project(user, project_id)
    return success(data=None)


@router.post("/projects/{project_id}/tender")
async def upload_audit_tender(
    project_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "tender.bin"
    staged = await stage_upload(
        file,
        Path(get_settings().FILES_ROOT),
        max_bytes=MAX_UPLOAD_BYTES,
        too_large=lambda: AuditUploadError("单文件最大 50MB"),
        suffix=Path(filename).suffix.lower(),
    )
    try:
        data = AuditService(db).upload_tender(user, project_id, filename=filename, staged=staged)
    finally:
        staged.discard()
    return success(data=data.model_dump(mode="json"))


@router.post("/projects/{project_id}/bid")
async def upload_audit_bid(
    project_id: str,
    file: UploadFile = File(...),
    check_types: str = Form(default='["content"]'),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "bid.bin"
    staged = await stage_upload(
        file,
        Path(get_settings().FILES_ROOT),
        max_bytes=MAX_UPLOAD_BYTES,
        too_large=lambda: AuditUploadError("单文件最大 50MB"),
        suffix=Path(filename).suffix.lower(),
    )
    try:
        try:
            parsed = json.loads(check_types)
            types_list = parsed if isinstance(parsed, list) else ["content"]
        except json.JSONDecodeError:
            types_list = ["content"]
        data = AuditService(db).upload_bid(
            user,
            project_id,
            filename=filename,
            staged=staged,
            check_types=[str(t) for t in types_list],
        )
    finally:
        staged.discard()
    return success(data=data.model_dump(mode="json"))


@router.post("/projects/{project_id}/framework/confirm")
def confirm_audit_framework(
    project_id: str,
    payload: AuditFrameworkConfirmRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).confirm_framework(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.put("/projects/{project_id}/framework")
def update_audit_framework(
    project_id: str,
    payload: AuditFrameworkUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).update_framework(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/projects/{project_id}/check")
def run_audit_check(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).run_check(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/findings")
def list_audit_findings(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = AuditService(db).list_findings(user, project_id)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.patch("/projects/{project_id}/findings/{finding_id}")
def update_audit_finding(
    project_id: str,
    finding_id: str,
    payload: AuditFindingUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).update_finding(user, project_id, finding_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/report/docx")
def download_audit_report_docx(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    path, filename = AuditService(db).resolve_report_docx(user, project_id)
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=filename,
    )


@router.get("/projects/{project_id}/report")
def get_audit_report(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuditService(db).get_report(user, project_id)
    return success(data=data.model_dump(mode="json"))
