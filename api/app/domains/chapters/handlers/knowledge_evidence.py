"""章节撰写的知识库命中与证据落库。"""

from __future__ import annotations

import hashlib
import json

from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.chapters.models import Chapter, ChapterKnowledgeEvidence
from app.domains.knowledge.matching import (
    KnowledgeFragment,
    KnowledgeMatchResult,
    match_knowledge_excerpts,
    RETRIEVER_VERSION,
)
from app.domains.outline.models import OutlineNode
from app.domains.projects.models import Project


def _resolve_knowledge_match(
    db: Session,
    *,
    project: Project | None,
    outline_node_id: str | None,
    node_title: str,
    score_query_text: str | None,
) -> KnowledgeMatchResult:
    """按节点/项目策略匹配知识；资产主体固定为 project.user_id。"""
    from app.domains.knowledge.enums import KnowledgeRetrievalMode
    from app.domains.knowledge.policy import KnowledgePolicyService

    if project is None:
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="mode_none",
            retrieval_mode=KnowledgeRetrievalMode.NONE.value,
        )
    node = db.get(OutlineNode, outline_node_id) if outline_node_id else None
    effective = KnowledgePolicyService(db).resolve_effective_for_node(project, node)
    result = match_knowledge_excerpts(
        db,
        project.user_id,
        node_title,
        score_query_text=score_query_text,
        mode=effective.mode,
        selected_ids=effective.knowledge_ids or None,
    )
    # 证据记录有效模式（节点白名单优先于 matching 的 selected/auto）
    result.retrieval_mode = effective.retrieval_mode
    return result


def _excerpt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _publish_knowledge_evidence(
    db: Session,
    *,
    chapter: Chapter,
    job_id: str | None,
    fragments: list[KnowledgeFragment],
    retrieval_mode: str,
    unused_reason: str | None,
    retriever_version: str = RETRIEVER_VERSION,
) -> None:
    """与正文同事务写入证据；仅在版本检查与 fencing 通过后调用。"""
    chapter.knowledge_unused_reason = unused_reason if not fragments else None
    for frag in fragments:
        db.add(
            ChapterKnowledgeEvidence(
                id=str(uuid4()),
                chapter_id=chapter.id,
                job_id=job_id,
                chapter_version=int(chapter.version or 1),
                knowledge_item_id=frag.knowledge_item_id,
                knowledge_title_snapshot=frag.knowledge_title,
                chunk_id=frag.chunk_id,
                heading_path=frag.heading_path or "",
                retrieval_mode=retrieval_mode,
                item_content_hash=frag.item_content_hash,
                excerpt_text=frag.excerpt_text,
                excerpt_hash=_excerpt_hash(frag.excerpt_text),
                prompt_order=frag.prompt_order,
                retriever_version=retriever_version,
                knowledge_revision=frag.item_content_hash,
            )
        )


def _serialize_knowledge_hits(hits: list) -> str:
    """命中条目仅落 id/title，不落摘录全文（与证据表双写兼容窗）。"""
    payload = [{"id": h.id, "title": h.title} for h in hits]
    return json.dumps(payload, ensure_ascii=False)


def _serialize_knowledge_hits_from_fragments(fragments: list[KnowledgeFragment]) -> str:
    """由证据片段推导 hits，保持条目顺序去重。"""
    seen: set[str] = set()
    payload: list[dict[str, str]] = []
    for frag in fragments:
        if frag.knowledge_item_id in seen:
            continue
        seen.add(frag.knowledge_item_id)
        payload.append({"id": frag.knowledge_item_id, "title": frag.knowledge_title})
    return json.dumps(payload, ensure_ascii=False)
