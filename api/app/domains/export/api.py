"""导出 HTTP。"""

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.export.schemas import ExportPrefsUpdateRequest, ExportStartRequest
from app.domains.export.service import ExportService

router = APIRouter(tags=["export"])


@router.post("/projects/{project_id}/export")
def start_project_export(
    project_id: str,
    payload: ExportStartRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).start_export(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/exports")
def list_project_exports(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).list_exports(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/export/preflight")
def export_preflight(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).preflight(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/export/prefs")
def get_export_prefs(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).get_prefs(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/projects/{project_id}/export/prefs")
def update_export_prefs(
    project_id: str,
    payload: ExportPrefsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).update_prefs(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/exports/{export_id}")
def get_export_status(
    export_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).get_export(user, export_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    path, filename = ExportService(db).resolve_download_path(user, export_id)
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=filename,
    )
