"""登录失败限流（DB 持久化）：按 用户名+IP 计数，固定窗口，超限后锁定至窗口结束。

阈值与旧的进程内实现一致：300 秒窗口内失败 20 次即拒绝（TooManyLoginAttemptsError / 429）。
成功登录清除计数；失败写入时顺带清理过期行，表不会无限增长。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.auth.errors import TooManyLoginAttemptsError
from app.domains.auth.models import LoginAttempt

LOGIN_FAIL_WINDOW_SEC = 300
LOGIN_FAIL_MAX = 20


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _norm(username: str, ip: str | None) -> tuple[str, str]:
    return username[:64], ((ip or "unknown").strip() or "unknown")[:64]


def _get(db: Session, username: str, ip: str) -> LoginAttempt | None:
    return db.scalars(
        select(LoginAttempt).where(LoginAttempt.username == username, LoginAttempt.ip == ip)
    ).first()


def check_login_rate_limit(db: Session, username: str, ip: str | None, *, now: datetime | None = None) -> None:
    now = now or _now()
    u, i = _norm(username, ip)
    row = _get(db, u, i)
    if row is not None and row.locked_until is not None and row.locked_until > now:
        raise TooManyLoginAttemptsError()


def record_login_failure(db: Session, username: str, ip: str | None, *, now: datetime | None = None) -> int:
    """记录一次失败并提交，返回窗口内累计失败次数。"""
    now = now or _now()
    u, i = _norm(username, ip)
    window = timedelta(seconds=LOGIN_FAIL_WINDOW_SEC)
    # 清理过期行（窗口已结束且不再锁定），保证表规模有界
    db.execute(delete(LoginAttempt).where(LoginAttempt.window_started_at < now - window))
    row = _get(db, u, i)
    if row is None:
        row = LoginAttempt(username=u, ip=i, fail_count=1, window_started_at=now)
        db.add(row)
        try:
            db.flush()
        except IntegrityError:  # 并发进程抢先插入：回滚后改为累加
            db.rollback()
            row = _get(db, u, i)
            if row is None:
                raise
            row.fail_count += 1
    elif row.window_started_at < now - window:
        row.fail_count = 1
        row.window_started_at = now
        row.locked_until = None
    else:
        row.fail_count += 1
    if row.fail_count >= LOGIN_FAIL_MAX:
        row.locked_until = row.window_started_at + window
    count = row.fail_count
    db.commit()
    return count


def clear_login_failures(db: Session, username: str, ip: str | None) -> None:
    """成功登录后清零；随后续的 commit 一并提交。"""
    u, i = _norm(username, ip)
    db.execute(delete(LoginAttempt).where(LoginAttempt.username == u, LoginAttempt.ip == i))
