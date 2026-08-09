"""管理端查询用例。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.admin.errors import (
    AdminCannotDisableSelfError,
    AdminJobActionError,
    AdminJobNotFoundError,
    AdminLastAdminError,
    AdminUsernameExistsError,
    AdminUserNotFoundError,
)
from app.domains.admin.heartbeat import read_worker_heartbeat
from app.domains.admin.logging import record_activity
from app.domains.admin.repository import AdminRepository
from app.domains.admin.schemas import (
    ActivityLogItem,
    ActivityLogListResponse,
    AdminJobItem,
    AdminJobListResponse,
    AdminResetPasswordRequest,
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
from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _queue_age_sec(job: Job, now: datetime) -> int | None:
    if job.status != JobStatus.PENDING.value:
        return None
    created = job.created_at
    if created is None:
        return None
    if created.tzinfo is not None:
        created = created.astimezone(timezone.utc).replace(tzinfo=None)
    return max(0, int((now - created).total_seconds()))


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
            last_login_at=getattr(u, "last_login_at", None),
            token_version=int(getattr(u, "token_version", 0) or 0),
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
            token_version=0,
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

    def _guard_last_admin(self, user: User, *, next_role: str, next_active: bool) -> None:
        was_active_admin = user.role == UserRole.ADMIN.value and user.is_active
        will_be_active_admin = next_role == UserRole.ADMIN.value and next_active
        if was_active_admin and not will_be_active_admin:
            remaining = self._repo.count_active_admins(exclude_user_id=user.id)
            if remaining < 1:
                raise AdminLastAdminError()

    def update_user(
        self,
        actor: User,
        user_id: str,
        payload: AdminUserUpdateRequest,
    ) -> AdminUserItem:
        user = self._users.get_by_id(user_id)
        if user is None:
            raise AdminUserNotFoundError()
        if payload.is_active is False and user.id == actor.id:
            raise AdminCannotDisableSelfError()

        next_role = payload.role.strip() if payload.role is not None else user.role
        if payload.role is not None and next_role not in {r.value for r in UserRole}:
            msg = "无效角色"
            raise ValueError(msg)
        next_active = payload.is_active if payload.is_active is not None else user.is_active
        self._guard_last_admin(user, next_role=next_role, next_active=next_active)

        if payload.nickname is not None:
            nickname = payload.nickname.strip()
            user.nickname = nickname or None
        if payload.role is not None:
            user.role = next_role
        if payload.is_active is not None:
            user.is_active = next_active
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

    def reset_password(
        self,
        actor: User,
        user_id: str,
        payload: AdminResetPasswordRequest,
    ) -> AdminUserItem:
        user = self._users.get_by_id(user_id)
        if user is None:
            raise AdminUserNotFoundError()
        user.password_hash = hash_password(payload.password)
        user.must_change_password = True
        user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.user_reset_password",
            summary=f"重置用户口令 {user.username}",
            resource_type="user",
            resource_id=user.id,
        )
        self._db.commit()
        return self._user_item(user)

    def revoke_sessions(self, actor: User, user_id: str) -> AdminUserItem:
        user = self._users.get_by_id(user_id)
        if user is None:
            raise AdminUserNotFoundError()
        user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.user_revoke_sessions",
            summary=f"撤销用户会话 {user.username}",
            resource_type="user",
            resource_id=user.id,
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
                    duration_ms=getattr(r, "duration_ms", None),
                    ttft_ms=getattr(r, "ttft_ms", None),
                    est_cost_cny=getattr(r, "est_cost_cny", None),
                    prompt_key=getattr(r, "prompt_key", None),
                    prompt_version=getattr(r, "prompt_version", None),
                    retries=int(getattr(r, "retries", 0) or 0),
                    fallback=getattr(r, "fallback", None),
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
            worker_heartbeat=read_worker_heartbeat(),
        )

    def _job_item(self, job: Job, *, include_result: bool = False) -> AdminJobItem:
        now = _utc_now_naive()
        result: dict[str, Any] | None = None
        if include_result and job.result_json:
            try:
                result = json.loads(job.result_json)
            except json.JSONDecodeError:
                result = {"raw": job.result_json}
        return AdminJobItem(
            id=job.id,
            type=job.type,
            project_id=job.project_id,
            user_id=job.user_id,
            status=job.status,
            attempts=job.attempts,
            error=job.error,
            cancel_requested=bool(job.cancel_requested),
            lease_owner=job.lease_owner,
            lease_until=job.lease_until,
            claim_generation=int(getattr(job, "claim_generation", 0) or 0),
            queue_age_sec=_queue_age_sec(job, now),
            result=result,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def list_jobs(
        self,
        *,
        status: str | None,
        job_type: str | None,
        project_id: str | None,
        user_id: str | None,
        page: int,
        page_size: int,
    ) -> AdminJobListResponse:
        offset = (page - 1) * page_size
        rows, total = self._repo.list_jobs(
            status=status,
            job_type=job_type,
            project_id=project_id,
            user_id=user_id,
            offset=offset,
            limit=page_size,
        )
        return AdminJobListResponse(
            items=[self._job_item(j) for j in rows],
            total=total,
            page=page,
            page_size=page_size,
            worker_heartbeat=read_worker_heartbeat(),
        )

    def get_job(self, job_id: str) -> AdminJobItem:
        from app.domains.jobs.repository import JobRepository

        job = JobRepository(self._db).get_by_id(job_id)
        if job is None:
            raise AdminJobNotFoundError()
        return self._job_item(job, include_result=True)

    def cancel_job(self, actor: User, job_id: str) -> AdminJobItem:
        from app.domains.jobs.repository import JobRepository

        jobs = JobRepository(self._db)
        job = jobs.get_by_id(job_id)
        if job is None:
            raise AdminJobNotFoundError()
        if job.status not in (JobStatus.PENDING.value, JobStatus.RUNNING.value):
            raise AdminJobActionError("仅进行中的任务可取消")
        now = _utc_now_naive()
        if job.status == JobStatus.PENDING.value:
            # 与用户取消共用 apply_pending_cancel，避免域 finalizer 漂移
            jobs.apply_pending_cancel(
                job,
                error="管理员取消",
                result={"outcome": "cancelled", "by": "admin"},
            )
        else:
            job.cancel_requested = True
            job.updated_at = now
        self._db.commit()
        self._db.refresh(job)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.job_cancel",
            summary=f"取消任务 {job.id}",
            resource_type="job",
            resource_id=job.id,
            project_id=job.project_id,
        )
        self._db.commit()
        return self._job_item(job, include_result=True)

    def retry_job(self, actor: User, job_id: str) -> AdminJobItem:
        from app.domains.jobs.repository import JobRepository
        from app.domains.outline.write_lock import (
            is_outline_mutating_type,
            reacquire_outline_write_lock,
        )
        from app.domains.outline.errors import OutlineBusyError

        job = JobRepository(self._db).get_by_id(job_id)
        if job is None:
            raise AdminJobNotFoundError()
        if job.status not in (JobStatus.FAILED.value, JobStatus.CANCELLED.value):
            raise AdminJobActionError("仅失败或已取消任务可重试")
        if is_outline_mutating_type(job.type) and job.project_id:
            try:
                reacquire_outline_write_lock(self._db, job.project_id, job.id)
            except OutlineBusyError as exc:
                raise AdminJobActionError(exc.message) from exc
        job.status = JobStatus.PENDING.value
        job.error = None
        job.cancel_requested = False
        job.lease_owner = None
        job.lease_until = None
        # 保留 publish_phase 等快照，便于 Pipeline 跳过已发布阶段
        job.updated_at = _utc_now_naive()
        self._db.commit()
        self._db.refresh(job)
        record_activity(
            self._db,
            actor_user_id=actor.id,
            actor_username=actor.username,
            action="admin.job_retry",
            summary=f"重试任务 {job.id}",
            resource_type="job",
            resource_id=job.id,
            project_id=job.project_id,
        )
        self._db.commit()
        return self._job_item(job)
