"""应用配置：自环境变量 / .env 加载。"""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_SECRET = "dev-only-change-me-bidding-platform-32b"
_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # README 约定 .env 位于仓库根目录；从模块路径解析，避免 cd api 后丢失配置。
        env_file=_REPOSITORY_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "dev"
    SECRET_KEY: str = _DEFAULT_SECRET
    # 第三方凭证 Fernet 派生；空则仅在 dev/test 回退 SECRET_KEY（兼容旧库）
    CREDENTIAL_ENCRYPTION_KEY: str = ""
    SQLITE_PATH: str = "./data/sqlite/bid.db"
    FILES_ROOT: str = "./data/files"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8080"
    JWT_EXPIRE_DAYS: int = 7
    JWT_ALGORITHM: str = "HS256"
    JOB_LEASE_SECONDS: int = 300
    JOB_MAX_ATTEMPTS: int = 3
    # 同机并行认领线程数（租约互斥）；架构基线为单可信 Worker
    JOB_WORKER_PROCESSES: int = 1
    JOB_WORKER_IDLE_SLEEP_SEC: float = 0.2
    # Job 内 LLM HTTP 并行度（directions / write_chapters 等；落库仍在主线程）
    # 兼容旧环境变量 DIRECTIONS_LLM_PARALLELISM
    LLM_JOB_PARALLELISM: int = Field(
        default=2,
        validation_alias=AliasChoices("LLM_JOB_PARALLELISM", "DIRECTIONS_LLM_PARALLELISM"),
    )
    # 启动校验库 revision == alembic head；测试 create_all 场景可关
    SCHEMA_REVISION_CHECK: bool = True
    # 非 dev/test 默认禁止演示种子账号存活
    ALLOW_DEMO_SEED_USERS: bool = False

    @field_validator("FILES_ROOT", mode="before")
    @classmethod
    def _absolutize_files_root(cls, value: object) -> str:
        # 持久化相对路径会随 CWD 断裂（Docker/worker）；启动时规范为绝对路径
        raw = str(value or "./data/files")
        return str(Path(raw).expanduser().resolve())

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.SQLITE_PATH}"

    @property
    def credential_encryption_key(self) -> str:
        """凭证加密密钥：显式配置优先；dev/test 可回退 JWT 密钥。"""
        explicit = (self.CREDENTIAL_ENCRYPTION_KEY or "").strip()
        if explicit:
            return explicit
        env = (self.APP_ENV or "dev").strip().lower()
        if env in ("dev", "test"):
            return self.SECRET_KEY
        raise RuntimeError("非开发环境必须设置 CREDENTIAL_ENCRYPTION_KEY")


@lru_cache
def get_settings() -> Settings:
    return Settings()
