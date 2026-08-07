"""管理端 HTTP 接口（admin / viewer 只读）。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.admin.service import AdminService
from app.domains.auth.deps import require_roles
from app.domains.auth.models import User

router = APIRouter(prefix="/admin", tags=["admin"])

_admin_or_viewer = require_roles("admin", "viewer")


@router.get("/users")
def list_users(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    items = AdminService(db).list_users()
    return success(data=[i.model_dump(mode="json") for i in items])


@router.get("/usage")
def usage_aggregate(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    user_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
) -> dict:
    data = AdminService(db).usage_aggregate(user_id=user_id, from_ts=from_, to_ts=to)
    return success(data=data.model_dump(mode="json"))


@router.get("/usage/users/{user_id}")
def usage_for_user(
    user_id: str,
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    data = AdminService(db).usage_for_user(user_id, page=page, page_size=page_size)
    return success(data=data.model_dump(mode="json"))


@router.get("/activities")
def list_activities(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    actor_user_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    data = AdminService(db).list_activities(
        actor_user_id=actor_user_id,
        action=action,
        project_id=project_id,
        from_ts=from_,
        to_ts=to,
        page=page,
        page_size=page_size,
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/jobs/summary")
def jobs_summary(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).jobs_summary()
    return success(data=data.model_dump(mode="json"))
