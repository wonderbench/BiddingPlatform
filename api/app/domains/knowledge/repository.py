"""知识库仓储。"""

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.domains.knowledge.enums import UNCATEGORIZED, KnowledgeScope, KnowledgeStatus
from app.domains.knowledge.models import KnowledgeItem


class KnowledgeRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_for_user(
        self,
        user_id: str,
        *,
        scope: str | None = None,
        category: str | None = None,
        status: str | None = None,
        ids: list[str] | None = None,
    ) -> list[KnowledgeItem]:
        """用户自有 + 系统知识；可按空间/类目/状态/ID 集合过滤。"""
        visibility = or_(
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
        )
        stmt = select(KnowledgeItem).where(visibility)

        scope_key = (scope or "").strip()
        if scope_key == KnowledgeScope.SYSTEM.value:
            stmt = stmt.where(KnowledgeItem.scope == KnowledgeScope.SYSTEM.value)
        elif scope_key == KnowledgeScope.USER.value:
            stmt = stmt.where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.scope == KnowledgeScope.USER.value,
            )

        cat = (category or "").strip()
        if cat == UNCATEGORIZED:
            stmt = stmt.where(KnowledgeItem.category.is_(None))
        elif cat:
            stmt = stmt.where(KnowledgeItem.category == cat)

        st = (status or "").strip()
        if st:
            stmt = stmt.where(KnowledgeItem.status == st)

        if ids is not None:
            if not ids:
                return []
            stmt = stmt.where(KnowledgeItem.id.in_(ids))

        stmt = stmt.order_by(
            case(
                (KnowledgeItem.scope == KnowledgeScope.SYSTEM.value, 1),
                else_=0,
            ),
            KnowledgeItem.created_at.desc(),
        )
        rows = list(self._db.scalars(stmt).all())
        if ids is not None:
            # 保持 FTS 召回顺序
            by_id = {r.id: r for r in rows}
            return [by_id[i] for i in ids if i in by_id]
        return rows

    def facet_counts(self, user_id: str) -> tuple[dict[str, int], dict[str, int]]:
        """可见范围内的 scope / category 计数（含 uncategorized）。"""
        visibility = or_(
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.scope == KnowledgeScope.SYSTEM.value,
        )
        scope_rows = self._db.execute(
            select(KnowledgeItem.scope, func.count())
            .where(visibility)
            .group_by(KnowledgeItem.scope)
        ).all()
        scopes = {str(k): int(v) for k, v in scope_rows if k}

        cat_rows = self._db.execute(
            select(KnowledgeItem.category, func.count())
            .where(visibility)
            .group_by(KnowledgeItem.category)
        ).all()
        categories: dict[str, int] = {}
        for key, cnt in cat_rows:
            label = UNCATEGORIZED if key is None else str(key)
            categories[label] = categories.get(label, 0) + int(cnt)
        return scopes, categories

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
