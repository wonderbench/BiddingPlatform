"""鉴权依赖：当前登录用户。"""

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.auth.errors import UnauthorizedError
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
    return user
