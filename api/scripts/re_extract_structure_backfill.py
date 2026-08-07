"""对本地库中已有 markdown_path 的项目执行「仅重抽结构」（默认 light，不调 MinerU/LLM）。

light：更新标题/目录/清单；若概况已是 LLM 整理则保留。
quality 请走 API `POST .../parse-result/re-extract` 并传 quality_tier=quality。

用法（在 api/ 目录）:
  SQLITE_PATH=../data/sqlite/bid.db FILES_ROOT=../data/files \\
    uv run python scripts/re_extract_structure_backfill.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

# 保证可从 api/ 根导入 app
os.chdir(Path(__file__).resolve().parents[1])

from app.core.config import get_settings
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job
from app.domains.parse.handlers import handle_extract_structure
from app.domains.parse.models import ParseResult


def main() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    engine = create_engine(
        f"sqlite:///{Path(settings.SQLITE_PATH).resolve()}",
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    files_root = Path(settings.FILES_ROOT)

    with SessionLocal() as db:
        rows = db.scalars(
            select(ParseResult).where(ParseResult.markdown_path.is_not(None))
        ).all()
        print(f"candidates={len(rows)} FILES_ROOT={files_root} SQLITE={settings.SQLITE_PATH}")
        for row in rows:
            md = files_root / (row.markdown_path or "")
            if not md.is_file():
                print(f"SKIP {row.project_id[:8]} missing {row.markdown_path}")
                continue
            job = Job(
                id=str(uuid4()),
                type=JobType.EXTRACT_STRUCTURE.value,
                project_id=row.project_id,
                user_id=None,
                payload_json=json.dumps(
                    {
                        "markdown_path": row.markdown_path,
                        "quality_tier": "light",
                        "preserve_scores": True,
                    },
                    ensure_ascii=False,
                ),
                status=JobStatus.RUNNING.value,
                attempts=1,
            )
            try:
                result = handle_extract_structure(db, job)
                print(
                    f"OK {row.project_id[:8]} title={result.get('title')!r} "
                    f"sections={result.get('section_count')} "
                    f"boq_chars={result.get('boq_chars')} scores={result.get('score_count')}"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"FAIL {row.project_id[:8]} {exc}")


if __name__ == "__main__":
    main()
