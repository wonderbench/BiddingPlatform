"""应用配置：自环境变量 / .env 加载。"""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "dev"
    SECRET_KEY: str = "dev-only-change-me-bidding-platform-32b"
    SQLITE_PATH: str = "./data/sqlite/bid.db"
    FILES_ROOT: str = "./data/files"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8080"
    JWT_EXPIRE_DAYS: int = 7
    JWT_ALGORITHM: str = "HS256"
    JOB_LEASE_SECONDS: int = 300
    JOB_MAX_ATTEMPTS: int = 3
    # 同机并行认领线程数（租约互斥）；SQLite WAL 下建议 1–4
    JOB_WORKER_PROCESSES: int = 2
    JOB_WORKER_IDLE_SLEEP_SEC: float = 0.2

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
