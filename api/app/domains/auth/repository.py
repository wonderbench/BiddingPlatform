"""用户仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import IntegrationToken, User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: str) -> User | None:
        return self._db.get(User, user_id)

    def get_by_username(self, username: str) -> User | None:
        normalized = username.strip().lower()
        stmt = select(User).where(User.username == normalized)
        return self._db.scalars(stmt).first()

    def add(self, user: User) -> User:
        self._db.add(user)
        self._db.flush()
        return user


class IntegrationTokenRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_hash(self, token_hash: str) -> IntegrationToken | None:
        return self._db.scalars(
            select(IntegrationToken).where(IntegrationToken.token_hash == token_hash)
        ).first()

    def get_for_project(self, token_id: str, project_id: str) -> IntegrationToken | None:
        return self._db.scalars(
            select(IntegrationToken).where(
                IntegrationToken.id == token_id, IntegrationToken.project_id == project_id
            )
        ).first()

    def list_for_project(self, project_id: str) -> list[IntegrationToken]:
        return list(
            self._db.scalars(
                select(IntegrationToken)
                .where(IntegrationToken.project_id == project_id)
                .order_by(IntegrationToken.created_at.desc())
            )
        )
