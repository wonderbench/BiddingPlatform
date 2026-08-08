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
        """兼容旧调用：无正文冲突时按稳定 id upsert；有正文的删除目标会抛 409。"""
        self.upsert_tree(project_id, nodes, allow_delete_with_chapters=False)

    def upsert_tree(
        self,
        project_id: str,
        nodes: list[OutlineNode],
        *,
        allow_delete_with_chapters: bool = False,
    ) -> None:
        """按 node.id 更新/插入；仅删除不在新树中的节点。

        若待删节点挂有章节正文且未显式允许，抛 OutlineNodeDeleteBlockedError，
        避免 CASCADE 误删正式稿。
        """
        from app.domains.chapters.models import Chapter
        from app.domains.outline.errors import OutlineNodeDeleteBlockedError

        existing = {n.id: n for n in self.list_flat(project_id)}
        incoming_ids = {n.id for n in nodes}
        to_delete = [nid for nid in existing if nid not in incoming_ids]

        if to_delete:
            chapters = list(
                self._db.scalars(
                    select(Chapter).where(
                        Chapter.project_id == project_id,
                        Chapter.outline_node_id.in_(to_delete),
                    )
                ).all()
            )
            blocked = [c.outline_node_id for c in chapters if (c.content_md or "").strip()]
            if blocked and not allow_delete_with_chapters:
                raise OutlineNodeDeleteBlockedError(
                    f"以下目录节点仍有正文，禁止删除：{', '.join(blocked[:5])}"
                    + ("…" if len(blocked) > 5 else "")
                )
            self._db.execute(delete(OutlineNode).where(OutlineNode.id.in_(to_delete)))

        for node in nodes:
            old = existing.get(node.id)
            if old is None:
                self._db.add(node)
                continue
            # 原地更新，保留同一主键，章节外键不受影响
            old.parent_id = node.parent_id
            old.title = node.title
            old.level = node.level
            old.target_words = node.target_words
            old.word_length_basis = node.word_length_basis
            old.sort = node.sort
            old.score_refs_json = node.score_refs_json
            old.write_meta_json = node.write_meta_json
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

    def delete_descendants_of(
        self,
        project_id: str,
        root_id: str,
        *,
        allow_delete_with_chapters: bool = False,
    ) -> None:
        """硬删 root 下全部后代。默认若挂有非空正文则 409，与 upsert_tree 同口径。"""
        from app.domains.chapters.models import Chapter
        from app.domains.outline.errors import OutlineNodeDeleteBlockedError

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
        if not to_delete:
            return
        chapters = list(
            self._db.scalars(
                select(Chapter).where(
                    Chapter.project_id == project_id,
                    Chapter.outline_node_id.in_(to_delete),
                )
            ).all()
        )
        blocked = [c.outline_node_id for c in chapters if (c.content_md or "").strip()]
        if blocked and not allow_delete_with_chapters:
            raise OutlineNodeDeleteBlockedError(
                f"以下目录节点仍有正文，禁止删除：{', '.join(blocked[:5])}"
                + ("…" if len(blocked) > 5 else "")
            )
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
