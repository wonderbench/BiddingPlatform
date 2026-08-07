"""重建知识库 FTS5 索引。

用法（在 api/ 目录）：
  uv run python scripts/rebuild_knowledge_fts.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.core.config import get_settings
from app.core.db import get_session_factory, init_db_engine
from app.domains.knowledge import fts
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.repository import KnowledgeRepository


def main() -> int:
    init_db_engine()
    files_root = Path(get_settings().FILES_ROOT)
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        items = KnowledgeRepository(db).list_all()
        count = fts.rebuild_all(
            db,
            items,
            resolve_body=lambda item: resolve_item_body(files_root, item),
        )
        db.commit()
    print(f"rebuilt knowledge_fts rows={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
