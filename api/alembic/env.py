"""Alembic 环境：URL 来自应用配置。"""

from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.models import Base

# 确保域模型进入 metadata
import app.domains.auth.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.outline.models  # noqa: F401
import app.domains.parse.models  # noqa: F401
import app.domains.plan.models  # noqa: F401
import app.domains.chapters.models  # noqa: F401
import app.domains.export.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401
import app.domains.projects.models  # noqa: F401
import app.domains.settings_ai.models  # noqa: F401
import app.domains.sources.models  # noqa: F401
import app.domains.admin.models  # noqa: F401
import app.domains.audit.models  # noqa: F401
import app.domains.images.models  # noqa: F401
import app.domains.enterprise.models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

settings = get_settings()
# 允许进程启动前通过环境变量覆盖 SQLITE_PATH（如升级业务库）
get_settings.cache_clear()
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.sqlite_url)
# 全新部署先执行 Alembic；连接前创建 SQLite 父目录，避免空数据目录阻断初始化。
Path(settings.SQLITE_PATH).parent.mkdir(parents=True, exist_ok=True)


# FTS5 虚表及其影子表由迁移/运行时用原生 SQL 创建，不是 ORM 模型，autogenerate 须忽略
_FTS_PREFIXES = ("knowledge_fts", "knowledge_chunk_fts")


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "table" and name is not None and name.startswith(_FTS_PREFIXES):
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
