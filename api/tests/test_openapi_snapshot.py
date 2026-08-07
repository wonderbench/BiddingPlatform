"""OpenAPI 快照漂移检查：路由/请求体变更须同步更新 contracts/openapi.json。"""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app

_SNAPSHOT = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"


def test_openapi_matches_committed_snapshot() -> None:
    assert _SNAPSHOT.is_file(), (
        f"缺少 OpenAPI 快照 {_SNAPSHOT}；请先运行: "
        "cd api && uv run python scripts/export_openapi.py"
    )
    committed = json.loads(_SNAPSHOT.read_text(encoding="utf-8"))
    live = app.openapi()
    # 与导出脚本一致：sort_keys 序列化后再比对，避免 key 顺序抖动
    live_normalized = json.loads(json.dumps(live, sort_keys=True, ensure_ascii=False))
    committed_normalized = json.loads(
        json.dumps(committed, sort_keys=True, ensure_ascii=False)
    )
    assert live_normalized == committed_normalized, (
        "OpenAPI 与 contracts/openapi.json 不一致。"
        "请审查契约 diff 后执行: cd api && uv run python scripts/export_openapi.py"
    )
