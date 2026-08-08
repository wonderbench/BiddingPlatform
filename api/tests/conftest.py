"""测试共用：满足 lifespan 表存在检查，各用例仍可用 get_db 覆盖。"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.db import init_db_engine
from app.domains.knowledge import fts
from app.models import Base

import app.domains.auth.models  # noqa: F401
import app.domains.admin.models  # noqa: F401
import app.domains.chapters.models  # noqa: F401
import app.domains.export.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401
import app.domains.audit.models  # noqa: F401
import app.domains.images.models  # noqa: F401
import app.domains.enterprise.models  # noqa: F401
import app.domains.outline.models  # noqa: F401
import app.domains.parse.models  # noqa: F401
import app.domains.plan.models  # noqa: F401
import app.domains.projects.models  # noqa: F401
import app.domains.settings_ai.models  # noqa: F401
import app.domains.sources.models  # noqa: F401


@pytest.fixture(autouse=True)
def _lifespan_schema_db(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "schema.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    # 测试用 Base.metadata.create_all，无 alembic_version；关闭启动 revision 门禁
    monkeypatch.setenv("SCHEMA_REVISION_CHECK", "false")
    monkeypatch.setenv("APP_ENV", "test")
    if not (tmp_path / "files").exists():
        monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    get_settings.cache_clear()
    engine = init_db_engine()
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        fts.ensure_schema(conn)
        conn.commit()
    yield
    get_settings.cache_clear()
