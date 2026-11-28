"""企业信息 HTTP。"""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.core.uploads import stage_upload
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.enterprise.schemas import (
    EnterpriseAssetPublic,
    EnterpriseProfilePublic,
    EnterpriseProfileUpdateRequest,
)
from app.domains.enterprise.errors import EnterpriseUploadError
from app.domains.enterprise.service import MAX_ASSET_BYTES, EnterpriseService

router = APIRouter(prefix="/enterprise", tags=["enterprise"])


@router.get("/profile", response_model=ApiResponse[EnterpriseProfilePublic])
def get_enterprise_profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = EnterpriseService(db).get_profile(user)
    return success(data=data.model_dump(mode="json"))


@router.put("/profile", response_model=ApiResponse[EnterpriseProfilePublic])
def put_enterprise_profile(
    payload: EnterpriseProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = EnterpriseService(db).put_profile(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/profile/assets", response_model=ApiResponse[EnterpriseAssetPublic])
async def upload_enterprise_asset(
    file: UploadFile = File(...),
    field: str = Form(default="logo"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "image.png"
    staged = await stage_upload(
        file,
        Path(get_settings().FILES_ROOT),
        max_bytes=MAX_ASSET_BYTES,
        too_large=lambda: EnterpriseUploadError("单文件最大 10MB"),
        suffix=Path(filename).suffix.lower(),
    )
    try:
        data = EnterpriseService(db).upload_asset(
            user,
            field=field,
            filename=filename,
            staged=staged,
        )
    finally:
        staged.discard()
    return success(data=data.model_dump(mode="json"))


@router.get(
    "/assets/file",
    response_class=Response,
    responses={
        200: {"description": "下载企业资料附件", "content": {"application/octet-stream": {}}}
    },
)
def download_enterprise_asset(
    path: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from fastapi.responses import FileResponse

    abs_path, filename, media_type = EnterpriseService(db).resolve_asset_file(user, path)
    return FileResponse(abs_path, media_type=media_type, filename=filename)
