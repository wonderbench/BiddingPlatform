"""解析相关 HTTP：上传源文件、启动解析、结果读写。"""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.parse.schemas import ParseResultPatchRequest, ParseStartRequest
from app.domains.parse.service import ParseService
from app.domains.sources.service import SourceService

router = APIRouter(prefix="/projects", tags=["parse"])


@router.post("/{project_id}/sources")
async def upload_source(
    project_id: str,
    kind: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read()
    data = SourceService(db).upload(
        user.id,
        project_id,
        kind=kind,
        filename=file.filename or "upload.bin",
        content=content,
    )
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse")
def start_parse(
    project_id: str,
    payload: ParseStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).start_parse(user.id, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/parse-result")
def get_parse_result(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).get_result(user.id, project_id)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/parse-result")
def patch_parse_result(
    project_id: str,
    payload: ParseResultPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).patch_result(user.id, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/parse-result/confirm")
def confirm_parse_result(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ParseService(db).confirm_result(user.id, project_id)
    return success(data=data.model_dump(mode="json"))
