"""存储完整性：库有记录但文件缺失时可见。"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import FilePathEscapeError, resolve_stored_path
from app.domains.export.models import Export
from app.domains.knowledge.models import KnowledgeItem
from app.domains.parse.models import ParseResult
from app.domains.sources.models import SourceFile
from app.domains.images.models import DiagramProject, GalleryImage

logger = logging.getLogger(__name__)


@dataclass
class MissingFileIssue:
    kind: str
    record_id: str
    project_id: str | None
    path: str


@dataclass
class IntegrityReport:
    checked: int
    missing: list[MissingFileIssue]

    def to_dict(self) -> dict:
        return {
            "checked": self.checked,
            "missing_count": len(self.missing),
            "missing": [asdict(m) for m in self.missing],
        }


def _resolve(files_root: Path, raw: str) -> Path:
    try:
        return resolve_stored_path(files_root, raw)
    except FilePathEscapeError:
        # 越界路径视为缺失，进入完整性报告而非按任意绝对路径读取
        return files_root / "__escaped__"


def scan_storage_integrity(db: Session, *, files_root: Path | None = None) -> IntegrityReport:
    root = files_root or Path(get_settings().FILES_ROOT)
    missing: list[MissingFileIssue] = []
    checked = 0

    for row in db.scalars(select(SourceFile)).all():
        checked += 1
        path = _resolve(root, row.path)
        if not path.is_file():
            missing.append(
                MissingFileIssue(
                    kind="source",
                    record_id=row.id,
                    project_id=row.project_id,
                    path=str(path),
                )
            )

    for row in db.scalars(select(ParseResult)).all():
        if not row.markdown_path:
            continue
        checked += 1
        path = _resolve(root, row.markdown_path)
        if not path.is_file():
            missing.append(
                MissingFileIssue(
                    kind="parse_markdown",
                    record_id=row.project_id,
                    project_id=row.project_id,
                    path=str(path),
                )
            )

    for row in db.scalars(select(Export)).all():
        if not row.path:
            continue
        checked += 1
        path = _resolve(root, row.path)
        if not path.is_file():
            missing.append(
                MissingFileIssue(
                    kind="export",
                    record_id=row.id,
                    project_id=row.project_id,
                    path=str(path),
                )
            )

    for row in db.scalars(select(KnowledgeItem)).all():
        for kind, raw in (("knowledge", row.path), ("knowledge_md", row.parsed_md_path)):
            if not raw:
                continue
            checked += 1
            path = _resolve(root, raw)
            if not path.is_file():
                missing.append(
                    MissingFileIssue(
                        kind=kind,
                        record_id=row.id,
                        project_id=None,
                        path=str(path),
                    )
                )

    for row in db.scalars(select(GalleryImage)).all():
        checked += 1
        path = _resolve(root, row.path)
        if not path.is_file():
            missing.append(
                MissingFileIssue(
                    kind="gallery_image",
                    record_id=row.id,
                    project_id=None,
                    path=str(path),
                )
            )

    for row in db.scalars(select(DiagramProject)).all():
        if not row.source_path:
            continue
        checked += 1
        path = _resolve(root, row.source_path)
        if not path.is_file():
            missing.append(
                MissingFileIssue(
                    kind="diagram_source",
                    record_id=row.id,
                    project_id=None,
                    path=str(path),
                )
            )

    return IntegrityReport(checked=checked, missing=missing)


def log_storage_integrity(db: Session) -> IntegrityReport:
    report = scan_storage_integrity(db)
    if report.missing:
        logger.warning(
            "存储完整性：检查 %s 项，缺失 %s 项（详见 /api/v1/admin/storage-integrity）",
            report.checked,
            len(report.missing),
        )
        for issue in report.missing[:20]:
            logger.warning(
                "缺失文件 kind=%s id=%s project=%s path=%s",
                issue.kind,
                issue.record_id,
                issue.project_id,
                issue.path,
            )
    else:
        logger.info("存储完整性：检查 %s 项，无缺失", report.checked)
    return report
