"""系统图库扫描注册（FILES_ROOT/galleries/_system，不入库 git）。

部署时将本地草稿 asset/图片库资产/{分类}/*.png 复制到 FILES_ROOT/galleries/_system/{分类}/。
启动幂等扫描：按相对路径 upsert，磁盘已删则 prune DB 行（不删用户图）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.images.enums import GalleryImageStatus, GalleryScope
from app.domains.images.models import GalleryImage, ImageGallery
from app.domains.images.repository import ImageGalleryRepository

logger = logging.getLogger(__name__)

SYSTEM_REL_DIR = "galleries/_system"
SYSTEM_GALLERY_NAME = "系统图库"
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def system_gallery_dir(files_root: Path | None = None) -> Path:
    root = files_root if files_root is not None else Path(get_settings().FILES_ROOT)
    return root / SYSTEM_REL_DIR


def scan_and_register_system_gallery(db: Session) -> dict[str, int]:
    """扫描系统图目录并幂等注册；异常只记日志，不阻断启动。"""
    stats = {
        "scanned": 0,
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "pruned": 0,
        "errors": 0,
    }
    try:
        files_root = Path(get_settings().FILES_ROOT)
        system_dir = system_gallery_dir(files_root)
        system_dir.mkdir(parents=True, exist_ok=True)
        repo = ImageGalleryRepository(db)
        gallery = _ensure_system_gallery(repo)

        paths: list[Path] = []
        for path in sorted(system_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in _IMAGE_EXTS:
                paths.append(path.resolve())

        seen_rels: set[str] = set()
        for path in paths:
            stats["scanned"] += 1
            try:
                rel = _register_one(db, repo, files_root, gallery, path, stats)
                if rel:
                    seen_rels.add(rel)
            except Exception:
                stats["errors"] += 1
                logger.exception("注册系统图片失败: %s", path)

        for row in repo.list_system_images():
            if row.path in seen_rels:
                continue
            repo.delete_image(row)
            stats["pruned"] += 1

        logger.info(
            "系统图库扫描完成 scanned=%s created=%s updated=%s skipped=%s pruned=%s errors=%s",
            stats["scanned"],
            stats["created"],
            stats["updated"],
            stats["skipped"],
            stats["pruned"],
            stats["errors"],
        )
    except Exception:
        stats["errors"] += 1
        logger.exception("系统图库扫描异常")
    return stats


def _ensure_system_gallery(repo: ImageGalleryRepository) -> ImageGallery:
    existing = repo.get_system_gallery()
    if existing is not None:
        if existing.name != SYSTEM_GALLERY_NAME:
            existing.name = SYSTEM_GALLERY_NAME
        return existing
    row = ImageGallery(
        id=str(uuid4()),
        user_id=None,
        name=SYSTEM_GALLERY_NAME,
        scope=GalleryScope.SYSTEM.value,
    )
    return repo.add_gallery(row)


def _register_one(
    db: Session,
    repo: ImageGalleryRepository,
    files_root: Path,
    gallery: ImageGallery,
    path: Path,
    stats: dict[str, int],
) -> str | None:
    try:
        rel = str(path.relative_to(files_root.resolve()))
    except ValueError:
        rel = f"{SYSTEM_REL_DIR}/{path.name}"

    category = _category_from_rel(rel)
    # 展示名用 stem，便于与目录.txt 设备名、撰写关键词对齐
    name = (path.stem or path.name)[:512]
    size = path.stat().st_size

    existing = repo.get_system_image_by_path(rel)
    if existing is not None:
        changed = False
        if existing.name != name:
            existing.name = name
            changed = True
        if existing.category != category:
            existing.category = category
            changed = True
        if existing.size != size:
            existing.size = size
            changed = True
        if existing.status != GalleryImageStatus.READY.value:
            existing.status = GalleryImageStatus.READY.value
            changed = True
        if existing.gallery_id != gallery.id:
            existing.gallery_id = gallery.id
            changed = True
        if changed:
            db.flush()
            stats["updated"] += 1
        else:
            stats["skipped"] += 1
        return rel

    row = GalleryImage(
        id=str(uuid4()),
        gallery_id=gallery.id,
        user_id=None,
        name=name,
        path=rel,
        size=size,
        status=GalleryImageStatus.READY.value,
        category=category,
    )
    repo.add_image(row)
    stats["created"] += 1
    return rel


def _category_from_rel(rel: str) -> str | None:
    """galleries/_system/{category}/file.png → category；直接放根目录则无分类。"""
    parts = Path(rel).parts
    # ('galleries', '_system', '沥青', '针入度仪.png')
    if len(parts) >= 4 and parts[0] == "galleries" and parts[1] == "_system":
        return parts[2][:64]
    return None
