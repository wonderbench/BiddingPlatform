"""鉴权 HTTP 接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.auth.schemas import LoginRequest, RegisterRequest, UserUpdateRequest
from app.domains.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register")
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    data = AuthService(db).register(payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    data = AuthService(db).login(payload)
    return success(data=data.model_dump())


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = AuthService(db).get_me(user)
    return success(data=data.model_dump(mode="json"))


@router.patch("/me")
def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = AuthService(db).update_me(user, payload)
    return success(data=data.model_dump(mode="json"))
