"""目录仓储。"""

from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.outline.models import OutlineNode


class OutlineRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_flat(self, project_id: str) -> list[OutlineNode]:
        stmt = (
            select(OutlineNode)
            .where(OutlineNode.project_id == project_id)
            .order_by(OutlineNode.sort.asc(), OutlineNode.level.asc())
        )
        return list(self._db.scalars(stmt).all())

    def replace_all(self, project_id: str, nodes: list[OutlineNode]) -> None:
        self._db.execute(delete(OutlineNode).where(OutlineNode.project_id == project_id))
        for node in nodes:
            self._db.add(node)
        self._db.flush()

    @staticmethod
    def dumps_score_refs(refs: list[str] | None) -> str | None:
        if refs is None:
            return None
        return json.dumps(refs, ensure_ascii=False)

    @staticmethod
    def loads_score_refs(raw: str | None) -> list[str] | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return [str(x) for x in data]
        except json.JSONDecodeError:
            return None
        return None
