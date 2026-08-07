"""导出 HTTP。"""

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.export.schemas import ExportStartRequest
from app.domains.export.service import ExportService

router = APIRouter(tags=["export"])


@router.post("/projects/{project_id}/export")
def start_project_export(
    project_id: str,
    payload: ExportStartRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    body = payload or ExportStartRequest()
    data = ExportService(db).start_export(user, project_id, blind_mode=body.blind_mode)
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
