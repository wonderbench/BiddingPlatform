"""测试用鉴权辅助：不走已关闭的 register 接口。"""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.auth.security import hash_password


def create_user(
    db: Session,
    username: str,
    role: str,
    password: str = "123456",
    nickname: str | None = None,
) -> User:
    user = User(
        id=str(uuid4()),
        username=username.strip().lower(),
        phone=None,
        password_hash=hash_password(password),
        nickname=nickname,
        role=role,
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def login_token(client: TestClient, username: str, password: str = "123456") -> str:
    login = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200
    assert login.json()["code"] == 0
    return login.json()["data"]["access_token"]
