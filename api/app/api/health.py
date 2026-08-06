"""健康检查。"""

from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import success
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


@router.get("/health")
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

    status = "ok" if sqlite_reachable and files_writable else "degraded"
    data = HealthData(
        status=status,
        sqlite_reachable=sqlite_reachable,
        files_root_writable=files_writable,
        sqlite_path=settings.SQLITE_PATH,
        app_env=settings.APP_ENV,
    )
    return success(data=data.model_dump())
