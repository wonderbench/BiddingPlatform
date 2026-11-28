"""项目事实表：confirmed 才注入 Prompt；变更标记章节 stale。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.models import Chapter
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import FactScope, FactStatus
from app.domains.projects.errors import ProjectFactCandidateNotFoundError, ProjectFactNotFoundError
from app.domains.projects.models import ProjectFact, ProjectFactCandidate
from app.domains.projects.schemas import (
    ProjectFactCandidatePublic,
    ProjectFactListPublic,
    ProjectFactPatchRequest,
    ProjectFactPublic,
    ProjectFactResolveRequest,
)
from app.domains.sources.enums import SourceKind
from app.domains.sources.models import SourceFile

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


SOURCE_KIND_LABELS: dict[str, str] = {
    SourceKind.ORIGINAL.value: "招标文件",
    SourceKind.MD.value: "招标文件（Markdown）",
    SourceKind.ADDENDUM.value: "补遗",
    SourceKind.ATTACH.value: "附件",
}


def _load_candidates(
    db: Session, fact_ids: list[str]
) -> dict[str, list[ProjectFactCandidatePublic]]:
    if not fact_ids:
        return {}
    rows = list(
        db.scalars(
            select(ProjectFactCandidate)
            .where(ProjectFactCandidate.fact_id.in_(fact_ids))
            .order_by(ProjectFactCandidate.created_at.asc(), ProjectFactCandidate.id.asc())
        )
    )
    file_ids = {r.source_file_id for r in rows if r.source_file_id}
    names: dict[str, str] = {}
    if file_ids:
        names = {
            f.id: f.original_name
            for f in db.scalars(select(SourceFile).where(SourceFile.id.in_(file_ids)))
        }
    out: dict[str, list[ProjectFactCandidatePublic]] = {}
    for r in rows:
        out.setdefault(r.fact_id, []).append(
            ProjectFactCandidatePublic(
                id=r.id,
                candidate_value=r.candidate_value,
                source_kind=r.source_kind,
                source_label=SOURCE_KIND_LABELS.get(r.source_kind, r.source_kind),
                source_file_id=r.source_file_id,
                source_file_name=names.get(r.source_file_id or ""),
                source_anchor=r.source_anchor,
                created_at=r.created_at,
            )
        )
    return out


def _source_kind_of(db: Session, source_file_id: str | None) -> str:
    if not source_file_id:
        return SourceKind.ORIGINAL.value
    src = db.get(SourceFile, source_file_id)
    return src.kind if src is not None else SourceKind.ORIGINAL.value


def add_fact_candidate(
    db: Session,
    row: ProjectFact,
    value: str,
    *,
    source_file_id: str | None,
    source_anchor: str | None,
) -> None:
    """来源值与当前值不一致：保留候选，事实置 conflict，当前值原样保留（仍注入 Prompt）。"""
    dup = db.scalars(
        select(ProjectFactCandidate).where(
            ProjectFactCandidate.fact_id == row.id,
            ProjectFactCandidate.candidate_value == value,
            ProjectFactCandidate.source_file_id == source_file_id,
        )
    ).first()
    if dup is None:
        db.add(
            ProjectFactCandidate(
                id=str(uuid4()),
                fact_id=row.id,
                project_id=row.project_id,
                candidate_value=value,
                source_file_id=source_file_id,
                source_kind=_source_kind_of(db, source_file_id),
                source_anchor=source_anchor,
            )
        )
    row.status = FactStatus.CONFLICT.value


def _to_public(
    row: ProjectFact, candidates: list[ProjectFactCandidatePublic] | None = None
) -> ProjectFactPublic:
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
        candidates=candidates or [],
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
                # conflict = 已确认值仍在位、候选待裁决；裁决前继续按当前值注入
                ProjectFact.status.in_([FactStatus.CONFIRMED.value, FactStatus.CONFLICT.value]),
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
        if row.status in (FactStatus.CONFIRMED.value, FactStatus.CONFLICT.value):
            # 已确认值不被覆盖：不一致的新值作为候选等人工裁决
            if row.fact_value != value:
                add_fact_candidate(
                    db,
                    row,
                    value,
                    source_file_id=source_file_id,
                    source_anchor="parse.overview.facts",
                )
        elif row.status != FactStatus.REJECTED.value:
            row.fact_value = value
            row.status = status
            row.source_file_id = source_file_id or row.source_file_id


def ingest_addendum_facts(db: Session, project_id: str, source: SourceFile, text: str) -> int:
    """补遗文本走规则事实抽取，经候选逻辑入口径表；补遗较新但绝不自动采纳。返回冲突项数。"""
    from app.domains.parse.evidence_pack import bootstrap_facts_from_text

    raw = bootstrap_facts_from_text(text or "")
    existing = {
        r.fact_key: r
        for r in db.scalars(select(ProjectFact).where(ProjectFact.project_id == project_id))
    }
    anchor = f"addendum:{source.original_name}"[:500]
    conflicts = 0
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
                    source_anchor=anchor,
                    status=FactStatus.EXTRACTED.value,
                    scope=FactScope.PROJECT.value,
                    revision=1,
                    source_file_id=source.id,
                )
            )
        elif (
            row.status in (FactStatus.CONFIRMED.value, FactStatus.CONFLICT.value)
            and row.fact_value != value
        ):
            add_fact_candidate(db, row, value, source_file_id=source.id, source_anchor=anchor)
            conflicts += 1
        # 同值或未确认：不产生冲突（确认解析时统一落库）
    return conflicts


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
        cands = _load_candidates(self._db, [r.id for r in rows])
        return ProjectFactListPublic(items=[_to_public(r, cands.get(r.id)) for r in rows])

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
        return _to_public(row, _load_candidates(self._db, [row.id]).get(row.id))

    def resolve_fact(
        self,
        user: User,
        project_id: str,
        fact_id: str,
        payload: ProjectFactResolveRequest,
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
        winner = "current"
        if payload.candidate_id is not None:
            cand = self._db.scalars(
                select(ProjectFactCandidate).where(
                    ProjectFactCandidate.id == payload.candidate_id,
                    ProjectFactCandidate.fact_id == row.id,
                )
            ).first()
            if cand is None:
                raise ProjectFactCandidateNotFoundError()
            row.fact_value = cand.candidate_value
            row.source_file_id = cand.source_file_id
            row.source_anchor = cand.source_anchor
            winner = f"candidate:{cand.source_kind}"
        elif payload.custom_value is not None:
            row.fact_value = payload.custom_value.strip()[:2000]
            row.source_file_id = None
            row.source_anchor = "manual"
            winner = "custom"
        row.status = FactStatus.CONFIRMED.value
        row.revision = int(row.revision or 1) + 1
        for c in self._db.scalars(
            select(ProjectFactCandidate).where(ProjectFactCandidate.fact_id == row.id)
        ):
            self._db.delete(c)
        stale = 0
        if row.fact_value != old_value:
            stale = mark_chapters_stale(self._db, project_id, old_value)
        record_activity(
            self._db,
            action="project.fact.resolve",
            summary=f"裁决事实冲突：{FACT_LABELS.get(row.fact_key, row.fact_key)}",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="project_fact",
            resource_id=row.id,
            project_id=project_id,
            detail={
                "fact_key": row.fact_key,
                "winner": winner,
                "old_value": old_value[:200],
                "new_value": row.fact_value[:200],
                "stale_chapters": stale,
            },
        )
        self._db.commit()
        self._db.refresh(row)
        return _to_public(row)
