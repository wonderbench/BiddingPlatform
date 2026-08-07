"""应用配置：自环境变量 / .env 加载。"""

from functools import lru_cache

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

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.SQLITE_PATH}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
