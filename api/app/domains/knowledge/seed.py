"""系统知识库扫描注册（FILES_ROOT/knowledge/_system，不入库 git）。"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge import fts
from app.domains.knowledge.enums import KnowledgeScope, KnowledgeStatus
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository

logger = logging.getLogger(__name__)

SYSTEM_REL_DIR = "knowledge/_system"
_TEXT_GLOBS = ("*.md", "*.markdown", "*.txt")


def system_knowledge_dir(files_root: Path | None = None) -> Path:
    root = files_root if files_root is not None else Path(get_settings().FILES_ROOT)
    return root / SYSTEM_REL_DIR


def scan_and_register_system_knowledge(db: Session) -> dict[str, int]:
    """扫描系统知识目录并幂等注册；异常只记日志，不阻断启动。"""
    stats = {"scanned": 0, "created": 0, "skipped": 0, "updated": 0, "errors": 0}
    try:
        files_root = Path(get_settings().FILES_ROOT)
        system_dir = system_knowledge_dir(files_root)
        system_dir.mkdir(parents=True, exist_ok=True)
        fts.ensure_schema(db)
        repo = KnowledgeRepository(db)

        paths: list[Path] = []
        for pattern in _TEXT_GLOBS:
            paths.extend(system_dir.rglob(pattern))
        paths = sorted({p.resolve() for p in paths if p.is_file()})

        for path in paths:
            stats["scanned"] += 1
            try:
                _register_one(db, repo, files_root, path, stats)
            except Exception:
                stats["errors"] += 1
                logger.exception("注册系统知识失败: %s", path)

        logger.info(
            "系统知识库扫描完成 scanned=%s created=%s updated=%s skipped=%s errors=%s",
            stats["scanned"],
            stats["created"],
            stats["updated"],
            stats["skipped"],
            stats["errors"],
        )
    except Exception:
        stats["errors"] += 1
        logger.exception("系统知识库扫描异常")
    return stats


def _register_one(
    db: Session,
    repo: KnowledgeRepository,
    files_root: Path,
    path: Path,
    stats: dict[str, int],
) -> None:
    data = path.read_bytes()
    content_hash = hashlib.sha256(data).hexdigest()
    try:
        rel = str(path.relative_to(files_root))
    except ValueError:
        rel = f"{SYSTEM_REL_DIR}/{path.name}"

    existing = repo.get_by_content_hash(content_hash)
    if existing is not None and existing.scope == KnowledgeScope.SYSTEM.value:
        changed = False
        if existing.path != rel:
            existing.path = rel
            changed = True
        title = path.stem[:255]
        if existing.title != title:
            existing.title = title
            changed = True
        if changed:
            db.flush()
            body = resolve_item_body(files_root, existing)
            fts.upsert_item(db, existing.id, existing.title, existing.keywords, body)
            stats["updated"] += 1
        else:
            stats["skipped"] += 1
        return

    by_path = repo.get_system_by_rel_path(rel)
    if by_path is not None:
        by_path.content_hash = content_hash
        by_path.title = path.stem[:255]
        by_path.status = KnowledgeStatus.READY.value
        by_path.size = len(data)
        db.flush()
        body = resolve_item_body(files_root, by_path)
        fts.upsert_item(db, by_path.id, by_path.title, by_path.keywords, body)
        stats["updated"] += 1
        return

    row = KnowledgeItem(
        id=str(uuid4()),
        user_id=None,
        title=path.stem[:255],
        path=rel,
        status=KnowledgeStatus.READY.value,
        scope=KnowledgeScope.SYSTEM.value,
        content_hash=content_hash,
        size=len(data),
    )
    repo.add(row)
    body = resolve_item_body(files_root, row)
    fts.upsert_item(db, row.id, row.title, row.keywords, body)
    stats["created"] += 1
