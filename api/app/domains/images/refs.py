"""章节正文中的图库图片引用解析与同步。"""

from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.orm import Session

from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.chapters.models import Chapter, ChapterImageRef
from app.domains.images.access import assert_gallery_image_access
from app.domains.images.errors import (
    GalleryImageNotFoundError,
    GalleryNotFoundError,
    GallerySystemReadOnlyError,
)
from app.domains.images.models import GalleryImage
from app.domains.outline.models import OutlineNode
from app.domains.projects.models import Project

# 与导出嵌图 resolver 对齐的图库鉴权 URL
GALLERY_FILE_RE = re.compile(r"/api/v1/images/images/([^/]+)/file")
MD_GALLERY_IMAGE_RE = re.compile(
    r"!\[([^\]]*)\]\(([^)]*?/api/v1/images/images/([^/]+)/file[^)]*)\)"
)


def iter_markdown_gallery_images(content_md: str) -> list[tuple[str, str, str | None]]:
    """返回 (url, image_id, alt) 列表，按正文出现顺序，同一 image_id 保留首次 alt。"""
    text = content_md or ""
    out: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    for match in MD_GALLERY_IMAGE_RE.finditer(text):
        alt_raw = (match.group(1) or "").strip()
        url = match.group(2).strip()
        image_id = match.group(3)
        if image_id in seen:
            continue
        seen.add(image_id)
        alt = alt_raw[:512] if alt_raw else None
        out.append((url, image_id, alt))
    return out


def sync_chapter_image_refs(db: Session, chapter_id: str, content_md: str) -> None:
    """按正文 Markdown 重建章节图片引用；悬空 image_id 跳过（不阻断保存）。"""
    parsed = iter_markdown_gallery_images(content_md)
    if parsed:
        ids = [image_id for _url, image_id, _alt in parsed]
        existing = set(
            db.scalars(select(GalleryImage.id).where(GalleryImage.id.in_(ids))).all()
        )
    else:
        existing = set()

    db.execute(delete(ChapterImageRef).where(ChapterImageRef.chapter_id == chapter_id))
    for _url, image_id, alt in parsed:
        if image_id not in existing:
            continue
        db.add(
            ChapterImageRef(
                id=str(uuid4()),
                chapter_id=chapter_id,
                image_id=image_id,
                alt=alt,
            )
        )
    db.flush()


def list_references_for_image(db: Session, image_id: str) -> list[dict]:
    """引用位置：项目标题 + 章节（目录节点）标题。"""
    stmt = (
        select(
            ChapterImageRef,
            Chapter,
            Project,
            OutlineNode,
        )
        .join(Chapter, Chapter.id == ChapterImageRef.chapter_id)
        .join(Project, Project.id == Chapter.project_id)
        .outerjoin(OutlineNode, OutlineNode.id == Chapter.outline_node_id)
        .where(ChapterImageRef.image_id == image_id)
        .order_by(ChapterImageRef.created_at.asc())
    )
    rows = db.execute(stmt).all()
    out: list[dict] = []
    for ref, chapter, project, node in rows:
        out.append(
            {
                "image_id": image_id,
                "chapter_id": chapter.id,
                "project_id": project.id,
                "project_title": project.title or "",
                "chapter_title": (node.title if node else "") or "",
                "alt": ref.alt,
                "created_at": ref.created_at,
            }
        )
    return out


def project_visibility_filters(user: User) -> list[ColumnElement[bool]]:
    """与 assert_project_access 同口径：worker 仅本人项目，集成令牌仅绑定项目。"""
    filters: list[ColumnElement[bool]] = []
    if user.role not in (UserRole.ADMIN.value, UserRole.VIEWER.value):
        filters.append(Project.user_id == user.id)
    bound_project_id = getattr(user, "_integration_project_id", None)
    if bound_project_id is not None:
        filters.append(Project.id == bound_project_id)
    return filters


