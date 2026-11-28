"""健康检查。"""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db, get_engine
from app.core.response import ApiResponse, success
from app.core.schema_revision import alembic_head_revision, db_current_revision
from app.schemas.health import HealthData

router = APIRouter()


def _check_files_root_writable(files_root: Path) -> bool:
    try:
        files_root.mkdir(parents=True, exist_ok=True)
        probe = files_root / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


@router.get("/health", response_model=ApiResponse[HealthData])
def health_check(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    sqlite_reachable = False
    try:
        db.execute(text("SELECT 1"))
        sqlite_reachable = True
    except Exception:
        sqlite_reachable = False

    files_root = Path(settings.FILES_ROOT)
    files_writable = _check_files_root_writable(files_root)

    schema_ok: bool | None = None
    try:
        engine = get_engine()
        cur = db_current_revision(engine)
        head = alembic_head_revision()
        if cur is None:
            schema_ok = None
        else:
            schema_ok = cur == head
    except Exception:
        schema_ok = None

    disk_free_mb: float | None = None
    try:
        usage = shutil.disk_usage(str(files_root if files_root.exists() else Path.cwd()))
        disk_free_mb = round(usage.free / (1024 * 1024), 1)
    except OSError:
        disk_free_mb = None

    ok = sqlite_reachable and files_writable
    if schema_ok is False:
        ok = False
    status = "ok" if ok else "degraded"
    data = HealthData(
        status=status,
        sqlite_reachable=sqlite_reachable,
        files_root_writable=files_writable,
        sqlite_path=settings.SQLITE_PATH,
        app_env=settings.APP_ENV,
        schema_ok=schema_ok,
        disk_free_mb=disk_free_mb,
    )
    return success(data=data.model_dump())
