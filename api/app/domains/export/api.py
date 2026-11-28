"""导出 HTTP。"""

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.export.enums import DownloadFormat
from app.domains.export.schemas import (
    ExportListPublic,
    ExportPrefsPublic,
    ExportPreflightPublic,
    ExportPublic,
    ExportPrefsUpdateRequest,
    ExportStartRequest,
    ExportStartResponse,
)
from app.domains.export.service import ExportService

router = APIRouter(tags=["export"])

_DOWNLOAD_RESPONSES = {
    200: {
        "description": "下载文件",
        "content": {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {},
            "text/markdown": {},
        },
    }
}


def _download_response(payload: tuple[bytes, str, str]) -> Response:
    content, media_type, content_disposition = payload
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": content_disposition},
    )


@router.get(
    "/projects/{project_id}/outline/download",
    response_class=Response,
    responses=_DOWNLOAD_RESPONSES,
)
def download_outline(
    project_id: str,
    format: DownloadFormat = DownloadFormat.DOCX,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    return _download_response(ExportService(db).download_outline(user, project_id, format))


@router.get(
    "/projects/{project_id}/chapters/{chapter_id}/download",
    response_class=Response,
    responses=_DOWNLOAD_RESPONSES,
)
def download_chapter(
    project_id: str,
    chapter_id: str,
    format: DownloadFormat = DownloadFormat.DOCX,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    return _download_response(
        ExportService(db).download_chapter(user, project_id, chapter_id, format)
    )


@router.post("/projects/{project_id}/export", response_model=ApiResponse[ExportStartResponse])
def start_project_export(
    project_id: str,
    payload: ExportStartRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).start_export(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/exports", response_model=ApiResponse[ExportListPublic])
def list_project_exports(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).list_exports(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/export/preflight", response_model=ApiResponse[ExportPreflightPublic])
def export_preflight(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).preflight(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/projects/{project_id}/export/prefs", response_model=ApiResponse[ExportPrefsPublic])
def get_export_prefs(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).get_prefs(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/projects/{project_id}/export/prefs", response_model=ApiResponse[ExportPrefsPublic])
def update_export_prefs(
    project_id: str,
    payload: ExportPrefsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).update_prefs(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/exports/{export_id}", response_model=ApiResponse[ExportPublic])
def get_export_status(
    export_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ExportService(db).get_export(user, export_id)
    return success(data=data.model_dump(mode="json"))


@router.get(
    "/exports/{export_id}/download",
    response_class=Response,
    responses={
        200: {"description": "下载导出文件", "content": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document": {}}}
    },
)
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
