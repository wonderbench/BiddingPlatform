"""已有方案扩写：映射预览、确认写入、待处理区。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import (
    ChapterBusyError,
    ChapterNotFoundError,
    ChapterVersionConflictError,
    ChapterWriteError,
)
from app.domains.chapters.models import Chapter, ProposalPendingSection
from app.domains.chapters.proposal_match import Section, match_leaves, split_sections
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.chapters.schemas import (
    ProposalImportPublic,
    ProposalImportRequest,
    ProposalLeafMappingPublic,
    ProposalMappingItem,
    ProposalPendingAttachRequest,
    ProposalPendingListPublic,
    ProposalPendingPublic,
    ProposalPreviewPublic,
    ProposalSectionPublic,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access


class ProposalPendingNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="待处理章节不存在", code=40462, http_status=404)


def _section_public(sec: Section) -> ProposalSectionPublic:
    return ProposalSectionPublic(
        index=sec.index, title=sec.title, level=sec.level, body_chars=len(sec.body)
    )


def _load_leaves(db: Session, project_id: str) -> list[OutlineNode]:
    return leaf_outline_nodes(OutlineRepository(db).list_flat(project_id))


def preview_proposal(
    db: Session, user: User, project_id: str, content_md: str
) -> ProposalPreviewPublic:
    """只读：解析分节并给出叶子映射，不写任何数据。"""
    assert_project_access(db, user, project_id, write=False)
    leaves = _load_leaves(db, project_id)
    sections = split_sections(content_md)
    matches = match_leaves([(n.id, n.title) for n in leaves], sections)
    chapters = {
        c.outline_node_id: c for c in ChapterRepository(db).list_for_project(project_id)
    }
    rows: list[ProposalLeafMappingPublic] = []
    used: set[int] = set()
    for node in leaves:
        chapter = chapters.get(node.id)
        existing = ((chapter.content_md if chapter else "") or "").strip()
        base = dict(
            outline_node_id=node.id,
            chapter_id=chapter.id if chapter else "",
            chapter_version=int(chapter.version or 1) if chapter else 1,
            title=node.title,
            existing_chars=len(existing),
            locked_from_proposal=bool(chapter and chapter.locked_from_proposal),
        )
        match = matches.get(node.id)
        if match is None:
            rows.append(ProposalLeafMappingPublic(status="unmatched_leaf", **base))
            continue
        sec = sections[match.section_index]
        used.add(sec.index)
        conflict = bool(existing) and existing != sec.body.strip()
        rows.append(
            ProposalLeafMappingPublic(
                status="conflict" if conflict else "matched",
                section_index=sec.index,
                section_title=sec.title,
                confidence=match.confidence,
                match_kind=match.kind,  # type: ignore[arg-type]
                **base,
            )
        )
    return ProposalPreviewPublic(
        sections=[_section_public(s) for s in sections],
        leaves=rows,
        unmatched_sections=[
            _section_public(s) for s in sections if s.body and s.index not in used
        ],
    )


def _auto_items(
    leaves: list[OutlineNode],
    sections: list[Section],
    chapters: dict[str, Chapter],
) -> list[ProposalMappingItem]:
    matches = match_leaves([(n.id, n.title) for n in leaves], sections)
    return [
        ProposalMappingItem(
            outline_node_id=node_id,
            section_index=m.section_index,
            expected_version=int(chapters[node_id].version or 1) if node_id in chapters else 1,
            on_conflict="keep",
        )
        for node_id, m in matches.items()
    ]


def _assign_content(db: Session, chapter: Chapter, content: str) -> None:
    from app.domains.images.refs import sync_chapter_image_refs

    chapter.content_md = content
    chapter.status = ChapterStatus.DRAFT.value
    chapter.locked_from_proposal = True
    chapter.content_stale = False
    chapter.version = int(chapter.version or 1) + 1
    sync_chapter_image_refs(db, chapter.id, content)


def _assert_writable(chapter: Chapter | None, expected_version: int) -> None:
    if chapter is None:
        if expected_version != 1:
            raise ChapterVersionConflictError()
        return
    if int(chapter.version or 1) != expected_version:
        raise ChapterVersionConflictError()
    if chapter.status == ChapterStatus.GENERATING.value:
        raise ChapterBusyError("该段正在生成中，请稍后再导入")


def import_proposal(
    db: Session,
    user: User,
    project_id: str,
    payload: ProposalImportRequest,
) -> ProposalImportPublic:
    assert_project_access(db, user, project_id, write=True)
    leaves = _load_leaves(db, project_id)
    leaf_by_id = {n.id: n for n in leaves}
    sections = split_sections(payload.content_md)
    chapters = {
        c.outline_node_id: c for c in ChapterRepository(db).list_for_project(project_id)
    }
    items = payload.items if payload.items is not None else _auto_items(leaves, sections, chapters)

    seen_nodes: set[str] = set()
    seen_sections: set[int] = set()
    for item in items:
        if item.outline_node_id not in leaf_by_id:
            raise ChapterWriteError("映射包含不存在的目录叶子")
        if item.section_index >= len(sections) or not sections[item.section_index].body:
            raise ChapterWriteError("映射包含无效的来源章节")
        if item.outline_node_id in seen_nodes or item.section_index in seen_sections:
            raise ChapterWriteError("同一目录叶子或来源章节只能映射一次")
        seen_nodes.add(item.outline_node_id)
        seen_sections.add(item.section_index)
        _assert_writable(chapters.get(item.outline_node_id), item.expected_version)

    applied_chapters: list[Chapter] = []
    skipped: list[str] = []
    applied_sections: set[int] = set()
    for item in items:
        sec = sections[item.section_index]
        node = leaf_by_id[item.outline_node_id]
        row = chapters.get(node.id)
        existing = ((row.content_md if row else "") or "").strip()
        if existing and existing != sec.body.strip() and item.on_conflict != "overwrite":
            skipped.append(node.title)
            continue
        if row is None:
            row = Chapter(
                id=str(uuid4()),
                project_id=project_id,
                outline_node_id=node.id,
                content_md="",
                status=ChapterStatus.EMPTY.value,
                version=1,
            )
            db.add(row)
            db.flush()
        _assign_content(db, row, sec.body)
        applied_chapters.append(row)
        applied_sections.add(sec.index)

    pending_titles = _store_pending(
        db, project_id, [s for s in sections if s.body and s.index not in applied_sections]
    )
    record_activity(
        db,
        action="chapter.import_proposal",
        summary="导入已有方案并映射章节",
        actor_user_id=user.id,
        actor_username=user.username,
        resource_type="project",
        resource_id=project_id,
        project_id=project_id,
        detail={
            "applied": len(applied_chapters),
            "skipped_conflicts": skipped,
            "pending_added": len(pending_titles),
            "chapter_ids": [c.id for c in applied_chapters],
        },
    )
    db.commit()
    return ProposalImportPublic(
        matched=len(applied_chapters),
        unmatched=pending_titles,
        chapter_ids=[c.id for c in applied_chapters],
        skipped_conflicts=skipped,
        pending_added=len(pending_titles),
    )


def _store_pending(db: Session, project_id: str, sections: list[Section]) -> list[str]:
    """未落到叶子的章节进待处理区；与既有同标题同正文者不重复入库。"""
    existing = {
        (r.title, r.content_md)
        for r in db.scalars(
            select(ProposalPendingSection).where(ProposalPendingSection.project_id == project_id)
        )
    }
    added: list[str] = []
    for sec in sections:
        if (sec.title, sec.body) in existing:
            continue
        db.add(
            ProposalPendingSection(
                id=str(uuid4()),
                project_id=project_id,
                title=sec.title[:500],
                level=sec.level,
                content_md=sec.body,
            )
        )
        added.append(sec.title)
    return added


def _pending_public(row: ProposalPendingSection) -> ProposalPendingPublic:
    return ProposalPendingPublic(
        id=row.id,
        title=row.title,
        level=row.level,
        content_md=row.content_md,
        created_at=row.created_at,
    )


def _get_pending(db: Session, project_id: str, pending_id: str) -> ProposalPendingSection:
    row = db.scalars(
        select(ProposalPendingSection).where(
            ProposalPendingSection.id == pending_id,
            ProposalPendingSection.project_id == project_id,
        )
    ).first()
    if row is None:
        raise ProposalPendingNotFoundError()
    return row


def list_pending(db: Session, user: User, project_id: str) -> ProposalPendingListPublic:
    assert_project_access(db, user, project_id, write=False)
    rows = db.scalars(
        select(ProposalPendingSection)
        .where(ProposalPendingSection.project_id == project_id)
        .order_by(ProposalPendingSection.created_at.asc(), ProposalPendingSection.id.asc())
    ).all()
    return ProposalPendingListPublic(items=[_pending_public(r) for r in rows])


def attach_pending(
    db: Session,
    user: User,
    project_id: str,
    pending_id: str,
    payload: ProposalPendingAttachRequest,
) -> ProposalImportPublic:
    """把待处理章节挂到叶子：replace 覆盖正文，append 追加在原文之后。"""
    assert_project_access(db, user, project_id, write=True)
    pending = _get_pending(db, project_id, pending_id)
    leaves = {n.id: n for n in _load_leaves(db, project_id)}
    node = leaves.get(payload.outline_node_id)
    if node is None:
        raise ChapterNotFoundError()
    row = ChapterRepository(db).get_by_outline_node(project_id, node.id)
    _assert_writable(row, payload.expected_version)
    if row is None:
        row = Chapter(
            id=str(uuid4()),
            project_id=project_id,
            outline_node_id=node.id,
            content_md="",
            status=ChapterStatus.EMPTY.value,
            version=1,
        )
        db.add(row)
        db.flush()
    existing = (row.content_md or "").strip()
    content = (
        f"{existing}\n\n{pending.content_md}"
        if payload.mode == "append" and existing
        else pending.content_md
    )
    _assign_content(db, row, content)
    record_activity(
        db,
        action="chapter.proposal_pending_attach",
        summary="待处理章节挂到目录叶子",
        actor_user_id=user.id,
        actor_username=user.username,
        resource_type="chapter",
        resource_id=row.id,
        project_id=project_id,
        detail={"pending_title": pending.title, "mode": payload.mode, "new_version": row.version},
    )
    db.delete(pending)
    db.commit()
    return ProposalImportPublic(matched=1, chapter_ids=[row.id])


def discard_pending(db: Session, user: User, project_id: str, pending_id: str) -> None:
    assert_project_access(db, user, project_id, write=True)
    pending = _get_pending(db, project_id, pending_id)
    record_activity(
        db,
        action="chapter.proposal_pending_discard",
        summary="丢弃待处理章节",
        actor_user_id=user.id,
        actor_username=user.username,
        resource_type="project",
        resource_id=project_id,
        project_id=project_id,
        detail={"pending_title": pending.title},
    )
    db.delete(pending)
    db.commit()
