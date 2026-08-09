"""知识引用策略：读写、校验、写作路径有效策略解析。"""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.knowledge.enums import (
    OutlineNodeKnowledgeMode,
    ProjectKnowledgeMode,
    KnowledgeStatus,
)
from app.domains.knowledge.errors import (
    KnowledgePolicyInvalidError,
    KnowledgeReferenceInvalidError,
    KnowledgeReferenceNotReadyError,
)
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository
from app.domains.knowledge.schemas import OutlineNodeKnowledgePolicy, ProjectKnowledgePolicy
from app.domains.outline.models import OutlineNode, OutlineNodeKnowledgeRef
from app.domains.projects.access import assert_project_access
from app.domains.projects.models import Project, ProjectKnowledgeRef


@dataclass(frozen=True)
class EffectiveKnowledgePolicy:
    """写作路径最终生效策略（已解析 inherit）。"""

    mode: str  # auto | selected | none
    knowledge_ids: list[str]
    # 证据用：project_selected / node_selected / auto / none
    retrieval_mode: str = "auto"


def _dumps_knowledge_ids(ids: list[str]) -> str | None:
    cleaned = [str(x).strip() for x in ids if str(x).strip()]
    if not cleaned:
        return None
    return json.dumps(cleaned, ensure_ascii=False)


def _loads_knowledge_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if str(x).strip()]


def _strip_write_meta_knowledge_ids(meta: dict | None) -> dict | None:
    """整树保存时剔除 knowledge_ids，避免覆盖策略表。"""
    if meta is None:
        return None
    if "knowledge_ids" not in meta:
        return meta
    cleaned = {k: v for k, v in meta.items() if k != "knowledge_ids"}
    return cleaned or None


def sync_write_meta_knowledge_ids(meta: dict | None, ids: list[str]) -> dict:
    """兼容窗：策略表变更时回写 write_meta.knowledge_ids。"""
    base = dict(meta) if isinstance(meta, dict) else {}
    base["knowledge_ids"] = list(ids)
    return base


