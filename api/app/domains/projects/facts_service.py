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


def mark_chapters_stale(db: Session, project_id: str) -> None:
    rows = list(db.scalars(select(Chapter).where(Chapter.project_id == project_id)))
    for ch in rows:
        if (ch.content_md or "").strip():
            ch.content_stale = True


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
    lines = ["【已确认项目事实】"]
    for row in rows:
        anchor = f"（{row.source_anchor}）" if row.source_anchor else ""
        lines.append(f"- {row.fact_key}: {row.fact_value}{anchor}")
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
            row.status = FactStatus.CONFLICT.value
            row.fact_value = value
            row.revision = int(row.revision or 1) + 1
            row.source_anchor = "parse.overview.facts"
            mark_chapters_stale(db, project_id)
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
        changed = False
        if payload.fact_value is not None:
            new_val = payload.fact_value.strip()[:2000]
            if new_val != row.fact_value:
                row.fact_value = new_val
                row.revision = int(row.revision or 1) + 1
                changed = True
        if payload.status is not None:
            legal = {s.value for s in FactStatus}
            if payload.status in legal and payload.status != row.status:
                row.status = payload.status
                changed = True
        if payload.source_anchor is not None:
            row.source_anchor = payload.source_anchor.strip()[:500] or None
        if changed and row.status == FactStatus.CONFIRMED.value:
            mark_chapters_stale(self._db, project_id)
        self._db.commit()
        self._db.refresh(row)
        return _to_public(row)
