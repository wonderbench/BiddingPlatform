"""目录仓储。"""

from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.outline.models import OutlineDirection, OutlineNode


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

    def get_node(self, project_id: str, node_id: str) -> OutlineNode | None:
        row = self._db.get(OutlineNode, node_id)
        if row is None or row.project_id != project_id:
            return None
        return row

    def replace_all(self, project_id: str, nodes: list[OutlineNode]) -> None:
        self._db.execute(delete(OutlineNode).where(OutlineNode.project_id == project_id))
        for node in nodes:
            self._db.add(node)
        self._db.flush()

    def list_directions(self, project_id: str) -> list[OutlineDirection]:
        stmt = (
            select(OutlineDirection)
            .where(OutlineDirection.project_id == project_id)
            .order_by(OutlineDirection.sort.asc())
        )
        return list(self._db.scalars(stmt).all())

    def replace_directions(self, project_id: str, rows: list[OutlineDirection]) -> None:
        self._db.execute(delete(OutlineDirection).where(OutlineDirection.project_id == project_id))
        for row in rows:
            self._db.add(row)
        self._db.flush()

    def get_direction(self, project_id: str, direction_id: str) -> OutlineDirection | None:
        row = self._db.get(OutlineDirection, direction_id)
        if row is None or row.project_id != project_id:
            return None
        return row

    def delete_direction(self, project_id: str, direction_id: str) -> bool:
        row = self.get_direction(project_id, direction_id)
        if row is None:
            return False
        self._db.delete(row)
        self._db.flush()
        # 删除后按当前顺序重编号，避免 sort 空洞
        remaining = self.list_directions(project_id)
        for idx, item in enumerate(remaining):
            item.sort = idx
        self._db.flush()
        return True

    def delete_descendants_of(self, project_id: str, root_id: str) -> None:
        flat = self.list_flat(project_id)
        children_map: dict[str, list[str]] = {}
        for node in flat:
            if node.parent_id:
                children_map.setdefault(node.parent_id, []).append(node.id)
        to_delete: list[str] = []
        stack = list(children_map.get(root_id, []))
        while stack:
            nid = stack.pop()
            to_delete.append(nid)
            stack.extend(children_map.get(nid, []))
        if to_delete:
            self._db.execute(delete(OutlineNode).where(OutlineNode.id.in_(to_delete)))

    def add_nodes(self, nodes: list[OutlineNode]) -> None:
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

    @staticmethod
    def dumps_write_meta(meta: dict | None) -> str | None:
        if meta is None:
            return None
        return json.dumps(meta, ensure_ascii=False)

    @staticmethod
    def loads_write_meta(raw: str | None) -> dict | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            return None
        return None
