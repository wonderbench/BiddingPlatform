"""用户仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: str) -> User | None:
        return self._db.get(User, user_id)

    def get_by_phone(self, phone: str) -> User | None:
        stmt = select(User).where(User.phone == phone)
        return self._db.scalars(stmt).first()

    def add(self, user: User) -> User:
        self._db.add(user)
        self._db.flush()
        return user
