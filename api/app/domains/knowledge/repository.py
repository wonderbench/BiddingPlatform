"""知识库仓储。"""

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.domains.knowledge.enums import KnowledgeScope, KnowledgeStatus
from app.domains.knowledge.models import KnowledgeItem


class KnowledgeRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_for_user(self, user_id: str) -> list[KnowledgeItem]:
        """用户自有条目 + 系统知识库（用户条目优先）。"""
        stmt = (
            select(KnowledgeItem)
            .where(
                or_(
                    KnowledgeItem.user_id == user_id,
                    KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
                )
            )
            .order_by(
                case(
                    (KnowledgeItem.scope == KnowledgeScope.SYSTEM.value, 1),
                    else_=0,
                ),
                KnowledgeItem.created_at.desc(),
            )
        )
        return list(self._db.scalars(stmt).all())

    def list_ready_titles(self, user_id: str, limit: int = 10) -> list[str]:
        return [row.title for row in self.list_ready_for_match(user_id, limit=limit)]

    def list_ready_items(self, user_id: str, limit: int = 30) -> list[KnowledgeItem]:
        return self.list_ready_for_match(user_id, limit=limit)

    def list_ready_for_match(self, user_id: str, limit: int = 30) -> list[KnowledgeItem]:
        stmt = (
            select(KnowledgeItem)
            .where(
                KnowledgeItem.status == KnowledgeStatus.READY.value,
                or_(
                    KnowledgeItem.user_id == user_id,
                    KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
                ),
            )
            .order_by(KnowledgeItem.created_at.desc())
            .limit(limit)
        )
        return list(self._db.scalars(stmt).all())

    def get_by_ids_for_match(self, ids: list[str], user_id: str) -> list[KnowledgeItem]:
        if not ids:
            return []
        stmt = select(KnowledgeItem).where(
            KnowledgeItem.id.in_(ids),
            KnowledgeItem.status == KnowledgeStatus.READY.value,
            or_(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
            ),
        )
        by_id = {row.id: row for row in self._db.scalars(stmt).all()}
        return [by_id[i] for i in ids if i in by_id]

    def get_by_id_for_user(self, item_id: str, user_id: str) -> KnowledgeItem | None:
        stmt = select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.scope == KnowledgeScope.USER.value,
        )
        return self._db.scalars(stmt).first()

    def get_visible_for_user(self, item_id: str, user_id: str) -> KnowledgeItem | None:
        """用户自有或系统预置条目（预览/详情）。"""
        stmt = select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            or_(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
            ),
        )
        return self._db.scalars(stmt).first()

    def list_system_items(self) -> list[KnowledgeItem]:
        stmt = select(KnowledgeItem).where(KnowledgeItem.scope == KnowledgeScope.SYSTEM.value)
        return list(self._db.scalars(stmt).all())

    def get_by_content_hash(self, content_hash: str) -> KnowledgeItem | None:
        stmt = select(KnowledgeItem).where(KnowledgeItem.content_hash == content_hash)
        return self._db.scalars(stmt).first()

    def get_system_by_rel_path(self, rel_path: str) -> KnowledgeItem | None:
        stmt = select(KnowledgeItem).where(
            KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
            KnowledgeItem.path == rel_path,
        )
        return self._db.scalars(stmt).first()

    def list_all(self) -> list[KnowledgeItem]:
        return list(self._db.scalars(select(KnowledgeItem)).all())

    def add(self, row: KnowledgeItem) -> KnowledgeItem:
        self._db.add(row)
        self._db.flush()
        return row

    def delete(self, row: KnowledgeItem) -> None:
        self._db.delete(row)
        self._db.flush()
