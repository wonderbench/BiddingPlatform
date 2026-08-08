"""章节 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.jobs.models import Job
from app.domains.knowledge.matching import match_knowledge_excerpts
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import resolve_scores_by_refs
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.jobs.progress import publish_job_progress
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm import openai_compat

logger = logging.getLogger(__name__)

PLAN_EXCERPT_LIMIT = 2800
PARSE_SNIPPET_LIMIT = 2800
# 流式撰写：正文增量落库阈值（字数或时间）— 优先可见进度
STREAM_COMMIT_MIN_CHARS = 120
STREAM_COMMIT_MIN_SEC = 0.35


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


def _node_title(nodes: dict[str, OutlineNode], node_id: str) -> str:
    node = nodes.get(node_id)
    return node.title if node else "未命名章节"


def _chapter_score_prompt_section(
    db: Session,
    project_id: str,
    score_refs: list[str] | None,
) -> str:
    """按目录节点 score_refs 拼装本章须回应的评分点段落。"""
    if not score_refs:
        return ""
    row = db.get(ParseResult, project_id)
    if row is None:
        return ""
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        raw_scores = []
    matched = resolve_scores_by_refs(raw_scores, score_refs)
    if not matched:
        return ""
    lines: list[str] = []
    for item in matched:
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        lines.append(f"- {item['name']}{pts_s}")
        detail = str(item.get("detail") or "").strip()
        if detail and detail != item["name"]:
            clipped = detail if len(detail) <= 500 else detail[:500] + "…"
            lines.append(f"  细则：{clipped}")
    return "## 本章须响应的评分点\n" + "\n".join(lines)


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
    outline_node_id: str | None = None,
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
    score_refs: list[str] | None = None
    target_words = 0
    if outline_node_id:
        outline_node = db.get(OutlineNode, outline_node_id)
        if outline_node is not None:
            score_refs = OutlineRepository.loads_score_refs(outline_node.score_refs_json)
            target_words = int(outline_node.target_words or 0)
    score_section = _chapter_score_prompt_section(db, project_id, score_refs)
    # 先解析评分点文本，再供 FTS5 + 标题分块匹配知识库
    score_query_text = score_section.replace("## 本章须响应的评分点\n", "").strip() or None
    project = db.get(Project, project_id)
    explicit_ids: list[str] = []
    if project is not None and project.knowledge_ids_json:
        try:
            raw = json.loads(project.knowledge_ids_json)
            if isinstance(raw, list):
                explicit_ids = [str(x) for x in raw if str(x).strip()]
        except json.JSONDecodeError:
            explicit_ids = []
    knowledge_ctx = match_knowledge_excerpts(
        db,
        user_id,
        node_title,
        score_query_text=score_query_text,
        explicit_ids=explicit_ids or None,
    )
    length_hint = (
        f"本章目标篇幅约 {target_words} 字，请控制在合理区间内写完，勿无谓注水。"
        if target_words > 0
        else ""
    )
    action = "重写" if rewrite else "撰写"
    system_tail = (
        "必须逐项回应用户消息中「本章须响应的评分点」所列条目，勿遗漏关键要求。"
        if score_section
        else ""
    )
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标技术文件撰写专家。根据写作规划、招文摘录、目录章节标题与知识库摘录，"
                f"{action}该章节的中文 Markdown 正文。要求条理清晰、贴合招标要求，"
                "可合理引用知识库中的既有表述，但不编造与招文矛盾的硬性承诺与数据。"
                f"{system_tail}"
                f"{length_hint}"
                "只输出正文 Markdown，不要解释。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"## 章节标题\n{node_title}\n\n"
                f"## 写作规划摘录\n{plan_ctx}\n\n"
                f"## 招文与解析摘录\n{parse_ctx}\n\n"
                + (f"{score_section}\n\n" if score_section else "")
                + f"## 知识库摘录（FTS5 匹配）\n{knowledge_ctx}\n\n"
                + (f"## 目标字数\n约 {target_words} 字\n\n" if target_words > 0 else "")
                + f"请{action}本章正文。"
            ),
        ),
    ]
    operation = "rewrite_chapter" if rewrite else "write_chapter"
    chapter_id = chapter.id
    last_commit_len = 0
    last_commit_at = time.monotonic()

    def _commit_partial(accumulated: str) -> None:
        """流式过程中按阈值增量写入 content_md，并推 Job 中间 result。"""
        nonlocal last_commit_len, last_commit_at
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        if grew < STREAM_COMMIT_MIN_CHARS and (now - last_commit_at) < STREAM_COMMIT_MIN_SEC:
            return
        row = db.get(Chapter, chapter_id)
        if row is None:
            return
        row.content_md = accumulated
        db.commit()
        last_commit_len = len(accumulated)
        last_commit_at = now
        if job_id:
            job_row = db.get(Job, job_id)
            if job_row is not None:
                # SSE 推送近期正文尾部，避免整章重复塞满事件
                tail = accumulated[-1200:] if len(accumulated) > 1200 else accumulated
                publish_job_progress(
                    db,
                    job_row,
                    {
                        "stream": operation,
                        "chapter_id": chapter_id,
                        "chars": len(accumulated),
                        "stream_text": tail,
                    },
                )

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            on_delta=_commit_partial,
        )
    except LlmError:
        # 中途失败：已落库的局部正文保留，由调用方置 FAILED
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
    row = db.get(Chapter, chapter_id) or chapter
    row.model_used = resolved.model_ref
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
    force = bool(payload.get("force"))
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
        if (
            not force
            and chapter.status
            in (
                ChapterStatus.DONE.value,
                ChapterStatus.DRAFT.value,
            )
            and (chapter.content_md or "").strip()
        ):
            # 已有正文则跳过；force=True（重新生成）或 rewrite 入口才覆盖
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
                outline_node_id=node.id,
            )
            chapter.content_md = content
            chapter.status = ChapterStatus.DRAFT.value
            chapter.version += 1
            db.commit()
            written += 1
        except LlmError as exc:
            # 保留流式已写入的局部 content_md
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
            outline_node_id=chapter.outline_node_id,
        )
        chapter.content_md = content
        chapter.status = ChapterStatus.DRAFT.value
        chapter.version += 1
        db.commit()
    except LlmError as exc:
        # 保留流式已写入的局部 content_md
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        raise ChapterJobError(exc.message) from exc
    except Exception as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        logger.exception("rewrite chapter failed id=%s", chapter_id)
        raise ChapterJobError("章节重写失败") from exc

    return {"chapter_id": chapter_id, "chars": len(chapter.content_md)}
