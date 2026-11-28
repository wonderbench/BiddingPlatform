"""管理端 HTTP 接口（admin / viewer 只读）。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.response import ApiResponse, success
from app.domains.admin.schemas import (
    ActivityLogListResponse,
    AdminJobItem,
    AdminJobListResponse,
    AdminResetPasswordRequest,
    AdminUserCreateRequest,
    AdminUserItem,
    AdminUserUpdateRequest,
    JobSummaryResponse,
    StorageIntegrityPublic,
    UsageAggregateResponse,
    UsageLogListResponse,
)
from app.domains.admin.service import AdminService
from app.domains.auth.deps import require_roles
from app.domains.auth.models import User

router = APIRouter(prefix="/admin", tags=["admin"])

_admin_or_viewer = require_roles("admin", "viewer")
_admin_only = require_roles("admin")


@router.get("/users", response_model=ApiResponse[list[AdminUserItem]])
def list_users(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    items = AdminService(db).list_users()
    return success(data=[i.model_dump(mode="json") for i in items])


@router.post("/users", response_model=ApiResponse[AdminUserItem])
def create_user(
    payload: AdminUserCreateRequest,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    try:
        data = AdminService(db).create_user(user, payload)
    except ValueError as exc:
        raise AppError(message=str(exc), code=40020, http_status=400) from exc
    return success(data=data.model_dump(mode="json"))


@router.patch("/users/{user_id}", response_model=ApiResponse[AdminUserItem])
def update_user(
    user_id: str,
    payload: AdminUserUpdateRequest,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    try:
        data = AdminService(db).update_user(user, user_id, payload)
    except ValueError as exc:
        raise AppError(message=str(exc), code=40020, http_status=400) from exc
    return success(data=data.model_dump(mode="json"))


@router.post("/users/{user_id}/reset-password", response_model=ApiResponse[AdminUserItem])
def reset_password(
    user_id: str,
    payload: AdminResetPasswordRequest,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).reset_password(user, user_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/users/{user_id}/revoke-sessions", response_model=ApiResponse[AdminUserItem])
def revoke_sessions(
    user_id: str,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).revoke_sessions(user, user_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/usage", response_model=ApiResponse[UsageAggregateResponse])
def usage_aggregate(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    user_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
) -> dict:
    data = AdminService(db).usage_aggregate(user_id=user_id, from_ts=from_, to_ts=to)
    return success(data=data.model_dump(mode="json"))


@router.get("/usage/users/{user_id}", response_model=ApiResponse[UsageLogListResponse])
def usage_for_user(
    user_id: str,
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    data = AdminService(db).usage_for_user(user_id, page=page, page_size=page_size)
    return success(data=data.model_dump(mode="json"))


@router.get("/activities", response_model=ApiResponse[ActivityLogListResponse])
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


@router.get("/jobs/summary", response_model=ApiResponse[JobSummaryResponse])
def jobs_summary(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).jobs_summary()
    return success(data=data.model_dump(mode="json"))


@router.get("/jobs", response_model=ApiResponse[AdminJobListResponse])
def list_jobs(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    status: str | None = Query(default=None),
    type: str | None = Query(default=None, alias="type"),
    project_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    data = AdminService(db).list_jobs(
        status=status,
        job_type=type,
        project_id=project_id,
        user_id=user_id,
        page=page,
        page_size=page_size,
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/jobs/{job_id}", response_model=ApiResponse[AdminJobItem])
def get_job(
    job_id: str,
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).get_job(job_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/jobs/{job_id}/cancel", response_model=ApiResponse[AdminJobItem])
def cancel_job(
    job_id: str,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).cancel_job(user, job_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/jobs/{job_id}/retry", response_model=ApiResponse[AdminJobItem])
def retry_job(
    job_id: str,
    user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    data = AdminService(db).retry_job(user, job_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/storage-integrity", response_model=ApiResponse[StorageIntegrityPublic])
def storage_integrity(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    """库有记录但文件缺失的扫描报告（只读）。"""
    from app.domains.admin.integrity import scan_storage_integrity

    report = scan_storage_integrity(db)
    return success(data=report.to_dict())
