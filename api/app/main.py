"""FastAPI 应用入口。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from sqlalchemy import inspect, text

from app.api.router import api_router
from app.core.config import get_settings
from app.core.db import init_db_engine
from app.core.errors import register_exception_handlers

# 确保域模型注册（供 ORM 与迁移元数据一致）
import app.domains.auth.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.parse.models  # noqa: F401
import app.domains.outline.models  # noqa: F401
import app.domains.plan.models  # noqa: F401
import app.domains.chapters.models  # noqa: F401
import app.domains.export.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401
import app.domains.projects.models  # noqa: F401
import app.domains.settings_ai.models  # noqa: F401
import app.domains.admin.models  # noqa: F401
import app.domains.sources.models  # noqa: F401
import app.domains.images.models  # noqa: F401
import app.domains.enterprise.models  # noqa: F401


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    sqlite_parent = Path(settings.SQLITE_PATH).parent
    sqlite_parent.mkdir(parents=True, exist_ok=True)
    Path(settings.FILES_ROOT).mkdir(parents=True, exist_ok=True)

    engine = init_db_engine()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    table_names = set(inspect(engine).get_table_names())
    required = {"users", "jobs"}
    missing = required - table_names
    if missing:
        msg = f"数据库表缺失 {sorted(missing)}，请先运行 alembic upgrade head"
        raise RuntimeError(msg)

    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="标书 AI API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")

    avatars_dir = Path(settings.FILES_ROOT) / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/files/avatars", StaticFiles(directory=str(avatars_dir)), name="avatars")

    galleries_dir = Path(settings.FILES_ROOT) / "galleries"
    galleries_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/files/galleries", StaticFiles(directory=str(galleries_dir)), name="galleries")

    enterprise_dir = Path(settings.FILES_ROOT) / "enterprise"
    enterprise_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/files/enterprise", StaticFiles(directory=str(enterprise_dir)), name="enterprise")

    return app


app = create_app()
