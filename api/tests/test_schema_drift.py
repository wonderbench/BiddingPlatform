"""ORM 模型与 Alembic 迁移结果一致：测试用 create_all 才能代表生产约束。"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings

API_ROOT = Path(__file__).resolve().parents[1]


def test_alembic_head_matches_orm_metadata(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "drift.db"))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    get_settings.cache_clear()
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))

    command.upgrade(cfg, "head")
    # 有差异时 check 抛 CommandError，信息列出具体漂移项
    command.check(cfg)
