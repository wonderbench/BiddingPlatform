"""鉴权用例。"""

import mimetypes
import time
from collections import defaultdict
from pathlib import Path
from threading import Lock
from uuid import uuid4

from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.admin.logging import record_activity
from app.domains.auth.errors import (
    AccountDisabledError,
    InvalidCredentialsError,
    InvalidOldPasswordError,
    RegisterClosedError,
    TooManyLoginAttemptsError,
)
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.auth.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    RegisterRequest,
    TokenData,
    UserPublic,
    UserUpdateRequest,
    WorkSummaryResponse,
)
from app.domains.auth.security import create_access_token, hash_password, verify_password
from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job
from app.domains.projects.models import Project

_AVATAR_MAX_BYTES = 2 * 1024 * 1024
_AVATAR_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})

# 进程内登录失败限流：同 IP+用户名窗口内超限直接拒绝，并降低失败日志写放大
_LOGIN_FAIL_WINDOW_SEC = 300
_LOGIN_FAIL_MAX = 20
_LOGIN_FAIL_LOG_EVERY = 5
_login_fail_lock = Lock()
_login_fail_bucket: dict[str, list[float]] = defaultdict(list)


def _login_fail_key(username: str, ip: str | None) -> str:
    return f"{(ip or 'unknown').strip()}|{username}"


def _prune_fail_times(times: list[float], now: float) -> list[float]:
    cutoff = now - _LOGIN_FAIL_WINDOW_SEC
    return [t for t in times if t >= cutoff]


def _check_login_rate_limit(username: str, ip: str | None) -> None:
    key = _login_fail_key(username, ip)
    now = time.monotonic()
    with _login_fail_lock:
        times = _prune_fail_times(_login_fail_bucket.get(key, []), now)
        _login_fail_bucket[key] = times
        if len(times) >= _LOGIN_FAIL_MAX:
            raise TooManyLoginAttemptsError()


def _note_login_failure(username: str, ip: str | None) -> bool:
    """记录失败时间戳；返回是否应写入 activity_logs（抽样降噪）。"""
    key = _login_fail_key(username, ip)
    now = time.monotonic()
    with _login_fail_lock:
        times = _prune_fail_times(_login_fail_bucket.get(key, []), now)
        times.append(now)
        _login_fail_bucket[key] = times
        return len(times) == 1 or len(times) % _LOGIN_FAIL_LOG_EVERY == 0


def _clear_login_failures(username: str, ip: str | None) -> None:
    key = _login_fail_key(username, ip)
    with _login_fail_lock:
        _login_fail_bucket.pop(key, None)


