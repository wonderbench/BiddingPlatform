"""管理端查询用例。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.domains.admin.repository import AdminRepository
from app.domains.admin.schemas import (
    ActivityLogItem,
    ActivityLogListResponse,
    AdminUserItem,
    JobSummaryItem,
    JobSummaryResponse,
    UsageAggregateItem,
    UsageAggregateResponse,
    UsageLogItem,
    UsageLogListResponse,
)


class AdminService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = AdminRepository(db)

    def list_users(self) -> list[AdminUserItem]:
        return [
            AdminUserItem(
                id=u.id,
                username=u.username,
                role=u.role,
                nickname=u.nickname,
            )
            for u in self._repo.list_users()
        ]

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
