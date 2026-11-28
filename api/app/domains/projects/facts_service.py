"""项目事实表：confirmed 才注入 Prompt；变更标记章节 stale。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.models import Chapter
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import FactScope, FactStatus
from app.domains.projects.errors import ProjectFactNotFoundError
from app.domains.projects.models import ProjectFact
from app.domains.projects.schemas import ProjectFactListPublic, ProjectFactPatchRequest, ProjectFactPublic

_FACT_KEYS = (
    "project_name",
    "project_no",
    "purchaser",
    "location",
    "duration",
    "budget",
    "scale",
    "scope",
)

FACT_LABELS: dict[str, str] = {
    "project_name": "项目名称",
    "project_no": "项目编号",
    "purchaser": "采购人/招标人",
    "location": "项目地点",
    "duration": "工期/服务期",
    "budget": "预算/最高限价",
    "scale": "建设规模",
    "scope": "招标范围",
}

# 旧值短于该长度时不做子串匹配（如"1"会误伤大量章节），退化为全部有正文章节
_STALE_MATCH_MIN_LEN = 2


def _to_public(row: ProjectFact) -> ProjectFactPublic:
    return ProjectFactPublic(
        id=row.id,
        project_id=row.project_id,
        fact_key=row.fact_key,
        fact_value=row.fact_value,
        source_anchor=row.source_anchor,
        status=row.status,
        scope=row.scope,
        revision=row.revision,
        source_file_id=row.source_file_id,
        updated_at=row.updated_at,
    )


def mark_chapters_stale(db: Session, project_id: str, old_value: str | None = None) -> int:
    """事实变更后标记受影响章节。

    给出旧值时只标正文中出现旧值的章节；旧值缺失或过短时退化为全部有正文章节。
    返回被标记的章节数。
    """
    needle = (old_value or "").strip()
    rows = list(db.scalars(select(Chapter).where(Chapter.project_id == project_id)))
    n = 0
    for ch in rows:
        text = ch.content_md or ""
        if not text.strip():
            continue
        if len(needle) >= _STALE_MATCH_MIN_LEN and needle not in text:
            continue
        if not ch.content_stale:
            ch.content_stale = True
            n += 1
    return n


def format_confirmed_facts_block(db: Session, project_id: str) -> str:
    rows = list(
        db.scalars(
            select(ProjectFact).where(
                ProjectFact.project_id == project_id,
                ProjectFact.status == FactStatus.CONFIRMED.value,
            )
        )
    )
    if not rows:
        return ""
    order = {key: i for i, key in enumerate(_FACT_KEYS)}
    lines = [
        "【已确认项目事实】（用户确认的统一口径；与招文摘录冲突时以此为准，正文涉及时必须一致）"
    ]
    for row in sorted(rows, key=lambda r: (order.get(r.fact_key, len(order)), r.fact_key)):
        label = FACT_LABELS.get(row.fact_key, row.fact_key)
        lines.append(f"- {label}：{row.fact_value}")
    return "\n".join(lines)


def bootstrap_facts_from_overview(
    db: Session,
    project_id: str,
    overview: dict[str, Any],
    *,
    source_file_id: str | None = None,
    confirm: bool = True,
) -> None:
    """解析确认时把概况 facts 落入口径表；用户已确认解析则直接 confirmed。"""
    raw = overview.get("facts") if isinstance(overview.get("facts"), dict) else {}
    existing = {
        r.fact_key: r
        for r in db.scalars(select(ProjectFact).where(ProjectFact.project_id == project_id))
    }
    status = FactStatus.CONFIRMED.value if confirm else FactStatus.EXTRACTED.value
    for key in _FACT_KEYS:
        val = raw.get(key)
        if not isinstance(val, str) or not val.strip():
            continue
        value = val.strip()[:2000]
        row = existing.get(key)
        if row is None:
            db.add(
                ProjectFact(
                    id=str(uuid4()),
                    project_id=project_id,
                    fact_key=key,
                    fact_value=value,
                    source_anchor="parse.overview.facts",
                    status=status,
                    scope=FactScope.PROJECT.value,
                    revision=1,
                    source_file_id=source_file_id,
                )
            )
            continue
        if row.fact_value != value and row.status == FactStatus.CONFIRMED.value:
            old_value = row.fact_value
            row.status = FactStatus.CONFLICT.value
            row.fact_value = value
            row.revision = int(row.revision or 1) + 1
            row.source_anchor = "parse.overview.facts"
            mark_chapters_stale(db, project_id, old_value)
        elif row.status != FactStatus.REJECTED.value:
            row.fact_value = value
            row.status = status
            row.source_file_id = source_file_id or row.source_file_id


class ProjectFactService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_facts(self, user: User, project_id: str) -> ProjectFactListPublic:
        assert_project_access(self._db, user, project_id, write=False)
        rows = list(
            self._db.scalars(
                select(ProjectFact)
                .where(ProjectFact.project_id == project_id)
                .order_by(ProjectFact.fact_key.asc())
            )
        )
        return ProjectFactListPublic(items=[_to_public(r) for r in rows])

    def patch_fact(
        self,
        user: User,
        project_id: str,
        fact_id: str,
        payload: ProjectFactPatchRequest,
    ) -> ProjectFactPublic:
        assert_project_access(self._db, user, project_id, write=True)
        row = self._db.scalars(
            select(ProjectFact).where(
                ProjectFact.id == fact_id,
                ProjectFact.project_id == project_id,
            )
        ).first()
        if row is None:
            raise ProjectFactNotFoundError()
        old_value = row.fact_value
        value_changed = False
        if payload.fact_value is not None:
            new_val = payload.fact_value.strip()[:2000]
            if new_val != row.fact_value:
                row.fact_value = new_val
                row.revision = int(row.revision or 1) + 1
                value_changed = True
        if payload.status is not None:
            legal = {s.value for s in FactStatus}
            if payload.status in legal and payload.status != row.status:
                row.status = payload.status
        if payload.source_anchor is not None:
            row.source_anchor = payload.source_anchor.strip()[:500] or None
        # 仅"确认后的值"发生变化才影响正文；单纯改状态不标 stale
        if value_changed and row.status == FactStatus.CONFIRMED.value:
            mark_chapters_stale(self._db, project_id, old_value)
        self._db.commit()
        self._db.refresh(row)
        return _to_public(row)
