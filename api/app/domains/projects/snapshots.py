"""项目修订快照：回退 / 恢复前写入不可变 JSON，并支持一键恢复。

快照按模型全部列序列化（schema=2），新增列自动纳入；兼容 schema=1（m43 时期手写字段）。
恢复前先给当前状态再拍一份快照，因此恢复本身也可撤销。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import Date, DateTime, delete, inspect, select
from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter, ChapterImageRef, ChapterKnowledgeEvidence
from app.domains.images.models import GalleryImage
from app.domains.jobs.models import Job
from app.domains.knowledge.models import KnowledgeItem
from app.domains.outline.models import OutlineDirection, OutlineNode, OutlineNodeKnowledgeRef
from app.domains.parse.models import ParseResult
from app.domains.plan.models import WritingPlan
from app.domains.projects.access import assert_project_access
from app.domains.projects.errors import (
    ProjectSnapshotNotFoundError,
    ProjectSnapshotRestoreError,
)
from app.domains.projects.models import ProjectRevisionSnapshot
from app.domains.projects.schemas import (
    ProjectSnapshotListPublic,
    ProjectSnapshotPublic,
    ProjectSnapshotRestoreResponse,
)
from app.domains.projects.step_events import append_step_event

SNAPSHOT_SCHEMA = 2
# 每个项目保留的最近快照份数（回退与恢复各计一份）
SNAPSHOT_KEEP = 20

# 恢复时由数据库重新生成 / 不应回填的列
_PLAN_RESTORE_FIELDS = ("content_md", "meta_json", "model_ref", "confirmed")


def _row_to_dict(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for attr in inspect(obj).mapper.column_attrs:
        value = getattr(obj, attr.key)
        if isinstance(value, datetime):
            value = value.isoformat()
        out[attr.key] = value
    return out


def _dict_to_kwargs(model: type, data: dict[str, Any]) -> dict[str, Any]:
    """只取模型现有列；时间列从 ISO 字符串还原；缺失列交给默认值。"""
    kwargs: dict[str, Any] = {}
    for attr in inspect(model).column_attrs:
        if attr.key not in data:
            continue
        value = data[attr.key]
        col_type = attr.columns[0].type
        if isinstance(value, str) and isinstance(col_type, (DateTime, Date)):
            try:
                value = datetime.fromisoformat(value)
            except ValueError:
                continue
        kwargs[attr.key] = value
    return kwargs


def _lot_state(db: Session, project_id: str) -> tuple[str | None, dict[str, str]]:
    """当前选中标段 id 与 {标段 id: 名称}；无解析结果或未识别标段时为 (None, {})。"""
    row = db.get(ParseResult, project_id)
    try:
        overview = json.loads(row.overview_json or "{}") if row is not None else {}
    except json.JSONDecodeError:
        overview = {}
    if not isinstance(overview, dict):
        return None, {}
    names = {
        str(lot["id"]): str(lot.get("name") or lot["id"])
        for lot in overview.get("lots") or []
        if isinstance(lot, dict) and lot.get("id")
    }
    selected = overview.get("selected_lot_id")
    return (str(selected) if selected else None), names


def build_snapshot_payload(db: Session, project_id: str) -> dict[str, Any]:
    nodes = list(db.scalars(select(OutlineNode).where(OutlineNode.project_id == project_id)))
    directions = list(
        db.scalars(select(OutlineDirection).where(OutlineDirection.project_id == project_id))
    )
    chapters = list(db.scalars(select(Chapter).where(Chapter.project_id == project_id)))
    node_ids = [n.id for n in nodes]
    chapter_ids = [c.id for c in chapters]
    plan = db.get(WritingPlan, project_id)

    def _rows(model: type, column: Any, ids: list[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        return [_row_to_dict(r) for r in db.scalars(select(model).where(column.in_(ids)))]

    return {
        "schema": SNAPSHOT_SCHEMA,
        "plan": None if plan is None else _row_to_dict(plan),
        "outline_nodes": [_row_to_dict(n) for n in nodes],
        "directions": [_row_to_dict(d) for d in directions],
        "chapters": [_row_to_dict(c) for c in chapters],
        "node_knowledge_refs": _rows(
            OutlineNodeKnowledgeRef, OutlineNodeKnowledgeRef.outline_node_id, node_ids
        ),
        "chapter_image_refs": _rows(ChapterImageRef, ChapterImageRef.chapter_id, chapter_ids),
        "chapter_knowledge_evidence": _rows(
            ChapterKnowledgeEvidence, ChapterKnowledgeEvidence.chapter_id, chapter_ids
        ),
    }


def write_snapshot(
    db: Session,
    project_id: str,
    *,
    from_step: str,
    to_step: str,
    actor_user_id: str | None,
    reason: str = "rollback",
    restored_snapshot_id: str | None = None,
) -> str:
    payload = build_snapshot_payload(db, project_id)
    # 记录快照所属标段：规划 / 目录 / 正文都是按该标段写的，换标段后不得直接恢复
    selected_lot_id, _names = _lot_state(db, project_id)
    payload["meta"] = {
        "reason": reason,
        "restored_snapshot_id": restored_snapshot_id,
        "selected_lot_id": selected_lot_id,
    }
    snap = ProjectRevisionSnapshot(
        id=str(uuid4()),
        project_id=project_id,
        from_step=from_step,
        to_step=to_step,
        actor_user_id=actor_user_id,
        payload_json=json.dumps(payload, ensure_ascii=False),
        # 显式到微秒：server_default 的 CURRENT_TIMESTAMP 只到秒，同秒多份快照会乱序
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(snap)
    db.flush()
    _prune(db, project_id)
    return snap.id


def _prune(db: Session, project_id: str) -> None:
    ids = list(
        db.scalars(
            select(ProjectRevisionSnapshot.id)
            .where(ProjectRevisionSnapshot.project_id == project_id)
            .order_by(ProjectRevisionSnapshot.created_at.desc(), ProjectRevisionSnapshot.id.desc())
            .offset(SNAPSHOT_KEEP)
        )
    )
    if ids:
        db.execute(delete(ProjectRevisionSnapshot).where(ProjectRevisionSnapshot.id.in_(ids)))
        db.flush()


def _load_payload(snap: ProjectRevisionSnapshot) -> dict[str, Any]:
    try:
        data = json.loads(snap.payload_json or "{}")
    except json.JSONDecodeError as exc:
        raise ProjectSnapshotRestoreError("快照 JSON 损坏") from exc
    if not isinstance(data, dict):
        raise ProjectSnapshotRestoreError("快照格式无效")
    return data


def _summarize(snap: ProjectRevisionSnapshot) -> ProjectSnapshotPublic:
    try:
        data = _load_payload(snap)
    except ProjectSnapshotRestoreError:
        data = {}
    chapters = data.get("chapters") or []
    meta = data.get("meta") or {}
    return ProjectSnapshotPublic(
        id=snap.id,
        from_step=snap.from_step,
        to_step=snap.to_step,
        reason=str(meta.get("reason") or "rollback"),
        # 库内为无时区 UTC；显式标注，前端才能正确换算本地时间
        created_at=snap.created_at if snap.created_at.tzinfo else snap.created_at.replace(tzinfo=UTC),
        actor_user_id=snap.actor_user_id,
        outline_nodes=len(data.get("outline_nodes") or []),
        chapters=len(chapters),
        chapters_with_content=sum(
            1 for c in chapters if isinstance(c, dict) and str(c.get("content_md") or "").strip()
        ),
        has_plan=bool((data.get("plan") or {}).get("content_md")),
    )


class ProjectSnapshotService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_snapshots(self, user: User, project_id: str) -> ProjectSnapshotListPublic:
        assert_project_access(self._db, user, project_id, write=False)
        rows = list(
            self._db.scalars(
                select(ProjectRevisionSnapshot)
                .where(ProjectRevisionSnapshot.project_id == project_id)
                .order_by(
                    ProjectRevisionSnapshot.created_at.desc(), ProjectRevisionSnapshot.id.desc()
                )
                .limit(SNAPSHOT_KEEP)
            )
        )
        return ProjectSnapshotListPublic(
            items=[_summarize(r) for r in rows], keep_limit=SNAPSHOT_KEEP
        )

    def restore(
        self,
        user: User,
        project_id: str,
        snapshot_id: str,
        *,
        confirm_unknown_lot: bool = False,
    ) -> ProjectSnapshotRestoreResponse:
        # 延迟导入：rollback 依赖本模块
        from app.domains.projects.rollback import ProjectRollbackService

        project = assert_project_access(self._db, user, project_id, write=True)
        snap = self._db.get(ProjectRevisionSnapshot, snapshot_id)
        if snap is None or snap.project_id != project_id:
            raise ProjectSnapshotNotFoundError()
        data = _load_payload(snap)
        lot_overridden = self._assert_same_lot(
            project_id, data, confirm_unknown_lot=confirm_unknown_lot
        )
        current_step = project.current_step or snap.from_step
        chapter_versions = self._chapter_version_high_water(project_id)

        pre_id = write_snapshot(
            self._db,
            project_id,
            from_step=current_step,
            to_step=snap.from_step,
            actor_user_id=user.id,
            reason="pre_restore",
            restored_snapshot_id=snap.id,
        )
        cancelled = ProjectRollbackService(self._db)._cancel_pipeline_jobs(project_id)

        # 清空现行工作副本（FK ON：节点级联删除引用 / 证据 / 配图引用）
        self._db.execute(delete(Chapter).where(Chapter.project_id == project_id))
        self._db.execute(delete(OutlineDirection).where(OutlineDirection.project_id == project_id))
        self._db.execute(delete(OutlineNode).where(OutlineNode.project_id == project_id))
        self._db.flush()

        node_ids = self._restore_nodes(project_id, data.get("outline_nodes") or [])
        for d in data.get("directions") or []:
            if isinstance(d, dict) and d.get("id"):
                kwargs = _dict_to_kwargs(OutlineDirection, d)
                kwargs["project_id"] = project_id
                self._db.add(OutlineDirection(**kwargs))
        chapter_ids: set[str] = set()
        # {章节 id: (快照内版本, 恢复后版本)}，证据按旧版本号挂接，需随之改写
        version_remap: dict[str, tuple[int, int]] = {}
        for c in data.get("chapters") or []:
            if not isinstance(c, dict) or c.get("outline_node_id") not in node_ids:
                continue
            kwargs = _dict_to_kwargs(Chapter, c)
            kwargs["project_id"] = project_id
            # 快照可能取自生成中途：不恢复"生成中"假象
            if kwargs.get("status") == ChapterStatus.GENERATING.value:
                has_text = bool(str(kwargs.get("content_md") or "").strip())
                kwargs["status"] = (
                    ChapterStatus.DRAFT.value if has_text else ChapterStatus.EMPTY.value
                )
            # 版本号越过该章节签发过的所有版本：恢复前打开的编辑窗口提交时必得 409
            snap_version = int(kwargs.get("version") or 1)
            new_version = max(snap_version, chapter_versions.get(str(c["id"]), 0)) + 1
            kwargs["version"] = new_version
            version_remap[str(c["id"])] = (snap_version, new_version)
            self._db.add(Chapter(**kwargs))
            chapter_ids.add(str(c["id"]))
        self._db.flush()
        skipped = self._restore_refs(data, node_ids, chapter_ids, version_remap)
        restored_plan = self._restore_plan(project_id, data.get("plan"))

        project.current_step = snap.from_step
        summary = {
            "restored_snapshot_id": snap.id,
            "pre_restore_snapshot_id": pre_id,
            "cancelled_jobs": cancelled,
            "skipped_refs": skipped,
        }
        append_step_event(
            self._db,
            project_id=project_id,
            from_step=current_step,
            to_step=snap.from_step,
            reason="restore",
            actor_user_id=user.id,
            summary=summary,
        )
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.restore_snapshot",
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
            summary=f"从快照恢复 {current_step} → {snap.from_step}",
            detail=summary,
        )
        if lot_overridden:
            # 用户越过「快照未记录标段」的拦截，单独留痕便于事后追查
            record_activity(
                self._db,
                actor_user_id=user.id,
                actor_username=user.username,
                action="project.restore_snapshot_unknown_lot",
                resource_type="project",
                resource_id=project_id,
                project_id=project_id,
                summary="多标段项目确认恢复未记录标段的旧快照",
                detail={"snapshot_id": snap.id},
            )
        self._db.commit()
        return ProjectSnapshotRestoreResponse(
            project_id=project_id,
            snapshot_id=snap.id,
            restored_step=snap.from_step,
            pre_restore_snapshot_id=pre_id,
            cancelled_jobs=cancelled,
            restored_outline_nodes=len(node_ids),
            restored_chapters=len(chapter_ids),
            restored_plan=restored_plan,
            skipped_refs=skipped,
        )

    def _assert_same_lot(
        self, project_id: str, data: dict[str, Any], *, confirm_unknown_lot: bool
    ) -> bool:
        """校验快照标段；返回 True 表示用户确认越过了「未记录标段」拦截。"""
        selected, names = _lot_state(self._db, project_id)
        meta = data.get("meta") or {}
        if isinstance(meta, dict) and "selected_lot_id" in meta:
            snap_lot = meta.get("selected_lot_id") or None
            if snap_lot != selected:

                def _label(lot_id: str | None) -> str:
                    return names.get(lot_id, lot_id) if lot_id else "未选标段"

                raise ProjectSnapshotRestoreError(
                    f"该快照属于「{_label(snap_lot)}」，当前为「{_label(selected)}」；"
                    f"请先切回「{_label(snap_lot)}」再恢复",
                    reason="lot_mismatch",
                )
        elif len(names) > 1:
            # 旧快照未记录标段：多标段项目无法确认归属，默认拒绝；用户明确确认后才放行
            if not confirm_unknown_lot:
                raise ProjectSnapshotRestoreError(
                    "该快照生成时未记录所属标段，多标段项目无法确认归属，不能直接恢复",
                    reason="lot_unknown",
                )
            return True
        return False

    def _chapter_version_high_water(self, project_id: str) -> dict[str, int]:
        """各章节已签发过的最大版本：现行行 + 全部留存快照。"""
        high: dict[str, int] = {}

        def _bump(chapter_id: Any, version: Any) -> None:
            try:
                v = int(version or 0)
            except (TypeError, ValueError):
                return
            key = str(chapter_id)
            high[key] = max(high.get(key, 0), v)

        for cid, version in self._db.execute(
            select(Chapter.id, Chapter.version).where(Chapter.project_id == project_id)
        ):
            _bump(cid, version)
        for raw in self._db.scalars(
            select(ProjectRevisionSnapshot.payload_json).where(
                ProjectRevisionSnapshot.project_id == project_id
            )
        ):
            try:
                rows = (json.loads(raw or "{}") or {}).get("chapters") or []
            except (json.JSONDecodeError, AttributeError):
                continue
            for c in rows:
                if isinstance(c, dict) and c.get("id"):
                    _bump(c["id"], c.get("version"))
        return high

    def _restore_nodes(self, project_id: str, rows: list[Any]) -> set[str]:
        """父节点先插（自引用 FK）；父节点缺失的孤儿挂到根。"""
        pending = {str(r["id"]): r for r in rows if isinstance(r, dict) and r.get("id")}
        inserted: set[str] = set()
        while pending:
            ready = [
                r
                for r in pending.values()
                if not r.get("parent_id") or r["parent_id"] in inserted
            ]
            if not ready:
                # 剩余均为孤儿 / 环：断开父引用后插入
                ready = [{**r, "parent_id": None} for r in pending.values()]
            for r in ready:
                kwargs = _dict_to_kwargs(OutlineNode, r)
                kwargs["project_id"] = project_id
                self._db.add(OutlineNode(**kwargs))
                inserted.add(str(r["id"]))
                pending.pop(str(r["id"]), None)
            self._db.flush()
        return inserted

    def _restore_refs(
        self,
        data: dict[str, Any],
        node_ids: set[str],
        chapter_ids: set[str],
        version_remap: dict[str, tuple[int, int]],
    ) -> int:
        skipped = 0

        def _exists(model: type, pk: Any) -> bool:
            return pk is not None and self._db.get(model, pk) is not None

        for r in data.get("node_knowledge_refs") or []:
            if not isinstance(r, dict):
                continue
            if r.get("outline_node_id") not in node_ids or not _exists(
                KnowledgeItem, r.get("knowledge_item_id")
            ):
                skipped += 1
                continue
            self._db.add(OutlineNodeKnowledgeRef(**_dict_to_kwargs(OutlineNodeKnowledgeRef, r)))
        for r in data.get("chapter_image_refs") or []:
            if not isinstance(r, dict):
                continue
            if r.get("chapter_id") not in chapter_ids or not _exists(
                GalleryImage, r.get("image_id")
            ):
                skipped += 1
                continue
            self._db.add(ChapterImageRef(**_dict_to_kwargs(ChapterImageRef, r)))
        for r in data.get("chapter_knowledge_evidence") or []:
            if not isinstance(r, dict) or r.get("chapter_id") not in chapter_ids:
                continue
            kwargs = _dict_to_kwargs(ChapterKnowledgeEvidence, r)
            old_new = version_remap.get(str(r["chapter_id"]))
            if old_new and kwargs.get("chapter_version") == old_new[0]:
                kwargs["chapter_version"] = old_new[1]
            # SET NULL 语义：引用对象已不在则置空，证据摘录本身保留
            if not _exists(KnowledgeItem, kwargs.get("knowledge_item_id")):
                kwargs["knowledge_item_id"] = None
            if not _exists(Job, kwargs.get("job_id")):
                kwargs["job_id"] = None
            self._db.add(ChapterKnowledgeEvidence(**kwargs))
        self._db.flush()
        return skipped

    def _restore_plan(self, project_id: str, data: Any) -> bool:
        if not isinstance(data, dict):
            return False
        plan = self._db.get(WritingPlan, project_id)
        if plan is None:
            plan = WritingPlan(project_id=project_id, content_md="")
            self._db.add(plan)
            next_revision = 1
        else:
            next_revision = int(plan.revision or 1) + 1
        for key in _PLAN_RESTORE_FIELDS:
            if key in data:
                setattr(plan, key, data[key])
        # revision 单调递增，避免与并发编辑的乐观锁版本回绕
        plan.revision = max(next_revision, int(data.get("revision") or 1) + 1)
        self._db.flush()
        return True
