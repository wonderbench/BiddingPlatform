"""企业信息 HTTP。"""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.enterprise.schemas import EnterpriseProfileUpdateRequest
from app.domains.enterprise.service import EnterpriseService

router = APIRouter(prefix="/enterprise", tags=["enterprise"])


@router.get("/profile")
def get_enterprise_profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = EnterpriseService(db).get_profile(user)
    return success(data=data.model_dump(mode="json"))


@router.put("/profile")
def put_enterprise_profile(
    payload: EnterpriseProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = EnterpriseService(db).put_profile(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/profile/assets")
async def upload_enterprise_asset(
    file: UploadFile = File(...),
    field: str = Form(default="logo"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read()
    data = EnterpriseService(db).upload_asset(
        user,
        field=field,
        filename=file.filename or "image.png",
        content=content,
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/assets/file")
def download_enterprise_asset(
    path: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from fastapi.responses import FileResponse

    abs_path, filename, media_type = EnterpriseService(db).resolve_asset_file(user, path)
    return FileResponse(abs_path, media_type=media_type, filename=filename)