def list_usage_locations(db: Session, user: User, image_id: str) -> list[dict]:
    """图片使用位置：仅含当前用户可访问项目，并带目录节点标题路径。"""
    stmt = (
        select(ChapterImageRef, Chapter, Project)
        .join(Chapter, Chapter.id == ChapterImageRef.chapter_id)
        .join(Project, Project.id == Chapter.project_id)
        .where(ChapterImageRef.image_id == image_id, *project_visibility_filters(user))
        .order_by(ChapterImageRef.created_at.asc())
    )
    rows = db.execute(stmt).all()
    project_ids = {project.id for _ref, _chapter, project in rows}
    nodes: dict[str, OutlineNode] = {}
    if project_ids:
        nodes = {
            node.id: node
            for node in db.scalars(
                select(OutlineNode).where(OutlineNode.project_id.in_(project_ids))
            ).all()
        }
    out: list[dict] = []
    for ref, chapter, project in rows:
        path: list[str] = []
        node = nodes.get(chapter.outline_node_id)
        while node is not None:
            path.append(node.title or "")
            node = nodes.get(node.parent_id) if node.parent_id else None
        path.reverse()
        out.append(
            {
                "image_id": image_id,
                "chapter_id": chapter.id,
                "project_id": project.id,
                "project_title": project.title or "",
                "chapter_title": path[-1] if path else "",
                "outline_path": path,
                "alt": ref.alt,
                "created_at": ref.created_at,
            }
        )
    return out


def list_references_for_images(db: Session, image_ids: list[str]) -> list[dict]:
    if not image_ids:
        return []
    stmt = (
        select(
            ChapterImageRef,
            Chapter,
            Project,
            OutlineNode,
        )
        .join(Chapter, Chapter.id == ChapterImageRef.chapter_id)
        .join(Project, Project.id == Chapter.project_id)
        .outerjoin(OutlineNode, OutlineNode.id == Chapter.outline_node_id)
        .where(ChapterImageRef.image_id.in_(image_ids))
        .order_by(ChapterImageRef.created_at.asc())
    )
    rows = db.execute(stmt).all()
    out: list[dict] = []
    for ref, chapter, project, node in rows:
        out.append(
            {
                "image_id": ref.image_id,
                "chapter_id": chapter.id,
                "project_id": project.id,
                "project_title": project.title or "",
                "chapter_title": (node.title if node else "") or "",
                "alt": ref.alt,
                "created_at": ref.created_at,
            }
        )
    return out


def classify_gallery_image_for_export(
    db: Session,
    user: User,
    files_root: Path,
    image_id: str,
) -> str | None:
    """可导出返回 None；否则返回 reason：missing / file_missing / inaccessible。"""
    try:
        row = assert_gallery_image_access(db, user, image_id, write=False)
    except GalleryImageNotFoundError:
        return "missing"
    except (GalleryNotFoundError, GallerySystemReadOnlyError, ViewerWriteForbiddenError):
        return "inaccessible"
    except Exception:
        return "inaccessible"
    if not (row.path or "").strip():
        return "file_missing"
    path = files_root / row.path
    if not path.is_file():
        return "file_missing"
    return None


def scan_export_image_issues(
    db: Session,
    user: User,
    files_root: Path,
    chapters: list[Chapter],
    titles: dict[str, str],
) -> list[dict]:
    """逐章扫描图库鉴权 URL，收集失效项。"""
    issues: list[dict] = []
    for chapter in chapters:
        title = titles.get(chapter.outline_node_id, "") or ""
        for url, image_id, _alt in iter_markdown_gallery_images(chapter.content_md or ""):
            reason = classify_gallery_image_for_export(db, user, files_root, image_id)
            if reason is None:
                continue
            issues.append(
                {
                    "chapter_id": chapter.id,
                    "chapter_title": title,
                    "image_id": image_id,
                    "url": url if url.startswith("/") else f"/api/v1/images/images/{image_id}/file",
                    "reason": reason,
                }
            )
    return issues
