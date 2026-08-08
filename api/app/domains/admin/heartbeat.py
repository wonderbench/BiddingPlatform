"""Worker 心跳文件：管理端只读可见，不引入 Redis。"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _heartbeat_path() -> Path:
    settings = get_settings()
    root = Path(settings.FILES_ROOT).resolve().parent
    return root / "worker_heartbeat.json"


def write_worker_heartbeat(*, worker_id: str) -> None:
    path = _heartbeat_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "worker_id": worker_id,
            "at": datetime.now(UTC).isoformat(),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        logger.exception("写入 worker heartbeat 失败")


def read_worker_heartbeat() -> dict | None:
    path = _heartbeat_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data
