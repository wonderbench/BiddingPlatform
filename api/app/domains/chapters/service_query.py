"""章节只读查询用例：术语检查与知识库证据列表。"""

from __future__ import annotations

import json

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.errors import ChapterNotFoundError
from app.domains.chapters.models import ChapterKnowledgeEvidence
from app.domains.chapters.schemas import (
    TerminologyCheckPublic,
    TerminologyCheckRequest,
    TerminologyFindingPublic,
)
from app.domains.chapters.terminology import DEFAULT_TERMINOLOGY_PACK, scan_text
from app.domains.knowledge.enums import KnowledgeRetrievalMode
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.schemas import (
    KnowledgeEvidenceListPublic,
    KnowledgeEvidencePublic,
    KnowledgeHitRef,
)
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import EngineeringIndustry, industry_needs_confirmation


def _parse_knowledge_hits(raw: str | None) -> list[KnowledgeHitRef]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[KnowledgeHitRef] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        kid = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        if kid and title:
            out.append(KnowledgeHitRef(id=kid, title=title))
    return out


class ChapterQueryMixin:
    def terminology_check(
        self,
        user: User,
        project_id: str,
        payload: TerminologyCheckRequest,
    ) -> TerminologyCheckPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        applicable = not industry_needs_confirmation(project.biz_type) and project.biz_type != EngineeringIndustry.OTHER.value
        enabled = bool(DEFAULT_TERMINOLOGY_PACK.rules)
        rows = self._chapters.list_for_project(project_id)
        if payload.chapter_id:
            rows = [row for row in rows if row.id == payload.chapter_id]
            if not rows:
                raise ChapterNotFoundError()
        titles = {node.id: node.title for node in self._outline.list_flat(project_id)}
        findings: list[TerminologyFindingPublic] = []
        scanned_chars = 0
        if applicable and enabled:
            for chapter in rows:
                content = chapter.content_md or ""
                scanned_chars += len(content)
                for item in scan_text(content, DEFAULT_TERMINOLOGY_PACK):
                    findings.append(
                        TerminologyFindingPublic(
                            **item,
                            chapter_id=chapter.id,
                            outline_node_id=chapter.outline_node_id,
                            chapter_title=titles.get(chapter.outline_node_id, "未命名章节"),
                            chapter_version=int(chapter.version or 1),
                        )
                    )
        result = TerminologyCheckPublic(
            project_id=project_id,
            applicable=applicable,
            enabled=enabled,
            pack_id=DEFAULT_TERMINOLOGY_PACK.pack_id,
            pack_version=DEFAULT_TERMINOLOGY_PACK.version,
            scanned_chapter_count=len(rows) if applicable else 0,
            scanned_chars=scanned_chars,
            hit_count=len(findings),
            items=findings,
        )
        record_activity(
            self._db,
            action="chapter.terminology_check",
            summary="检查正文术语",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="chapter",
            resource_id=payload.chapter_id,
            project_id=project_id,
            detail={
                "scope": "chapter" if payload.chapter_id else "project",
                "applicable": applicable,
                "enabled": enabled,
                "pack_version": DEFAULT_TERMINOLOGY_PACK.version,
                "chapter_versions": {row.id: int(row.version or 1) for row in rows},
                "scanned_chars": scanned_chars,
                "hit_count": len(findings),
            },
        )
        self._db.commit()
        return result

    def list_knowledge_evidence(
        self,
        user: User,
        project_id: str,
        chapter_id: str,
    ) -> KnowledgeEvidenceListPublic:
        """返回当前章节版本对应的知识注入证据（只读）。"""
        from sqlalchemy import select

        assert_project_access(self._db, user, project_id, write=False)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        rows = list(
            self._db.scalars(
                select(ChapterKnowledgeEvidence)
                .where(
                    ChapterKnowledgeEvidence.chapter_id == chapter.id,
                    ChapterKnowledgeEvidence.chapter_version == int(chapter.version or 1),
                )
                .order_by(ChapterKnowledgeEvidence.prompt_order.asc())
            )
        )
        # 对比当前资料 content_hash，标记过期
        item_ids = [r.knowledge_item_id for r in rows if r.knowledge_item_id]
        current_hashes: dict[str, str | None] = {}
        if item_ids:
            for item in self._db.scalars(
                select(KnowledgeItem).where(KnowledgeItem.id.in_(item_ids))
            ):
                current_hashes[item.id] = item.content_hash
        items: list[KnowledgeEvidencePublic] = []
        for row in rows:
            try:
                mode = KnowledgeRetrievalMode(row.retrieval_mode)
            except ValueError:
                mode = KnowledgeRetrievalMode.LEGACY_UNVERIFIABLE
            cur_hash = (
                current_hashes.get(row.knowledge_item_id)
                if row.knowledge_item_id
                else None
            )
            stale = bool(
                row.item_content_hash
                and cur_hash is not None
                and cur_hash != row.item_content_hash
            )
            items.append(
                KnowledgeEvidencePublic(
                    id=row.id,
                    chapter_id=row.chapter_id,
                    job_id=row.job_id,
                    chapter_version=row.chapter_version,
                    knowledge_item_id=row.knowledge_item_id,
                    knowledge_title_snapshot=row.knowledge_title_snapshot,
                    chunk_id=row.chunk_id,
                    heading_path=row.heading_path or "",
                    retrieval_mode=mode,
                    item_content_hash=row.item_content_hash,
                    excerpt_text=row.excerpt_text,
                    excerpt_hash=row.excerpt_hash,
                    prompt_order=row.prompt_order,
                    retriever_version=row.retriever_version,
                    knowledge_revision=row.knowledge_revision,
                    created_at=row.created_at,
                    stale=stale,
                )
            )
        # 旧稿仅有 knowledge_hits、无证据行：回退展示 legacy_unverifiable
        if not items:
            for order, hit in enumerate(
                _parse_knowledge_hits(chapter.knowledge_hits_json),
                start=1,
            ):
                items.append(
                    KnowledgeEvidencePublic(
                        id=f"legacy:{chapter.id}:{hit.id}:{order}",
                        chapter_id=chapter.id,
                        job_id=None,
                        chapter_version=int(chapter.version or 1),
                        knowledge_item_id=hit.id,
                        knowledge_title_snapshot=hit.title,
                        chunk_id=None,
                        heading_path="",
                        retrieval_mode=KnowledgeRetrievalMode.LEGACY_UNVERIFIABLE,
                        item_content_hash=None,
                        excerpt_text="（历史版本仅记录资料标题，无可核验摘录）",
                        excerpt_hash="",
                        prompt_order=order,
                        retriever_version="legacy",
                        knowledge_revision=None,
                        created_at=chapter.updated_at,
                        stale=False,
                    )
                )
        return KnowledgeEvidenceListPublic(
            items=items,
            unused_reason=chapter.knowledge_unused_reason,
            chapter_version=int(chapter.version or 1),
        )
