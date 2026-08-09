"""系统知识库扫描注册（FILES_ROOT/knowledge/_system，不入库 git）。"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.categorize import infer_category, load_category_map
from app.domains.knowledge.enums import KnowledgeEnrichStatus, KnowledgeScope, KnowledgeStatus
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository

logger = logging.getLogger(__name__)

SYSTEM_REL_DIR = "knowledge/_system"
_TEXT_GLOBS = ("*.md", "*.markdown", "*.txt")
_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def system_knowledge_dir(files_root: Path | None = None) -> Path:
    root = files_root if files_root is not None else Path(get_settings().FILES_ROOT)
    return root / SYSTEM_REL_DIR


def title_from_text_file(path: Path) -> str:
    """优先取文内首个 ATX H1，否则文件名 stem。"""
    stem = path.stem[:255] or path.name[:255]
    try:
        # utf-8-sig 兼容带 BOM 的语料，避免 H1 正则被 BOM 卡住
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return stem
    match = _H1_RE.search(text)
    if not match:
        return stem
    title = match.group(1).strip()
    # 去掉常见尾部锚点标记
    title = re.sub(r"\s*\{[^}]*\}\s*$", "", title).strip()
    return (title[:255] if title else stem)


def scan_and_register_system_knowledge(db: Session) -> dict[str, int]:
    """扫描系统知识目录并幂等注册；异常只记日志，不阻断启动。"""
    stats = {
        "scanned": 0,
        "created": 0,
        "skipped": 0,
        "updated": 0,
        "pruned": 0,
        "errors": 0,
    }
    try:
        files_root = Path(get_settings().FILES_ROOT)
        system_dir = system_knowledge_dir(files_root)
        system_dir.mkdir(parents=True, exist_ok=True)
        fts.ensure_schema(db)
        repo = KnowledgeRepository(db)
        category_map = load_category_map(system_dir)

        paths: list[Path] = []
        for pattern in _TEXT_GLOBS:
            paths.extend(system_dir.rglob(pattern))
        # 跳过映射旁路文件
        paths = sorted(
            {
                p.resolve()
                for p in paths
                if p.is_file() and p.name != "_categories.json"
            }
        )

        seen_rels: set[str] = set()
        for path in paths:
            stats["scanned"] += 1
            try:
                rel = _register_one(db, repo, files_root, path, stats, category_map)
                if rel:
                    seen_rels.add(rel)
            except Exception:
                stats["errors"] += 1
                logger.exception("注册系统知识失败: %s", path)

        # 磁盘已删的系统条目：清 DB + FTS，避免残留
        for row in repo.list_system_items():
            if row.path in seen_rels:
                continue
            fts.delete_item(db, row.id)
            chunking.delete_item_chunks(db, row.id)
            repo.delete(row)
            stats["pruned"] += 1

        logger.info(
            "系统知识库扫描完成 scanned=%s created=%s updated=%s skipped=%s pruned=%s errors=%s",
            stats["scanned"],
            stats["created"],
            stats["updated"],
            stats["skipped"],
            stats["pruned"],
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
    category_map: dict[str, str],
) -> str:
    data = path.read_bytes()
    content_hash = hashlib.sha256(data).hexdigest()
    try:
        rel = str(path.relative_to(files_root))
    except ValueError:
        rel = f"{SYSTEM_REL_DIR}/{path.name}"

    title = title_from_text_file(path)
    category = infer_category(
        rel=rel,
        filename=path.name,
        title=title,
        mapping=category_map,
    )

    existing = repo.get_by_content_hash(content_hash)
    if existing is not None and existing.scope == KnowledgeScope.SYSTEM.value:
        changed = False
        if existing.path != rel:
            existing.path = rel
            changed = True
        if existing.title != title:
            existing.title = title
            changed = True
        if existing.category != category:
            existing.category = category
            changed = True
        if changed:
            db.flush()
            body = resolve_item_body(files_root, existing)
            chunking.index_item_text(db, existing, body=body)
            stats["updated"] += 1
        else:
            stats["skipped"] += 1
        return rel

    by_path = repo.get_system_by_rel_path(rel)
    if by_path is not None:
        by_path.content_hash = content_hash
        by_path.title = title
        by_path.category = category
        by_path.status = KnowledgeStatus.READY.value
        by_path.size = len(data)
        db.flush()
        body = resolve_item_body(files_root, by_path)
        chunking.index_item_text(db, by_path, body=body)
        stats["updated"] += 1
        return rel

    row = KnowledgeItem(
        id=str(uuid4()),
        user_id=None,
        title=title,
        path=rel,
        status=KnowledgeStatus.READY.value,
        enrich_status=KnowledgeEnrichStatus.READY.value,
        scope=KnowledgeScope.SYSTEM.value,
        category=category,
        content_hash=content_hash,
        size=len(data),
    )
    repo.add(row)
    body = resolve_item_body(files_root, row)
    chunking.index_item_text(db, row, body=body)
    stats["created"] += 1
    return rel
