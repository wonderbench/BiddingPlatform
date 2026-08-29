"""同项目多源：主招文 + 补遗 Markdown 拼入解析文本。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.sources.enums import SourceKind
from app.domains.sources.models import SourceFile

_MD_EXT = {".md", ".markdown", ".txt"}


def merge_addendum_markdown(
    db: Session,
    project_id: str,
    files_root: Path,
    primary_text: str,
    *,
    skip_source_id: str | None = None,
) -> str:
    """把 kind=addendum 的文本类源文件接到主招文后，供结构抽取使用。"""
    rows = list(
        db.scalars(
            select(SourceFile).where(
                SourceFile.project_id == project_id,
                SourceFile.kind == SourceKind.ADDENDUM.value,
            )
        )
    )
    parts = [primary_text]
    for row in rows:
        if skip_source_id and row.id == skip_source_id:
            continue
        path = files_root / row.path
        if path.suffix.lower() not in _MD_EXT or not path.is_file():
            continue
        extra = path.read_text(encoding="utf-8", errors="replace").strip()
        if extra:
            parts.append(f"\n\n# 补遗 {row.original_name}\n\n{extra}")
    return "\n".join(parts) if len(parts) > 1 else primary_text
