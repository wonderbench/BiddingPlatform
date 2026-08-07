"""将当前 FastAPI app 的 OpenAPI 规范写出到仓库根目录 contracts/openapi.json。

用法（在 api/ 目录）：
  uv run python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 保证以脚本方式运行时可导入 app
_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.main import app  # noqa: E402

_REPO_ROOT = _API_ROOT.parent
_SNAPSHOT = _REPO_ROOT / "contracts" / "openapi.json"


def export_openapi(path: Path = _SNAPSHOT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    spec = app.openapi()
    path.write_text(
        json.dumps(spec, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


if __name__ == "__main__":
    out = export_openapi()
    print(f"wrote {out}")
