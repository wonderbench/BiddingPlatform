"""管理端查询仓储。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.admin.models import ActivityLog, UsageLog
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.jobs.models import Job


class AdminRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_users(self) -> list[User]:
        stmt = select(User).order_by(User.created_at.asc())
        return list(self._db.scalars(stmt).all())

    def count_active_admins(self, *, exclude_user_id: str | None = None) -> int:
        stmt = select(func.count()).select_from(User).where(
            User.role == UserRole.ADMIN.value,
            User.is_active.is_(True),
        )
        if exclude_user_id:
            stmt = stmt.where(User.id != exclude_user_id)
        return int(self._db.scalar(stmt) or 0)

    def list_activities(
        self,
        *,
        actor_user_id: str | None,
        action: str | None,
        project_id: str | None,
        from_ts: datetime | None,
        to_ts: datetime | None,
        offset: int,
        limit: int,
    ) -> tuple[list[ActivityLog], int]:
        stmt = select(ActivityLog)
        count_stmt = select(func.count()).select_from(ActivityLog)
        if actor_user_id:
            stmt = stmt.where(ActivityLog.actor_user_id == actor_user_id)
            count_stmt = count_stmt.where(ActivityLog.actor_user_id == actor_user_id)
        if action:
            stmt = stmt.where(ActivityLog.action == action)
            count_stmt = count_stmt.where(ActivityLog.action == action)
        if project_id:
            stmt = stmt.where(ActivityLog.project_id == project_id)
            count_stmt = count_stmt.where(ActivityLog.project_id == project_id)
        if from_ts is not None:
            stmt = stmt.where(ActivityLog.created_at >= from_ts)
            count_stmt = count_stmt.where(ActivityLog.created_at >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(ActivityLog.created_at <= to_ts)
            count_stmt = count_stmt.where(ActivityLog.created_at <= to_ts)
        total = int(self._db.scalar(count_stmt) or 0)
        rows = list(
            self._db.scalars(
                stmt.order_by(ActivityLog.created_at.desc()).offset(offset).limit(limit)
            ).all()
        )
        return rows, total

    def aggregate_usage_by_user(
        self,
        *,
        user_id: str | None,
        from_ts: datetime | None,
        to_ts: datetime | None,
    ) -> list[dict]:
        stmt = (
            select(
                UsageLog.user_id,
                UsageLog.username,
                func.count(UsageLog.id).label("llm_calls"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("total_tokens"),
                func.coalesce(func.sum(UsageLog.est_cost_cny), 0.0).label("est_cost_cny"),
                func.avg(UsageLog.ttft_ms).label("avg_ttft_ms"),
                func.max(UsageLog.created_at).label("last_active_at"),
            )
            .group_by(UsageLog.user_id, UsageLog.username)
        )
        if user_id:
            stmt = stmt.where(UsageLog.user_id == user_id)
        if from_ts is not None:
            stmt = stmt.where(UsageLog.created_at >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(UsageLog.created_at <= to_ts)
        rows = self._db.execute(stmt).all()
        items: list[dict] = []
        for row in rows:
            uid = row.user_id
            job_count = 0
            if uid:
                job_stmt = select(func.count()).select_from(Job).where(Job.user_id == uid)
                if from_ts is not None:
                    job_stmt = job_stmt.where(Job.created_at >= from_ts)
                if to_ts is not None:
                    job_stmt = job_stmt.where(Job.created_at <= to_ts)
                job_count = int(self._db.scalar(job_stmt) or 0)
            avg_ttft = row.avg_ttft_ms
            items.append(
                {
                    "user_id": uid,
                    "username": row.username,
                    "job_count": job_count,
                    "llm_calls": int(row.llm_calls or 0),
                    "total_tokens": int(row.total_tokens or 0),
                    "est_cost_cny": float(row.est_cost_cny or 0.0),
                    "avg_ttft_ms": float(avg_ttft) if avg_ttft is not None else None,
                    "last_active_at": row.last_active_at,
                }
            )
        return items

    def list_usage_for_user(
        self,
        user_id: str,
        *,
        offset: int,
        limit: int,
    ) -> tuple[list[UsageLog], int]:
        base = select(UsageLog).where(UsageLog.user_id == user_id)
        total = int(
            self._db.scalar(
                select(func.count()).select_from(UsageLog).where(UsageLog.user_id == user_id)
            )
            or 0
        )
        rows = list(
            self._db.scalars(
                base.order_by(UsageLog.created_at.desc()).offset(offset).limit(limit)
            ).all()
        )
        return rows, total

    def jobs_summary(self) -> list[dict]:
        stmt = (
            select(
                Job.user_id,
                Job.status,
                Job.type,
                func.count(Job.id).label("count"),
            )
            .group_by(Job.user_id, Job.status, Job.type)
        )
        rows = self._db.execute(stmt).all()
        return [
            {
                "user_id": row.user_id,
                "status": row.status,
                "type": row.type,
                "count": int(row.count or 0),
            }
            for row in rows
        ]

    def list_jobs(
        self,
        *,
        status: str | None,
        job_type: str | None,
        project_id: str | None,
        user_id: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Job], int]:
        stmt = select(Job)
        count_stmt = select(func.count()).select_from(Job)
        if status:
            stmt = stmt.where(Job.status == status)
            count_stmt = count_stmt.where(Job.status == status)
        if job_type:
            stmt = stmt.where(Job.type == job_type)
            count_stmt = count_stmt.where(Job.type == job_type)
        if project_id:
            stmt = stmt.where(Job.project_id == project_id)
            count_stmt = count_stmt.where(Job.project_id == project_id)
        if user_id:
            stmt = stmt.where(Job.user_id == user_id)
            count_stmt = count_stmt.where(Job.user_id == user_id)
        total = int(self._db.scalar(count_stmt) or 0)
        rows = list(
            self._db.scalars(
                stmt.order_by(Job.created_at.desc()).offset(offset).limit(limit)
            ).all()
        )
        return rows, total
