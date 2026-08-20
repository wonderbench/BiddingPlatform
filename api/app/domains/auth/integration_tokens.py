"""项目级外部集成令牌。"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import IntegrationToken, User
from app.domains.auth.repository import IntegrationTokenRepository, UserRepository
from app.domains.auth.errors import IntegrationTokenInvalidScopeError
from app.domains.auth.schemas import (
    IntegrationTokenCreatePublic,
    IntegrationTokenCreateRequest,
    IntegrationTokenPublic,
)
from app.domains.projects.access import assert_project_access

INTEGRATION_SCOPES = frozenset(
    {
        "project:read",
        "job:read",
        "parse:read",
        "parse:write",
        "plan:read",
        "plan:write",
        "outline:read",
        "outline:write",
        "chapter:read",
        "chapter:write",
    }
)


def hash_integration_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def load_token_scopes(row: IntegrationToken) -> frozenset[str]:
    try:
        values = json.loads(row.scopes_json or "[]")
    except json.JSONDecodeError:
        return frozenset()
    return frozenset(str(value) for value in values if str(value) in INTEGRATION_SCOPES)


def integration_activity_detail(user: User) -> dict[str, str]:
    """将外部令牌身份写入草稿活动摘要，便于按令牌追溯。"""
    token_id = getattr(user, "_integration_token_id", None)
    detail = {"origin": "integration" if token_id else "api"}
    if token_id:
        detail["integration_token_id"] = str(token_id)
    client_name = getattr(user, "_client_name", None)
    if client_name:
        detail["client_name"] = str(client_name)
    return detail


class IntegrationTokenService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._tokens = IntegrationTokenRepository(db)

    def create(
        self, user: User, project_id: str, payload: IntegrationTokenCreateRequest
    ) -> IntegrationTokenCreatePublic:
        assert_project_access(self._db, user, project_id, write=True)
        scopes = frozenset(payload.scopes)
        if not scopes or not scopes <= INTEGRATION_SCOPES:
            raise IntegrationTokenInvalidScopeError()
        raw = f"bp_it_{secrets.token_urlsafe(32)}"
        row = IntegrationToken(
            id=str(uuid4()),
            project_id=project_id,
            user_id=user.id,
            name=payload.name.strip(),
            token_hash=hash_integration_token(raw),
            scopes_json=json.dumps(sorted(scopes), ensure_ascii=False),
            expires_at=datetime.now(UTC).replace(tzinfo=None)
            + timedelta(days=payload.expires_in_days),
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        record_activity(
            self._db,
            action="integration_token.create",
            summary="签发项目集成令牌",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="integration_token",
            resource_id=row.id,
            project_id=project_id,
            detail={"scopes": sorted(scopes), "expires_at": row.expires_at.isoformat()},
        )
        self._db.commit()
        return IntegrationTokenCreatePublic(token=raw, **self._public(row).model_dump())

    def list(self, user: User, project_id: str) -> list[IntegrationTokenPublic]:
        assert_project_access(self._db, user, project_id, write=False)
        return [self._public(row) for row in self._tokens.list_for_project(project_id)]

    def revoke(self, user: User, project_id: str, token_id: str) -> None:
        assert_project_access(self._db, user, project_id, write=True)
        row = self._tokens.get_for_project(token_id, project_id)
        if row is None:
            from app.domains.projects.errors import ProjectNotFoundError

            raise ProjectNotFoundError()
        if row.revoked_at is None:
            row.revoked_at = datetime.now(UTC).replace(tzinfo=None)
            self._db.commit()
            record_activity(
                self._db,
                action="integration_token.revoke",
                summary="撤销项目集成令牌",
                actor_user_id=user.id,
                actor_username=user.username,
                resource_type="integration_token",
                resource_id=row.id,
                project_id=project_id,
            )
            self._db.commit()

    def authenticate(self, raw_token: str) -> tuple[User, IntegrationToken, frozenset[str]] | None:
        row = self._tokens.get_by_hash(hash_integration_token(raw_token))
        now = datetime.now(UTC).replace(tzinfo=None)
        if row is None or row.revoked_at is not None or row.expires_at <= now:
            return None
        user = UserRepository(self._db).get_by_id(row.user_id)
        if user is None or not user.is_active:
            return None
        row.last_used_at = now
        self._db.commit()
        return user, row, load_token_scopes(row)

    @staticmethod
    def _public(row: IntegrationToken) -> IntegrationTokenPublic:
        return IntegrationTokenPublic(
            id=row.id,
            project_id=row.project_id,
            name=row.name,
            scopes=sorted(load_token_scopes(row)),
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            last_used_at=row.last_used_at,
            created_at=row.created_at,
        )