class AuthService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    def register(self, payload: RegisterRequest) -> UserPublic:
        raise RegisterClosedError()

    def login(self, payload: LoginRequest, *, ip: str | None = None) -> TokenData:
        username = payload.username.strip().lower()
        _check_login_rate_limit(username, ip)
        user = self._users.get_by_username(username)
        if user is None or not verify_password(payload.password, user.password_hash):
            if _note_login_failure(username, ip):
                record_activity(
                    self._db,
                    actor_user_id=user.id if user else None,
                    actor_username=username,
                    action="auth.login_failed",
                    summary="登录失败",
                    ip=ip,
                )
                self._db.commit()
            raise InvalidCredentialsError()
        if not user.is_active:
            if _note_login_failure(username, ip):
                record_activity(
                    self._db,
                    actor_user_id=user.id,
                    actor_username=user.username,
                    action="auth.login_failed",
                    summary="禁用账号尝试登录",
                    ip=ip,
                )
                self._db.commit()
            raise AccountDisabledError()
        _clear_login_failures(username, ip)
        user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="auth.login",
            summary="登录成功",
            ip=ip,
        )
        self._db.commit()
        self._db.refresh(user)
        return TokenData(
            access_token=create_access_token(
                user.id,
                token_version=int(getattr(user, "token_version", 0) or 0),
            )
        )

    def get_me(self, user: User) -> UserPublic:
        return self._to_public(user)

    def update_me(self, user: User, payload: UserUpdateRequest) -> UserPublic:
        if payload.nickname is not None:
            nickname = payload.nickname.strip()
            user.nickname = nickname or None
            self._db.commit()
            self._db.refresh(user)
            record_activity(
                self._db,
                actor_user_id=user.id,
                actor_username=user.username,
                action="auth.profile_update",
                summary="更新个人资料",
            )
            self._db.commit()
        return self._to_public(user)

    def change_password(self, user: User, payload: PasswordChangeRequest) -> TokenData:
        if not verify_password(payload.old_password, user.password_hash):
            raise InvalidOldPasswordError()
        user.password_hash = hash_password(payload.new_password)
        user.must_change_password = False
        # 提升版本使其他设备旧令牌失效；本端返回新令牌
        user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="auth.password_change",
            summary="修改密码",
        )
        self._db.commit()
        return TokenData(
            access_token=create_access_token(user.id, token_version=user.token_version)
        )

    def work_summary(self, user: User) -> WorkSummaryResponse:
        projects = list(
            self._db.scalars(
                select(Project)
                .where(Project.user_id == user.id)
                .order_by(Project.updated_at.desc())
                .limit(8)
            )
        )
        active = list(
            self._db.scalars(
                select(Job)
                .where(
                    Job.user_id == user.id,
                    Job.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
                )
                .order_by(Job.updated_at.desc())
                .limit(10)
            )
        )
        failed = list(
            self._db.scalars(
                select(Job)
                .where(Job.user_id == user.id, Job.status == JobStatus.FAILED.value)
                .order_by(Job.updated_at.desc())
                .limit(10)
            )
        )

        def _job_brief(job: Job) -> dict:
            return {
                "id": job.id,
                "type": job.type,
                "status": job.status,
                "project_id": job.project_id,
                "error": job.error,
                "updated_at": job.updated_at,
            }

        return WorkSummaryResponse(
            recent_projects=[
                {
                    "id": p.id,
                    "title": p.title,
                    "current_step": p.current_step,
                    "updated_at": p.updated_at,
                }
                for p in projects
            ],
            active_jobs=[_job_brief(j) for j in active],
            failed_jobs=[_job_brief(j) for j in failed],
            last_login_at=getattr(user, "last_login_at", None),
        )

    def upload_avatar(
        self,
        user: User,
        *,
        filename: str,
        content_type: str | None,
        data: bytes,
    ) -> UserPublic:
        if len(data) > _AVATAR_MAX_BYTES:
            msg = "头像文件不能超过 2MB"
            raise ValueError(msg)
        guessed = content_type or mimetypes.guess_type(filename)[0] or ""
        if guessed not in _AVATAR_TYPES:
            msg = "仅支持 png、jpeg、webp 格式头像"
            raise ValueError(msg)
        ext = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/webp": ".webp",
        }[guessed]
        settings = get_settings()
        rel_dir = Path("avatars") / user.id
        abs_dir = Path(settings.FILES_ROOT) / rel_dir
        abs_dir.mkdir(parents=True, exist_ok=True)
        rel_path = rel_dir / f"{uuid4().hex}{ext}"
        abs_path = Path(settings.FILES_ROOT) / rel_path
        abs_path.write_bytes(data)
        user.avatar_url = f"/files/{rel_path.as_posix()}"
        self._db.commit()
        self._db.refresh(user)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="auth.avatar_update",
            summary="更新头像",
        )
        self._db.commit()
        return self._to_public(user)

    @staticmethod
    def _to_public(user: User) -> UserPublic:
        return UserPublic(
            id=user.id,
            username=user.username,
            nickname=user.nickname,
            role=user.role,
            avatar_url=user.avatar_url,
            must_change_password=user.must_change_password,
            last_login_at=getattr(user, "last_login_at", None),
            created_at=user.created_at,
        )
