"""已有方案扩写：按标题映射目录叶子，锁定原文，未匹配进待处理。"""

from __future__ import annotations

import re
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.chapters.schemas import ProposalImportPublic, ProposalImportRequest
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access

_HEADING_RE = re.compile(r"(?m)^(#{1,6})\s+(.+?)\s*$")


def _norm_title(title: str) -> str:
    text = re.sub(r"[\s　]+", "", title)
    text = re.sub(r"[（）()\[\]【】《》<>.,，。、:：;；\-—_]", "", text)
    text = re.sub(r"^[0-9一二三四五六七八九十百千零〇两]+[、.\.．]", "", text)
    return text.casefold()


def _split_sections(markdown: str) -> list[tuple[str, str]]:
    matches = list(_HEADING_RE.finditer(markdown or ""))
    if not matches:
        return []
    sections: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        title = (m.group(2) or "").strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        body = markdown[start:end].strip()
        if title:
            sections.append((title, body))
    return sections


def import_proposal(
    db: Session,
    user: User,
    project_id: str,
    payload: ProposalImportRequest,
) -> ProposalImportPublic:
    assert_project_access(db, user, project_id, write=True)
    outline = OutlineRepository(db)
    chapters = ChapterRepository(db)
    leaves = leaf_outline_nodes(outline.list_flat(project_id))
    chapters.ensure_for_leaves(project_id, leaves)
    by_norm = {_norm_title(n.title): n for n in leaves if _norm_title(n.title)}
    unmatched: list[str] = []
    matched_ids: list[str] = []
    for title, body in _split_sections(payload.content_md):
        node = by_norm.get(_norm_title(title))
        if node is None or not body:
            unmatched.append(title)
            continue
        row = chapters.get_by_outline_node(project_id, node.id)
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
        row.content_md = body
        row.status = ChapterStatus.DRAFT.value
        row.locked_from_proposal = True
        row.content_stale = False
        row.version = int(row.version or 1) + 1
        matched_ids.append(row.id)
    db.commit()
    return ProposalImportPublic(
        matched=len(matched_ids),
        unmatched=unmatched,
        chapter_ids=matched_ids,
    )
