"""鉴权依赖：当前登录用户与角色门禁。"""

import jwt
from collections.abc import Callable
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.auth.errors import (
    AccountDisabledError,
    ForbiddenRoleError,
    MustChangePasswordError,
    UnauthorizedError,
)
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.auth.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)

# 强制改密期间仅允许查询本人与提交改密
_MUST_CHANGE_PASSWORD_ALLOW = frozenset(
    {
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/me/password"),
    }
)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    try:
        user_id, token_version = decode_access_token(credentials.credentials)
    except jwt.PyJWTError:
        raise UnauthorizedError() from None

    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise UnauthorizedError()
    if not user.is_active:
        raise AccountDisabledError()
    # token_version 提升后旧 JWT 立即失效（重置口令 / 撤销会话）
    if int(getattr(user, "token_version", 0) or 0) != token_version:
        raise UnauthorizedError()
    if user.must_change_password:
        key = (request.method.upper(), request.url.path)
        if key not in _MUST_CHANGE_PASSWORD_ALLOW:
            raise MustChangePasswordError()
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = frozenset(roles)

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise ForbiddenRoleError()
        return user

    return _dependency
