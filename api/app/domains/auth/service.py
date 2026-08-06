"""鉴权用例。"""

from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.auth.errors import InvalidCredentialsError, PhoneAlreadyRegisteredError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.auth.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenData,
    UserPublic,
    UserUpdateRequest,
)
from app.domains.auth.security import create_access_token, hash_password, verify_password


class AuthService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    def register(self, payload: RegisterRequest) -> UserPublic:
        if self._users.get_by_phone(payload.phone):
            raise PhoneAlreadyRegisteredError()

        user = User(
            id=str(uuid4()),
            phone=payload.phone,
            password_hash=hash_password(payload.password),
            nickname=payload.nickname,
        )
        self._users.add(user)
        self._db.commit()
        self._db.refresh(user)
        return self._to_public(user)

    def login(self, payload: LoginRequest) -> TokenData:
        user = self._users.get_by_phone(payload.phone)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise InvalidCredentialsError()
        return TokenData(access_token=create_access_token(user.id))

    def get_me(self, user: User) -> UserPublic:
        return self._to_public(user)

    def update_me(self, user: User, payload: UserUpdateRequest) -> UserPublic:
        if payload.nickname is not None:
            nickname = payload.nickname.strip()
            user.nickname = nickname or None
            self._db.commit()
            self._db.refresh(user)
        return self._to_public(user)

    @staticmethod
    def _to_public(user: User) -> UserPublic:
        return UserPublic(
            id=user.id,
            phone=user.phone,
            nickname=user.nickname,
            created_at=user.created_at,
        )
