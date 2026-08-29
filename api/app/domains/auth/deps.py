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
    IntegrationTokenScopeError,
    UnauthorizedError,
)
from app.domains.auth.integration_tokens import IntegrationTokenService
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


def _integration_scope_for_request(request: Request, project_id: str) -> str | None:
    """集成令牌仅能访问 A1 草稿协同接口；未列入的入口默认拒绝。"""
    prefix = f"/api/v1/projects/{project_id}"
    path = request.url.path
    if path == f"{prefix}/writing-manifest" or path == prefix:
        return "project:read" if request.method == "GET" else None
    if path in (f"{prefix}/parse-result", f"{prefix}/parse-result/markdown"):
        return "parse:read" if request.method == "GET" else "parse:write" if request.method == "PATCH" else None
    if path == f"{prefix}/plan":
        return "plan:read" if request.method == "GET" else "plan:write" if request.method in {"PUT", "PATCH"} else None
    if path == f"{prefix}/outline":
        return "outline:read" if request.method == "GET" else "outline:write" if request.method == "PUT" else None
    if path == f"{prefix}/outline/download":
        return "outline:read" if request.method == "GET" else None
    if path.startswith(f"{prefix}/jobs/") and path.count("/") == prefix.count("/") + 2:
        return "job:read" if request.method == "GET" else None
    chapters_prefix = f"{prefix}/chapters"
    if (
        path.startswith(chapters_prefix + "/")
        and path.endswith("/download")
        and path.count("/") == chapters_prefix.count("/") + 2
    ):
        return "chapter:read" if request.method == "GET" else None
    if path == chapters_prefix or (path.startswith(chapters_prefix + "/") and path.count("/") == chapters_prefix.count("/") + 1):
        return "chapter:read" if request.method == "GET" else "chapter:write" if request.method == "PATCH" else None
    return None


def _enforce_integration_scope(request: Request, user: User, project_id: str, scopes: frozenset[str]) -> None:
    if request.path_params.get("project_id") not in (None, project_id):
        from app.domains.projects.errors import ProjectNotFoundError

        raise ProjectNotFoundError()
    required = _integration_scope_for_request(request, project_id)
    if required is None or required not in scopes:
        raise IntegrationTokenScopeError()


def _attach_client_context(user: User, request: Request) -> None:
    client_name = request.headers.get("X-Client-Name", "").strip()[:80]
    if client_name:
        setattr(user, "_client_name", client_name)


def reject_integration_confirmation(user: User, confirmed: bool | None) -> None:
    """集成令牌只能保存草稿，不能借保存接口伪造人工确认。"""
    if confirmed and getattr(user, "_integration_token_id", None):
        raise IntegrationTokenScopeError()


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
        authenticated = IntegrationTokenService(db).authenticate(credentials.credentials)
        if authenticated is None:
            raise UnauthorizedError() from None
        user, token, scopes = authenticated
        setattr(user, "_integration_token_id", token.id)
        setattr(user, "_integration_project_id", token.project_id)
        setattr(user, "_integration_scopes", scopes)
        _attach_client_context(user, request)
        _enforce_integration_scope(request, user, token.project_id, scopes)
        return user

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
    _attach_client_context(user, request)
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = frozenset(roles)

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise ForbiddenRoleError()
        return user

    return _dependency