class KnowledgePolicyService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._knowledge = KnowledgeRepository(db)

    def get_project_policy(self, user: User, project_id: str) -> ProjectKnowledgePolicy:
        project = assert_project_access(self._db, user, project_id, write=False)
        return self._read_project_policy(project)

    def put_project_policy(
        self,
        user: User,
        project_id: str,
        payload: ProjectKnowledgePolicy,
    ) -> ProjectKnowledgePolicy:
        project = assert_project_access(self._db, user, project_id, write=True)
        self._validate_selected_ids(payload.knowledge_ids, owner_user_id=project.user_id)
        self._write_project_policy(
            project,
            mode=payload.mode.value,
            knowledge_ids=payload.knowledge_ids,
            selected_by=user.id,
        )
        self._db.commit()
        self._db.refresh(project)
        return self._read_project_policy(project)

    def get_node_policy(
        self,
        user: User,
        project_id: str,
        node_id: str,
    ) -> OutlineNodeKnowledgePolicy:
        assert_project_access(self._db, user, project_id, write=False)
        node = self._require_node(project_id, node_id)
        return self._read_node_policy(node)

    def put_node_policy(
        self,
        user: User,
        project_id: str,
        node_id: str,
        payload: OutlineNodeKnowledgePolicy,
    ) -> OutlineNodeKnowledgePolicy:
        project = assert_project_access(self._db, user, project_id, write=True)
        node = self._require_node(project_id, node_id)
        self._validate_selected_ids(payload.knowledge_ids, owner_user_id=project.user_id)
        self._write_node_policy(
            node,
            mode=payload.mode.value,
            knowledge_ids=payload.knowledge_ids,
            selected_by=user.id,
        )
        self._db.commit()
        self._db.refresh(node)
        return self._read_node_policy(node)

    def apply_project_knowledge_ids_compat(
        self,
        project: Project,
        knowledge_ids: list[str] | None,
        *,
        selected_by: str | None,
    ) -> None:
        """旧 knowledge_ids 字段写入：非空 → selected；空 → auto。

        兼容路径不对悬空 ID 硬失败（历史客户端可能先写 ID）；仅落库存在的 ready 引用行。
        正式校验走 PUT /knowledge-policy。
        """
        ids = [str(x).strip() for x in (knowledge_ids or []) if str(x).strip()]
        if not ids:
            self._write_project_policy(
                project,
                mode=ProjectKnowledgeMode.AUTO.value,
                knowledge_ids=[],
                selected_by=selected_by,
            )
            return
        valid: list[str] = []
        seen: set[str] = set()
        for kid in ids:
            if kid in seen:
                continue
            seen.add(kid)
            item = self._knowledge.get_visible_for_user(kid, project.user_id)
            if item is not None and item.status == KnowledgeStatus.READY.value:
                valid.append(kid)
        project.knowledge_mode = ProjectKnowledgeMode.SELECTED.value
        project.knowledge_ids_json = _dumps_knowledge_ids(ids)
        self._db.execute(
            delete(ProjectKnowledgeRef).where(ProjectKnowledgeRef.project_id == project.id)
        )
        for sort_order, kid in enumerate(valid):
            self._db.add(
                ProjectKnowledgeRef(
                    project_id=project.id,
                    knowledge_item_id=kid,
                    sort_order=sort_order,
                    selected_by=selected_by,
                )
            )
        self._db.flush()

    def resolve_effective_for_node(
        self,
        project: Project,
        node: OutlineNode | None,
    ) -> EffectiveKnowledgePolicy:
        """节点 inherit → 项目；资产主体固定为 project.user_id（由调用方传入 matching）。"""
        from app.domains.knowledge.enums import KnowledgeRetrievalMode

        if node is not None:
            node_mode = (node.knowledge_mode or OutlineNodeKnowledgeMode.INHERIT.value).strip()
            if node_mode == OutlineNodeKnowledgeMode.NONE.value:
                return EffectiveKnowledgePolicy(
                    mode="none",
                    knowledge_ids=[],
                    retrieval_mode=KnowledgeRetrievalMode.NONE.value,
                )
            if node_mode == OutlineNodeKnowledgeMode.SELECTED.value:
                ids = self._list_node_ref_ids(node.id)
                # 迁移后空 selected 降级为 inherit，避免写作卡死
                if ids:
                    return EffectiveKnowledgePolicy(
                        mode="selected",
                        knowledge_ids=ids,
                        retrieval_mode=KnowledgeRetrievalMode.NODE_SELECTED.value,
                    )
            # inherit 或空 selected 回退项目
        return self._effective_from_project(project)

    def _effective_from_project(self, project: Project) -> EffectiveKnowledgePolicy:
        from app.domains.knowledge.enums import KnowledgeRetrievalMode

        mode = (project.knowledge_mode or ProjectKnowledgeMode.AUTO.value).strip()
        if mode == ProjectKnowledgeMode.NONE.value:
            return EffectiveKnowledgePolicy(
                mode="none",
                knowledge_ids=[],
                retrieval_mode=KnowledgeRetrievalMode.NONE.value,
            )
        if mode == ProjectKnowledgeMode.SELECTED.value:
            ids = self._list_project_ref_ids(project.id)
            if ids:
                return EffectiveKnowledgePolicy(
                    mode="selected",
                    knowledge_ids=ids,
                    retrieval_mode=KnowledgeRetrievalMode.PROJECT_SELECTED.value,
                )
            # 兼容：策略表空但旧 JSON 仍有值
            legacy = _loads_knowledge_ids(project.knowledge_ids_json)
            if legacy:
                return EffectiveKnowledgePolicy(
                    mode="selected",
                    knowledge_ids=legacy,
                    retrieval_mode=KnowledgeRetrievalMode.PROJECT_SELECTED.value,
                )
            return EffectiveKnowledgePolicy(
                mode="auto",
                knowledge_ids=[],
                retrieval_mode=KnowledgeRetrievalMode.AUTO.value,
            )
        # auto：新表优先；无表时旧 JSON 非空仍按 selected 兼容读
        ids = self._list_project_ref_ids(project.id)
        if ids:
            return EffectiveKnowledgePolicy(
                mode="selected",
                knowledge_ids=ids,
                retrieval_mode=KnowledgeRetrievalMode.PROJECT_SELECTED.value,
            )
        legacy = _loads_knowledge_ids(project.knowledge_ids_json)
        if legacy and not (project.knowledge_mode or "").strip():
            return EffectiveKnowledgePolicy(
                mode="selected",
                knowledge_ids=legacy,
                retrieval_mode=KnowledgeRetrievalMode.PROJECT_SELECTED.value,
            )
        return EffectiveKnowledgePolicy(
            mode="auto",
            knowledge_ids=[],
            retrieval_mode=KnowledgeRetrievalMode.AUTO.value,
        )

    def _read_project_policy(self, project: Project) -> ProjectKnowledgePolicy:
        mode_raw = (project.knowledge_mode or ProjectKnowledgeMode.AUTO.value).strip()
        try:
            mode = ProjectKnowledgeMode(mode_raw)
        except ValueError:
            mode = ProjectKnowledgeMode.AUTO
        ids = self._list_project_ref_ids(project.id)
        if not ids and mode == ProjectKnowledgeMode.SELECTED:
            # 兼容读：策略表空时回退旧 JSON（可能含尚未入库 ID，仅展示）
            ids = _loads_knowledge_ids(project.knowledge_ids_json)
        if mode != ProjectKnowledgeMode.SELECTED:
            ids = []
        # 空 selected 对外降级为 auto，避免响应校验失败
        if mode == ProjectKnowledgeMode.SELECTED and not ids:
            return ProjectKnowledgePolicy(mode=ProjectKnowledgeMode.AUTO, knowledge_ids=[])
        return ProjectKnowledgePolicy(mode=mode, knowledge_ids=ids)

    def _read_node_policy(self, node: OutlineNode) -> OutlineNodeKnowledgePolicy:
        mode_raw = (node.knowledge_mode or OutlineNodeKnowledgeMode.INHERIT.value).strip()
        try:
            mode = OutlineNodeKnowledgeMode(mode_raw)
        except ValueError:
            mode = OutlineNodeKnowledgeMode.INHERIT
        ids = self._list_node_ref_ids(node.id) if mode == OutlineNodeKnowledgeMode.SELECTED else []
        # 空 selected 对外降级为 inherit，避免响应校验 ValueError → 500
        if mode == OutlineNodeKnowledgeMode.SELECTED and not ids:
            return OutlineNodeKnowledgePolicy(
                mode=OutlineNodeKnowledgeMode.INHERIT,
                knowledge_ids=[],
            )
        return OutlineNodeKnowledgePolicy(mode=mode, knowledge_ids=ids)

    def _dedupe_ids(self, knowledge_ids: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for kid in knowledge_ids:
            cleaned = str(kid).strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            out.append(cleaned)
        return out

    def _write_project_policy(
        self,
        project: Project,
        *,
        mode: str,
        knowledge_ids: list[str],
        selected_by: str | None,
    ) -> None:
        knowledge_ids = self._dedupe_ids(knowledge_ids)
        project.knowledge_mode = mode
        # 双写旧 JSON，兼容窗
        project.knowledge_ids_json = (
            _dumps_knowledge_ids(knowledge_ids) if mode == ProjectKnowledgeMode.SELECTED.value else None
        )
        self._db.execute(
            delete(ProjectKnowledgeRef).where(ProjectKnowledgeRef.project_id == project.id)
        )
        if mode == ProjectKnowledgeMode.SELECTED.value:
            for sort_order, kid in enumerate(knowledge_ids):
                self._db.add(
                    ProjectKnowledgeRef(
                        project_id=project.id,
                        knowledge_item_id=kid,
                        sort_order=sort_order,
                        selected_by=selected_by,
                    )
                )
        self._db.flush()

    def _write_node_policy(
        self,
        node: OutlineNode,
        *,
        mode: str,
        knowledge_ids: list[str],
        selected_by: str | None,
    ) -> None:
        knowledge_ids = self._dedupe_ids(knowledge_ids)
        node.knowledge_mode = mode
        self._db.execute(
            delete(OutlineNodeKnowledgeRef).where(
                OutlineNodeKnowledgeRef.outline_node_id == node.id
            )
        )
        ids_for_meta = knowledge_ids if mode == OutlineNodeKnowledgeMode.SELECTED.value else []
        if mode == OutlineNodeKnowledgeMode.SELECTED.value:
            for sort_order, kid in enumerate(knowledge_ids):
                self._db.add(
                    OutlineNodeKnowledgeRef(
                        outline_node_id=node.id,
                        knowledge_item_id=kid,
                        sort_order=sort_order,
                        selected_by=selected_by,
                    )
                )
        # 兼容窗：同步 write_meta.knowledge_ids
        meta = None
        if node.write_meta_json:
            try:
                parsed = json.loads(node.write_meta_json)
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = None
        node.write_meta_json = json.dumps(
            sync_write_meta_knowledge_ids(meta, ids_for_meta),
            ensure_ascii=False,
        )
        self._db.flush()

    def _list_project_ref_ids(self, project_id: str) -> list[str]:
        rows = self._db.scalars(
            select(ProjectKnowledgeRef)
            .where(ProjectKnowledgeRef.project_id == project_id)
            .order_by(ProjectKnowledgeRef.sort_order.asc())
        ).all()
        return [r.knowledge_item_id for r in rows]

    def _list_node_ref_ids(self, node_id: str) -> list[str]:
        rows = self._db.scalars(
            select(OutlineNodeKnowledgeRef)
            .where(OutlineNodeKnowledgeRef.outline_node_id == node_id)
            .order_by(OutlineNodeKnowledgeRef.sort_order.asc())
        ).all()
        return [r.knowledge_item_id for r in rows]

    def _require_node(self, project_id: str, node_id: str) -> OutlineNode:
        node = self._db.get(OutlineNode, node_id)
        if node is None or node.project_id != project_id:
            raise KnowledgePolicyInvalidError("目录节点不存在")
        return node

    def _validate_selected_ids(self, ids: list[str], *, owner_user_id: str) -> None:
        """校验存在、ready、对项目所有者可见。"""
        if not ids:
            return
        seen: set[str] = set()
        for kid in ids:
            if kid in seen:
                raise KnowledgePolicyInvalidError("知识引用含重复 ID")
            seen.add(kid)
            item = self._db.get(KnowledgeItem, kid)
            if item is None:
                raise KnowledgeReferenceInvalidError(f"知识资料不存在：{kid}")
            visible = self._knowledge.get_visible_for_user(kid, owner_user_id)
            if visible is None:
                raise KnowledgeReferenceInvalidError(f"无权引用该知识资料：{kid}")
            if item.status != KnowledgeStatus.READY.value:
                raise KnowledgeReferenceNotReadyError(
                    f"知识资料未就绪（{item.status}），不可引用：{item.title or kid}"
                )


# 供 outline 整树保存调用
strip_write_meta_knowledge_ids = _strip_write_meta_knowledge_ids
