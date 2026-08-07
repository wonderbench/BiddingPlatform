"""知识库仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.knowledge.models import KnowledgeItem


class KnowledgeRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_for_user(self, user_id: str) -> list[KnowledgeItem]:
        stmt = (
            select(KnowledgeItem)
            .where(KnowledgeItem.user_id == user_id)
            .order_by(KnowledgeItem.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def list_ready_titles(self, user_id: str, limit: int = 10) -> list[str]:
        return [row.title for row in self.list_ready_items(user_id, limit=limit)]

    def list_ready_items(self, user_id: str, limit: int = 30) -> list[KnowledgeItem]:
        stmt = (
            select(KnowledgeItem)
            .where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.status == "ready",
            )
            .order_by(KnowledgeItem.created_at.desc())
            .limit(limit)
        )
        return list(self._db.scalars(stmt).all())

    def get_by_id_for_user(self, item_id: str, user_id: str) -> KnowledgeItem | None:
        stmt = select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.user_id == user_id,
        )
        return self._db.scalars(stmt).first()

    def add(self, row: KnowledgeItem) -> KnowledgeItem:
        self._db.add(row)
        self._db.flush()
        return row

    def delete(self, row: KnowledgeItem) -> None:
        self._db.delete(row)
        self._db.flush()
