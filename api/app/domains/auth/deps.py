"""鉴权依赖：当前登录用户与角色门禁。"""

import jwt
from collections.abc import Callable
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.auth.errors import AccountDisabledError, ForbiddenRoleError, UnauthorizedError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.auth.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    try:
        user_id = decode_access_token(credentials.credentials)
    except jwt.PyJWTError:
        raise UnauthorizedError() from None

    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise UnauthorizedError()
    if not user.is_active:
        raise AccountDisabledError()
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = frozenset(roles)

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise ForbiddenRoleError()
        return user

    return _dependency
