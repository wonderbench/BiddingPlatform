"""重建知识库 chunk 表与 chunk 级 FTS5 索引（幂等，不写入 Alembic）。

用法（在 api/ 目录）：
  uv run python scripts/rebuild_knowledge_chunks.py

仅处理 status=ready 的条目；原文件 / parsed_md 仍是正式来源，chunk 为可重建派生数据。
条目级 knowledge_fts 仍由 scripts/rebuild_knowledge_fts.py 维护（列表检索过渡期双索引）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory, init_db_engine
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.enums import KnowledgeStatus
from app.domains.knowledge.models import KnowledgeItem


def main() -> int:
    init_db_engine()
    files_root = Path(get_settings().FILES_ROOT)
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        fts.ensure_chunk_schema(db)
        items = list(
            db.scalars(
                select(KnowledgeItem).where(KnowledgeItem.status == KnowledgeStatus.READY.value)
            ).all()
        )
        count = chunking.rebuild_all_ready_chunks(db, items, files_root=files_root)
        db.commit()
    print(f"rebuilt knowledge_chunks total_chunks={count} items={len(items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
