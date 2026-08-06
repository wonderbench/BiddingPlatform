"""章节仓储。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.outline.models import OutlineNode


def leaf_outline_nodes(flat: list[OutlineNode]) -> list[OutlineNode]:
    """无子节点的目录项视为可撰写叶子章节。"""
    parent_ids = {n.parent_id for n in flat if n.parent_id}
    has_child = {pid for pid in parent_ids if pid}
    return [n for n in flat if n.id not in has_child]


class ChapterRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_for_project(self, project_id: str) -> list[Chapter]:
        stmt = (
            select(Chapter)
            .where(Chapter.project_id == project_id)
            .order_by(Chapter.updated_at.asc())
        )
        return list(self._db.scalars(stmt).all())

    def get_for_project(self, project_id: str, chapter_id: str) -> Chapter | None:
        stmt = select(Chapter).where(
            Chapter.id == chapter_id,
            Chapter.project_id == project_id,
        )
        return self._db.scalars(stmt).first()

    def get_by_outline_node(self, project_id: str, outline_node_id: str) -> Chapter | None:
        stmt = select(Chapter).where(
            Chapter.project_id == project_id,
            Chapter.outline_node_id == outline_node_id,
        )
        return self._db.scalars(stmt).first()

    def list_by_ids(self, project_id: str, chapter_ids: list[str]) -> list[Chapter]:
        if not chapter_ids:
            return []
        stmt = select(Chapter).where(
            Chapter.project_id == project_id,
            Chapter.id.in_(chapter_ids),
        )
        return list(self._db.scalars(stmt).all())

    def list_by_outline_nodes(self, project_id: str, node_ids: list[str]) -> list[Chapter]:
        if not node_ids:
            return []
        stmt = select(Chapter).where(
            Chapter.project_id == project_id,
            Chapter.outline_node_id.in_(node_ids),
        )
        return list(self._db.scalars(stmt).all())

    def ensure_for_leaves(self, project_id: str, leaves: list[OutlineNode]) -> list[Chapter]:
        existing = {c.outline_node_id: c for c in self.list_for_project(project_id)}
        created: list[Chapter] = []
        for node in leaves:
            if node.id in existing:
                continue
            row = Chapter(
                id=str(uuid4()),
                project_id=project_id,
                outline_node_id=node.id,
                content_md="",
                status=ChapterStatus.EMPTY.value,
                version=1,
            )
            self._db.add(row)
            created.append(row)
        if created:
            self._db.flush()
        return self.list_for_project(project_id)
