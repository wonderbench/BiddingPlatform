"""FastAPI 应用入口。"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from sqlalchemy import inspect, text

from fastapi.openapi.utils import get_openapi

from app.api.router import api_router
from app.core.config import get_settings
from app.core.db import get_session_factory, init_db_engine
from app.core.errors import register_exception_handlers
from app.core.openapi_dto import inject_public_dtos
from app.core.schema_revision import (
    assert_no_demo_seed_users,
    assert_runtime_secrets,
    assert_schema_at_head,
    ensure_demo_seed_users,
)

logger = logging.getLogger(__name__)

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

    # 密钥与 schema 门禁：先于业务扫描，避免假健康
    cred_key = (settings.CREDENTIAL_ENCRYPTION_KEY or "").strip()
    if not cred_key and settings.APP_ENV.lower() in ("dev", "test"):
        cred_key = settings.SECRET_KEY
    assert_runtime_secrets(
        app_env=settings.APP_ENV,
        secret_key=settings.SECRET_KEY,
        credential_key=cred_key,
    )
    assert_schema_at_head(engine, enabled=settings.SCHEMA_REVISION_CHECK)
    assert_no_demo_seed_users(
        engine,
        app_env=settings.APP_ENV,
        allow_demo_seeds=settings.ALLOW_DEMO_SEED_USERS,
    )
    ensure_demo_seed_users(
        engine,
        app_env=settings.APP_ENV,
        allow_demo_seeds=settings.ALLOW_DEMO_SEED_USERS,
    )

    # 孤锁对账：终态 Job / 残留 human 持有者
    try:
        from app.domains.outline.write_lock import reconcile_stale_outline_write_locks

        SessionLocal = get_session_factory()
        with SessionLocal() as session:
            n = reconcile_stale_outline_write_locks(session)
            if n:
                logger.info("启动清理目录写孤锁 count=%s", n)
    except Exception:
        logger.exception("启动时目录写锁对账失败")

    # 系统知识目录 + 启动扫描注册（失败不阻断服务）
    system_dir = Path(settings.FILES_ROOT) / "knowledge" / "_system"
    system_dir.mkdir(parents=True, exist_ok=True)
    try:
        from app.domains.knowledge import fts
        from app.domains.knowledge.seed import scan_and_register_system_knowledge

        SessionLocal = get_session_factory()
        with SessionLocal() as session:
            fts.ensure_schema(session)
            scan_and_register_system_knowledge(session)
            session.commit()
    except Exception:
        logger.exception("启动时系统知识库扫描失败")

    # 系统图库目录 + 启动扫描注册（失败不阻断服务）
    image_system_dir = Path(settings.FILES_ROOT) / "galleries" / "_system"
    image_system_dir.mkdir(parents=True, exist_ok=True)
    try:
        from app.domains.images.seed import scan_and_register_system_gallery

        SessionLocal = get_session_factory()
        with SessionLocal() as session:
            scan_and_register_system_gallery(session)
            session.commit()
    except Exception:
        logger.exception("启动时系统图库扫描失败")

    # 库有记录但文件缺失：仅告警，不阻断启动
    try:
        from app.domains.admin.integrity import log_storage_integrity

        SessionLocal = get_session_factory()
        with SessionLocal() as session:
            log_storage_integrity(session)
    except Exception:
        logger.exception("启动时存储完整性扫描失败")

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

    # 仅头像为非敏感公开资源；图库/企业附件必须走鉴权下载端点，禁止静态旁路
    avatars_dir = Path(settings.FILES_ROOT) / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/files/avatars", StaticFiles(directory=str(avatars_dir)), name="avatars")

    # 预创建业务目录（不对外挂载）
    (Path(settings.FILES_ROOT) / "galleries").mkdir(parents=True, exist_ok=True)
    (Path(settings.FILES_ROOT) / "enterprise").mkdir(parents=True, exist_ok=True)

    # 路由注册后再覆盖 openapi：注入 Public DTO，供契约快照与 orval 使用
    def custom_openapi() -> dict:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            routes=app.routes,
        )
        inject_public_dtos(schema)
        app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


app = create_app()
