"""启动时校验 Alembic revision，避免库落后于代码却假健康。"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

# 与历史种子一致的演示账号；非 dev/test 启动时若仍存在则拒绝
DEMO_SEED_USERNAMES: frozenset[str] = frozenset(
    {
        "admin1",
        "admin2",
        "view",
        "toubiao1",
        "toubiao2",
        "toubiao3",
        "toubiao4",
        "toubiao5",
    }
)

# 与 m8 一致：密码 123456（bcrypt）；仅允许在开发/显式演示环境回种
_DEMO_SEED_PASSWORD_HASH = "$2b$12$tEoiViRF0BTMKd5kZRb/deUGo/.xAeaoFCYiuxZ..tgGJdYLCUpki"
_DEMO_SEED_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("admin1", "admin", "管理员1"),
    ("admin2", "admin", "管理员2"),
    ("view", "viewer", "观察员"),
    ("toubiao1", "worker", "投标1"),
    ("toubiao2", "worker", "投标2"),
    ("toubiao3", "worker", "投标3"),
    ("toubiao4", "worker", "投标4"),
    ("toubiao5", "worker", "投标5"),
)

_DEFAULT_SECRET = "dev-only-change-me-bidding-platform-32b"


def alembic_head_revision(api_root: Path | None = None) -> str:
    root = api_root or Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Alembic 应为单 head，当前: {heads}")
    return heads[0]


def db_current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'")
        ).fetchone()
        if row is None:
            return None
        ver = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        return str(ver[0]) if ver and ver[0] else None


def assert_schema_at_head(engine: Engine, *, enabled: bool = True) -> None:
    """库 revision 必须等于代码 head；未启用时仅打日志。"""
    if not enabled:
        logger.warning("已跳过 schema revision 校验（SCHEMA_REVISION_CHECK=false）")
        return
    head = alembic_head_revision()
    current = db_current_revision(engine)
    if current is None:
        raise RuntimeError(
            f"数据库缺少 alembic_version（期望 head={head}），请先运行: cd api && uv run alembic upgrade head"
        )
    if current != head:
        raise RuntimeError(
            f"数据库 revision 落后：当前={current}，代码 head={head}。"
            "请先运行: cd api && uv run alembic upgrade head"
        )


def assert_runtime_secrets(*, app_env: str, secret_key: str, credential_key: str) -> None:
    """非 dev/test 拒绝默认/过短密钥，并要求 JWT 与凭证加密密钥分离。"""
    env = (app_env or "dev").strip().lower()
    if env in ("dev", "test"):
        return
    if not secret_key or secret_key == _DEFAULT_SECRET or len(secret_key) < 32:
        raise RuntimeError(
            "非开发环境禁止使用默认或过短 SECRET_KEY（≥32 且勿用仓库示例值）"
        )
    if not credential_key or credential_key == _DEFAULT_SECRET or len(credential_key) < 32:
        raise RuntimeError(
            "非开发环境须设置 CREDENTIAL_ENCRYPTION_KEY（≥32，且勿用仓库示例值）"
        )
    if credential_key == secret_key:
        raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY 必须与 SECRET_KEY 分离")


def assert_no_demo_seed_users(engine: Engine, *, app_env: str, allow_demo_seeds: bool) -> None:
    """生产拒绝仍保留的演示种子账号（口令公开）。"""
    env = (app_env or "dev").strip().lower()
    if env in ("dev", "test") or allow_demo_seeds:
        return
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'")
        ).fetchone()
        if row is None:
            return
        names = sorted(DEMO_SEED_USERNAMES)
        placeholders = ", ".join(f":u{i}" for i in range(len(names)))
        params = {f"u{i}": n for i, n in enumerate(names)}
        hit = conn.execute(
            text(f"SELECT username FROM users WHERE username IN ({placeholders}) LIMIT 1"),
            params,
        ).fetchone()
        if hit:
            raise RuntimeError(
                f"非开发环境检测到演示种子账号「{hit[0]}」。"
                "请删除或改密后重试，或仅在受控演示环境设置 ALLOW_DEMO_SEED_USERS=true"
            )


def _users_has_column(conn, column: str) -> bool:
    cols = {str(r[1]) for r in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
    return column in cols


def ensure_demo_seed_users(engine: Engine, *, app_env: str, allow_demo_seeds: bool) -> None:
    """仅在开发/测试或显式允许时回种演示账号（m30 清除后本地仍可登录）。"""
    env = (app_env or "dev").strip().lower()
    if env not in ("dev", "test") and not allow_demo_seeds:
        return
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'")
        ).fetchone()
        if row is None:
            return
        has_must_change = _users_has_column(conn, "must_change_password")
        has_is_active = _users_has_column(conn, "is_active")
        for username, role, nickname in _DEMO_SEED_ACCOUNTS:
            existing = conn.execute(
                text("SELECT id FROM users WHERE username = :username"),
                {"username": username},
            ).fetchone()
            if existing is not None:
                continue
            cols = ["id", "username", "phone", "password_hash", "nickname", "role"]
            vals = [":id", ":username", "NULL", ":password_hash", ":nickname", ":role"]
            params: dict[str, object] = {
                "id": str(uuid.uuid4()),
                "username": username,
                "password_hash": _DEMO_SEED_PASSWORD_HASH,
                "nickname": nickname,
                "role": role,
            }
            if has_is_active:
                cols.append("is_active")
                vals.append("1")
            if has_must_change:
                cols.append("must_change_password")
                vals.append("1")
            cols.extend(["created_at", "updated_at"])
            vals.extend(["CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP"])
            conn.execute(
                text(
                    f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join(vals)})"
                ),
                params,
            )
        logger.info("已确保演示种子账号存在（env=%s）", env)


def init_engine_url(sqlite_path: str) -> Engine:
    return create_engine(f"sqlite:///{sqlite_path}", future=True)
