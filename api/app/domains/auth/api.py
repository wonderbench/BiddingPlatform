"""鉴权 HTTP 接口。"""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.core.response import ApiResponse, success
from app.core.uploads import stage_upload
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.auth.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    RegisterRequest,
    TokenData,
    UserPublic,
    UserUpdateRequest,
    WorkSummaryResponse,
)
from app.domains.auth.service import _AVATAR_MAX_BYTES, AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=ApiResponse[UserPublic])
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    data = AuthService(db).register(payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/login", response_model=ApiResponse[TokenData])
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    ip = request.client.host if request.client else None
    data = AuthService(db).login(payload, ip=ip)
    return success(data=data.model_dump())


@router.get("/me", response_model=ApiResponse[UserPublic])
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = AuthService(db).get_me(user)
    return success(data=data.model_dump(mode="json"))


@router.patch("/me", response_model=ApiResponse[UserPublic])
def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuthService(db).update_me(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/me/password", response_model=ApiResponse[TokenData])
def change_password(
    payload: PasswordChangeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuthService(db).change_password(user, payload)
    return success(data=data.model_dump())


@router.get("/me/work-summary", response_model=ApiResponse[WorkSummaryResponse])
def work_summary(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuthService(db).work_summary(user)
    return success(data=data.model_dump(mode="json"))


@router.post("/me/avatar", response_model=ApiResponse[UserPublic])
async def upload_avatar(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "avatar"
    staged = None
    try:
        staged = await stage_upload(
            file,
            Path(get_settings().FILES_ROOT),
            max_bytes=_AVATAR_MAX_BYTES,
            too_large=lambda: ValueError("头像文件不能超过 2MB"),
            suffix=Path(filename).suffix.lower(),
        )
        data = AuthService(db).upload_avatar(
            user,
            filename=filename,
            content_type=file.content_type,
            staged=staged,
        )
    except ValueError as exc:
        raise AppError(message=str(exc), code=40022, http_status=400) from exc
    finally:
        if staged is not None:
            staged.discard()
    return success(data=data.model_dump(mode="json"))
