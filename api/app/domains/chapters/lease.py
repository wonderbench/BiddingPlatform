"""章节软编辑租约：提示并行编辑，不阻断保存。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.admin.models import ActivityLog
from app.domains.auth.models import User
from app.domains.chapters.errors import ChapterNotFoundError, ChapterVersionConflictError
from app.domains.chapters.models import ChapterEditLease
from app.domains.chapters.repository import ChapterRepository
from app.domains.chapters.schemas import ChapterEditingBy, ChapterEditLeasePublic
from app.domains.projects.access import assert_project_access

# 前端每 ~30s 心跳；TTL 容忍丢一次心跳
LEASE_TTL_SECONDS = 90


def _utc_now() -> datetime:
    """SQLite 回读 naive；统一写 naive UTC。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_utc(value: datetime) -> datetime:
    # 对外 DTO 带 UTC 时区，前端才能正确换算本地时间
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _editing_by(row: ChapterEditLease) -> ChapterEditingBy:
    return ChapterEditingBy(
        user_id=row.user_id,
        username=row.username,
        since=_as_utc(row.acquired_at),
    )


class ChapterLeaseService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._chapters = ChapterRepository(db)

    def _purge_expired(self, project_id: str, now: datetime) -> None:
        """过期租约视为不存在，写路径顺带清理。"""
        self._db.execute(
            delete(ChapterEditLease).where(
                ChapterEditLease.project_id == project_id,
                ChapterEditLease.expires_at <= now,
            )
        )

    def _assert_chapter(self, user: User, project_id: str, chapter_id: str) -> None:
        assert_project_access(self._db, user, project_id, write=True)
        if self._chapters.get_for_project(project_id, chapter_id) is None:
            raise ChapterNotFoundError()

    def acquire(self, user: User, project_id: str, chapter_id: str) -> ChapterEditLeasePublic:
        """获取或续约；他人持有未过期租约时只返回提示，不抢占。"""
        self._assert_chapter(user, project_id, chapter_id)
        now = _utc_now()
        self._purge_expired(project_id, now)
        expires = now + timedelta(seconds=LEASE_TTL_SECONDS)
        row = self._db.get(ChapterEditLease, chapter_id)
        if row is not None and row.user_id != user.id:
            self._db.commit()
            return self._public(chapter_id, mine=False, other=row)
        if row is None:
            self._db.add(
                ChapterEditLease(
                    chapter_id=chapter_id,
                    project_id=project_id,
                    user_id=user.id,
                    username=user.username,
                    acquired_at=now,
                    heartbeat_at=now,
                    expires_at=expires,
                )
            )
        else:
            row.heartbeat_at = now
            row.expires_at = expires
            row.username = user.username
        try:
            self._db.commit()
        except IntegrityError:
            # 并发首次获取：对方先写入，退化为提示
            self._db.rollback()
            other = self._db.get(ChapterEditLease, chapter_id)
            return self._public(chapter_id, mine=False, other=other)
        return self._public(chapter_id, mine=True, other=None)

    def release(self, user: User, project_id: str, chapter_id: str) -> ChapterEditLeasePublic:
        """仅释放自己的租约；幂等。"""
        self._assert_chapter(user, project_id, chapter_id)
        self._db.execute(
            delete(ChapterEditLease).where(
                ChapterEditLease.chapter_id == chapter_id,
                ChapterEditLease.user_id == user.id,
            )
        )
        self._purge_expired(project_id, _utc_now())
        self._db.commit()
        return self._public(chapter_id, mine=False, other=None)

    def editing_by_others(self, project_id: str, user_id: str) -> dict[str, ChapterEditingBy]:
        """项目内他人未过期租约，按章节 id 索引（只读，不清理）。"""
        rows = self._db.scalars(
            select(ChapterEditLease).where(
                ChapterEditLease.project_id == project_id,
                ChapterEditLease.user_id != user_id,
                ChapterEditLease.expires_at > _utc_now(),
            )
        ).all()
        return {r.chapter_id: _editing_by(r) for r in rows}

    def conflict_error(self, chapter_id: str, user_id: str) -> ChapterVersionConflictError:
        """409 文案点名最近一次保存者；错误码不变。"""
        last = self._db.scalars(
            select(ActivityLog)
            .where(
                ActivityLog.action == "chapter.patch",
                ActivityLog.resource_id == chapter_id,
            )
            .order_by(ActivityLog.created_at.desc())
            .limit(1)
        ).first()
        if last is None or not last.actor_username or last.actor_user_id == user_id:
            return ChapterVersionConflictError()
        return ChapterVersionConflictError(
            f"本章已被 {last.actor_username} 修改，请重新载入最新内容后再保存"
        )

    def _public(
        self, chapter_id: str, *, mine: bool, other: ChapterEditLease | None
    ) -> ChapterEditLeasePublic:
        return ChapterEditLeasePublic(
            chapter_id=chapter_id,
            held_by_me=mine,
            held_by_other=_editing_by(other) if other is not None else None,
            ttl_seconds=LEASE_TTL_SECONDS,
        )
