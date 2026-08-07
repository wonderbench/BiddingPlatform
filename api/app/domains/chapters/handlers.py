"""章节 Job 处理器。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.jobs.models import Job
from app.domains.knowledge.repository import KnowledgeRepository
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm import openai_compat

logger = logging.getLogger(__name__)

PLAN_EXCERPT_LIMIT = 4000
PARSE_SNIPPET_LIMIT = 4000
KNOWLEDGE_TITLE_LIMIT = 10


class ChapterJobError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _plan_excerpt(db: Session, project_id: str) -> str:
    row = db.get(WritingPlan, project_id)
    if row is None or not row.content_md:
        return "（暂无写作规划，请结合目录标题与招文自行展开。）"
    text = row.content_md.strip()
    if len(text) > PLAN_EXCERPT_LIMIT:
        return text[:PLAN_EXCERPT_LIMIT] + "\n…（规划已截断）"
    return text


def _knowledge_titles(db: Session, user_id: str) -> str:
    titles = KnowledgeRepository(db).list_ready_titles(user_id, limit=KNOWLEDGE_TITLE_LIMIT)
    if not titles:
        return "（暂无知识库资料）"
    return "\n".join(f"- {t}" for t in titles)


def _node_title(nodes: dict[str, OutlineNode], node_id: str) -> str:
    node = nodes.get(node_id)
    return node.title if node else "未命名章节"


def _generate_chapter_content(
    db: Session,
    *,
    user_id: str,
    project_id: str,
    chapter: Chapter,
    node_title: str,
    model_ref_override: str | None,
    rewrite: bool,
    job_id: str | None = None,
) -> str:
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.write_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.plan_model_ref

    resolved = resolve_llm_for_user(
        db,
        user_id,
        model_ref=model_ref_override,
        default_ref=default_ref,
    )

    parse_ctx = build_parse_context(db, project_id, md_limit=PARSE_SNIPPET_LIMIT)
    plan_ctx = _plan_excerpt(db, project_id)
    knowledge_ctx = _knowledge_titles(db, user_id)
    action = "重写" if rewrite else "撰写"
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标技术文件撰写专家。根据写作规划、招文摘录与目录章节标题，"
                f"{action}该章节的中文 Markdown 正文。要求条理清晰、贴合招标要求，"
                "不编造与招文矛盾的硬性承诺与数据。只输出正文 Markdown，不要解释。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"## 章节标题\n{node_title}\n\n"
                f"## 写作规划摘录\n{plan_ctx}\n\n"
                f"## 招文与解析摘录\n{parse_ctx}\n\n"
                f"## 可用知识库资料（仅标题，供参考）\n{knowledge_ctx}\n\n"
                f"请{action}本章正文。"
            ),
        ),
    ]
    operation = "rewrite_chapter" if rewrite else "write_chapter"
    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
        )
    except LlmError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=operation,
            status="failed",
            error_code="llm_error",
        )
        raise

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
    )
    chapter.model_used = resolved.model_ref
    return llm_out.content


def handle_write_chapters(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    node_ids: list[str] | None = payload.get("node_ids")
    model_ref_override = payload.get("model_ref")

    outline_repo = OutlineRepository(db)
    flat = outline_repo.list_flat(project_id)
    if not flat:
        raise ChapterJobError("方案目录为空，无法编写章节")

    nodes_map = {n.id: n for n in flat}
    leaves = leaf_outline_nodes(flat)
    if node_ids:
        allowed = {n.id for n in leaves}
        target_nodes = [nodes_map[nid] for nid in node_ids if nid in allowed]
        if not target_nodes:
            raise ChapterJobError("未找到可编写的叶子章节")
    else:
        target_nodes = leaves

    chapter_repo = ChapterRepository(db)
    chapter_repo.ensure_for_leaves(project_id, leaves)
    chapters = chapter_repo.list_by_outline_nodes(project_id, [n.id for n in target_nodes])
    by_node = {c.outline_node_id: c for c in chapters}

    written = 0
    errors: list[str] = []
    for node in target_nodes:
        chapter = by_node.get(node.id)
        if chapter is None:
            continue
        if chapter.status == ChapterStatus.DONE.value and (chapter.content_md or "").strip():
            continue
        chapter.status = ChapterStatus.GENERATING.value
        db.commit()
        try:
            content = _generate_chapter_content(
                db,
                user_id=user_id,
                project_id=project_id,
                chapter=chapter,
                node_title=node.title,
                model_ref_override=model_ref_override,
                rewrite=False,
                job_id=job.id,
            )
            chapter.content_md = content
            chapter.status = ChapterStatus.DRAFT.value
            chapter.version += 1
            db.commit()
            written += 1
        except LlmError as exc:
            chapter.status = ChapterStatus.FAILED.value
            db.commit()
            errors.append(f"「{node.title}」：{exc.message}")
        except Exception as exc:  # noqa: BLE001
            logger.exception("write chapter failed node=%s", node.id)
            chapter.status = ChapterStatus.FAILED.value
            db.commit()
            errors.append(f"「{node.title}」：生成失败")

    if errors and written == 0:
        raise ChapterJobError("章节编写失败：" + "；".join(errors))

    result: dict = {"project_id": project_id, "written": written}
    if errors:
        result["errors"] = errors
    return result


def handle_rewrite_chapter(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    chapter_id = payload.get("chapter_id")
    if not chapter_id:
        raise ChapterJobError("Job 缺少 chapter_id")

    chapter_repo = ChapterRepository(db)
    chapter = chapter_repo.get_for_project(project_id, chapter_id)
    if chapter is None:
        raise ChapterJobError("章节不存在")

    flat = OutlineRepository(db).list_flat(project_id)
    nodes_map = {n.id: n for n in flat}
    node_title = _node_title(nodes_map, chapter.outline_node_id)

    chapter.status = ChapterStatus.GENERATING.value
    db.commit()
    try:
        content = _generate_chapter_content(
            db,
            user_id=user_id,
            project_id=project_id,
            chapter=chapter,
            node_title=node_title,
            model_ref_override=payload.get("model_ref"),
            rewrite=True,
            job_id=job.id,
        )
        chapter.content_md = content
        chapter.status = ChapterStatus.DRAFT.value
        chapter.version += 1
        db.commit()
    except LlmError as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        raise ChapterJobError(exc.message) from exc
    except Exception as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        logger.exception("rewrite chapter failed id=%s", chapter_id)
        raise ChapterJobError("章节重写失败") from exc

    return {"chapter_id": chapter_id, "chars": len(chapter.content_md)}
