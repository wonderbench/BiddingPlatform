"""管理端查询用例。"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.admin.errors import AdminCannotDisableSelfError, AdminUsernameExistsError
from app.domains.admin.logging import record_activity
from app.domains.admin.repository import AdminRepository
from app.domains.admin.schemas import (
    ActivityLogItem,
    ActivityLogListResponse,
    AdminUserCreateRequest,
    AdminUserItem,
    AdminUserUpdateRequest,
    JobSummaryItem,
    JobSummaryResponse,
    UsageAggregateItem,
    UsageAggregateResponse,
    UsageLogItem,
    UsageLogListResponse,
)
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.auth.security import hash_password


class AdminService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = AdminRepository(db)
        self._users = UserRepository(db)

    @staticmethod
    def _user_item(u: User) -> AdminUserItem:
        return AdminUserItem(
            id=u.id,
            username=u.username,
            role=u.role,
            nickname=u.nickname,
            is_active=u.is_active,
            must_change_password=u.must_change_password,
        )

    def list_users(self) -> list[AdminUserItem]:
        return [self._user_item(u) for u in self._repo.list_users()]

    def create_user(self, actor: User, payload: AdminUserCreateRequest) -> AdminUserItem:
        username = payload.username.strip().lower()
        if self._users.get_by_username(username) is not None:
            raise AdminUsernameExistsError()
        role = payload.role.strip()
        if role not in {r.value for r in UserRole}:
            msg = "无效角色"
            raise ValueError(msg)
        nickname = payload.nickname.strip() if payload.nickname else None
        user = User(
            id=str(uuid4()),
            username=username,
            phone=None,
            password_hash=hash_password(payload.password),
            nickname=nickname or None,
            role=role,
            is_active=True,
            must_change_password=True,
        )
        self._users.add(user)
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.user_create",
            summary=f"创建用户 {username}",
        )
        self._db.commit()
        return self._user_item(user)

    def update_user(
        self,
        actor: User,
        user_id: str,
        payload: AdminUserUpdateRequest,
    ) -> AdminUserItem:
        user = self._users.get_by_id(user_id)
        if user is None:
            msg = "用户不存在"
            raise ValueError(msg)
        if payload.is_active is False and user.id == actor.id:
            raise AdminCannotDisableSelfError()
        if payload.nickname is not None:
            nickname = payload.nickname.strip()
            user.nickname = nickname or None
        if payload.role is not None:
            role = payload.role.strip()
            if role not in {r.value for r in UserRole}:
                msg = "无效角色"
                raise ValueError(msg)
            user.role = role
        if payload.is_active is not None:
            user.is_active = payload.is_active
        if payload.must_change_password is not None:
            user.must_change_password = payload.must_change_password
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.user_update",
            summary=f"更新用户 {user.username}",
        )
        self._db.commit()
        return self._user_item(user)

    def usage_aggregate(
        self,
        *,
        user_id: str | None,
        from_ts: datetime | None,
        to_ts: datetime | None,
    ) -> UsageAggregateResponse:
        rows = self._repo.aggregate_usage_by_user(
            user_id=user_id,
            from_ts=from_ts,
            to_ts=to_ts,
        )
        return UsageAggregateResponse(
            items=[UsageAggregateItem.model_validate(r) for r in rows],
        )

    def usage_for_user(
        self,
        user_id: str,
        *,
        page: int,
        page_size: int,
    ) -> UsageLogListResponse:
        offset = (page - 1) * page_size
        rows, total = self._repo.list_usage_for_user(
            user_id,
            offset=offset,
            limit=page_size,
        )
        return UsageLogListResponse(
            items=[
                UsageLogItem(
                    id=r.id,
                    user_id=r.user_id,
                    username=r.username,
                    project_id=r.project_id,
                    job_id=r.job_id,
                    provider=r.provider,
                    model=r.model,
                    operation=r.operation,
                    prompt_tokens=r.prompt_tokens,
                    completion_tokens=r.completion_tokens,
                    total_tokens=r.total_tokens,
                    status=r.status,
                    error_code=r.error_code,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    def list_activities(
        self,
        *,
        actor_user_id: str | None,
        action: str | None,
        project_id: str | None,
        from_ts: datetime | None,
        to_ts: datetime | None,
        page: int,
        page_size: int,
    ) -> ActivityLogListResponse:
        offset = (page - 1) * page_size
        rows, total = self._repo.list_activities(
            actor_user_id=actor_user_id,
            action=action,
            project_id=project_id,
            from_ts=from_ts,
            to_ts=to_ts,
            offset=offset,
            limit=page_size,
        )
        return ActivityLogListResponse(
            items=[
                ActivityLogItem(
                    id=r.id,
                    actor_user_id=r.actor_user_id,
                    actor_username=r.actor_username,
                    action=r.action,
                    resource_type=r.resource_type,
                    resource_id=r.resource_id,
                    project_id=r.project_id,
                    summary=r.summary,
                    ip=r.ip,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    def jobs_summary(self) -> JobSummaryResponse:
        rows = self._repo.jobs_summary()
        return JobSummaryResponse(
            items=[JobSummaryItem.model_validate(r) for r in rows],
        )
