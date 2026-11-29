"""DOCX 导出 Job 处理器。"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from io import BytesIO
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import atomic_publish_bytes, export_rel_path
from app.domains.auth.models import User
from app.domains.chapters.repository import ChapterRepository
from app.domains.export.enums import ExportStatus
from app.domains.export.models import Export
from app.domains.export.options import options_from_payload
from app.domains.export.score_index import build_score_index_rows, load_scores_from_parse_row
from app.domains.chapters.qc import run_project_qc_unchecked
from app.domains.export.service import ExportService, export_content_fingerprint
from app.domains.export.split import (
    Section,
    apply_promoted_heading_numbers,
    filter_sections_for_l1,
    promote_outline_levels,
)
from app.domains.images.access import assert_gallery_image_access
from app.domains.images.errors import GalleryImageNotFoundError, GalleryNotFoundError
from app.domains.images.refs import GALLERY_FILE_RE, scan_export_image_issues
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.projects.models import Project
from app.integrations.docx_export import DocxExportOptions, build_project_docx

logger = logging.getLogger(__name__)


class ExportJobError(Exception):
    """导出 Job 业务失败。retryable=False 表示确定性错误（如内容已变更），勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _fail_export(export_row: Export, message: str) -> None:
    export_row.status = ExportStatus.FAILED.value
    export_row.error = message


def _make_gallery_image_resolver(db: Session, files_root: Path, user: User):
    """将正文中的图库鉴权 URL 解析为本地文件路径；须通过图库可见性断言。"""

    def resolve(url: str) -> Path | None:
        match = GALLERY_FILE_RE.search(url or "")
        if not match:
            return None
        try:
            # 复用图库 access：禁止把他人私有图嵌入导出 DOCX
            row = assert_gallery_image_access(db, user, match.group(1), write=False)
        except (GalleryImageNotFoundError, GalleryNotFoundError):
            return None
        if not (row.path or "").strip():
            return None
        path = files_root / row.path
        return path if path.is_file() else None

    return resolve


def _resolve_header_background(
    db: Session, files_root: Path, user: User, image_id: str | None
) -> Path | None:
    if not image_id:
        return None
    try:
        image = assert_gallery_image_access(db, user, image_id, write=False)
    except (GalleryImageNotFoundError, GalleryNotFoundError) as exc:
        raise ExportJobError("正文背景图不存在或无权访问") from exc
    path = files_root / (image.path or "")
    if not image.path or not path.is_file():
        raise ExportJobError("正文背景图文件缺失")
    return path


def _to_docx_options(payload: dict) -> DocxExportOptions:
    options = options_from_payload(payload)
    hs = options.heading_styles
    ts = options.table_style

    def _heading(h) -> tuple[str, float, str]:
        return (
            h.font_cn or options.font_cn,
            float(h.size_pt if h.size_pt is not None else options.body_font_size_pt),
            h.align,
        )

    margin_legacy = (
        options.margin_mm if options.margin_mm is not None else options.margin_top_mm
    )
    return DocxExportOptions(
        paper_size=options.paper_size,
        font_cn=options.font_cn,
        font_en=options.font_en,
        body_font_size_pt=options.body_font_size_pt,
        line_height=options.line_height,
        margin_mm=margin_legacy,
        margin_top_mm=options.margin_top_mm,
        margin_bottom_mm=options.margin_bottom_mm,
        margin_left_mm=options.margin_left_mm,
        margin_right_mm=options.margin_right_mm,
        header_distance_mm=options.header_distance_mm,
        footer_distance_mm=options.footer_distance_mm,
        page_numbers=options.page_numbers,
        page_number_align=options.page_number_align,
        page_number_format=options.page_number_format,
        include_static_toc=options.include_static_toc,
        toc_mode=options.toc_mode or "none",
        toc_max_level=options.toc_max_level,
        toc_leader=options.toc_leader,
        header_text=options.header_text,
        blind_mode=options.blind_mode,
        heading_h1=_heading(hs.h1),
        heading_h2=_heading(hs.h2),
        heading_h3=_heading(hs.h3),
        table_outer_border_pt=ts.outer_border_pt,
        table_inner_border_pt=ts.inner_border_pt,
        table_header_fill=ts.header_fill,
        table_odd_row_fill=ts.odd_row_fill,
        table_even_row_fill=ts.even_row_fill,
        include_score_index=options.include_score_index,
        chapter_section_break=options.chapter_section_break,
        cover_enabled=options.cover_enabled,
        number_body_subtitles=bool(options.split_by_l1),
    )


def _parse_export_items(payload: dict) -> list[dict]:
    """兼容旧 Job（仅 export_id）与新分册 payload（export_ids 列表）。"""
    raw = payload.get("export_ids")
    if isinstance(raw, list) and raw:
        items: list[dict] = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("export_id"):
                items.append(entry)
            elif isinstance(entry, str) and entry:
                items.append({"export_id": entry, "l1_node_id": None, "title": None})
        if items:
            return items
    export_id = payload.get("export_id")
    if not export_id:
        return []
    return [{"export_id": export_id, "l1_node_id": None, "title": None}]


def _release_scope_violation(
    db: Session,
    payload: dict,
    project_id: str,
    actor: User,
    files_root: Path,
    flat: list,
    chapters: list,
) -> str | None:
    """按实际渲染输入复核入队时的预检放行范围；返回终止原因，None 表示可渲染。"""
    expected = payload.get("content_fingerprint")
    # 旧 Job 无指纹：仍复核图片与质检，只跳过正文比对
    if expected and expected != export_content_fingerprint(flat, chapters):
        return "内容已变更，请重新预检后导出"
    if not payload.get("allow_image_placeholder"):
        titles = {n.id: n.title for n in flat}
        if scan_export_image_issues(db, actor, files_root, chapters, titles):
            return "正文图片已不可用，请重新预检后导出"
    acknowledged = payload.get("acknowledged_qc_errors")
    if acknowledged is not None:
        if run_project_qc_unchecked(db, project_id).error_count > int(acknowledged):
            return "质检出现新的严重问题，请重新预检后导出"
    return None


def handle_export_docx(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="export_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ExportJobError("Job 缺少 project_id")
    if not user_id:
        raise ExportJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    export_items = _parse_export_items(payload)
    if not export_items:
        raise ExportJobError("Job 缺少 export_id")

    export_rows: list[Export] = []
    for item in export_items:
        row = db.get(Export, item["export_id"])
        if row is None:
            raise ExportJobError("导出记录不存在")
        row.status = ExportStatus.RUNNING.value
        row.error = None
        export_rows.append(row)
    db.commit()

    primary = export_rows[0]
    try:
        project = db.get(Project, project_id)
        if project is None:
            for row in export_rows:
                _fail_export(row, "项目不存在")
            db.commit()
            raise ExportJobError("项目不存在")

        flat = OutlineRepository(db).list_flat(project_id)
        if not flat:
            for row in export_rows:
                _fail_export(row, "目录为空，无法导出")
            db.commit()
            raise ExportJobError("目录为空，无法导出")

        chapters = ChapterRepository(db).list_for_project(project_id)
        by_outline = {c.outline_node_id: c for c in chapters}
        has_content = any((c.content_md or "").strip() for c in chapters)
        if not has_content:
            for row in export_rows:
                _fail_export(row, "没有可导出的章节正文")
            db.commit()
            raise ExportJobError("没有可导出的章节正文")

        resolved = options_from_payload(payload)
        docx_options = _to_docx_options(payload)

        sections: list[Section] = []
        for node in flat:
            chapter = by_outline.get(node.id)
            content: str | None = None
            if chapter and (chapter.content_md or "").strip():
                content = chapter.content_md
            sections.append((node.level, node.title, content, node.id))

        parse_row = db.get(ParseResult, project_id)
        raw_scores = load_scores_from_parse_row(parse_row)
        score_index_rows = None
        if docx_options.include_score_index:
            score_index_rows = build_score_index_rows(
                raw_scores,
                flat,
                load_score_refs=OutlineRepository.loads_score_refs,
            )
            if not score_index_rows:
                score_index_rows = None

        actor = db.get(User, user_id)
        if actor is None:
            for row in export_rows:
                _fail_export(row, "导出用户不存在")
            db.commit()
            raise ExportJobError("导出用户不存在")

        files_root = Path(get_settings().FILES_ROOT)
        blocked = _release_scope_violation(
            db, payload, project_id, actor, files_root, flat, chapters
        )
        if blocked:
            for row in export_rows:
                _fail_export(row, blocked)
            db.commit()
            raise ExportJobError(blocked, retryable=False)
        resolve_image = _make_gallery_image_resolver(db, files_root, actor)
        header_background = _resolve_header_background(
            db,
            files_root,
            actor,
            None if docx_options.blind_mode else resolved.header_background_key,
        )
        docx_options = replace(docx_options, header_background_path=header_background)
        split_mode = bool(resolved.split_by_l1) and any(
            item.get("l1_node_id") for item in export_items
        )

        paths: list[str] = []
        for item, export_row in zip(export_items, export_rows, strict=True):
            l1_id = item.get("l1_node_id")
            if split_mode and l1_id:
                sub = filter_sections_for_l1(sections, str(l1_id))
                if not sub:
                    _fail_export(export_row, f"未找到一级章节点 {l1_id}")
                    db.commit()
                    raise ExportJobError(f"未找到一级章节点 {l1_id}")
                use_sections = apply_promoted_heading_numbers(
                    promote_outline_levels(sub)
                )
                # 分册：关闭评分索引（resolve 已关；双保险）
                score_rows = None
            else:
                use_sections = sections
                score_rows = score_index_rows

            doc = build_project_docx(
                project.title,
                use_sections,
                blind_mode=docx_options.blind_mode,
                score_index_rows=score_rows,
                resolve_image=resolve_image,
                options=docx_options,
            )
            rel = export_rel_path(project_id, export_row.id)
            buffer = BytesIO()
            doc.save(buffer)
            out_path = atomic_publish_bytes(files_root, rel, buffer.getvalue())
            paths.append(str(out_path))
            export_row.path = rel

        # 文件落盘后、正式 Export 写回前 CAS；失败不改共享 Export 记录
        try:
            require_publish(db, job, claim)
        except LeaseLostError as exc:
            db.rollback()
            raise ExportJobError(exc.message) from exc

        for item, export_row in zip(export_items, export_rows, strict=True):
            export_row.status = ExportStatus.SUCCEEDED.value
            per_opts = resolved.model_copy(deep=True)
            if item.get("title"):
                per_opts.split_chapter_title = str(item["title"])
            if item.get("l1_node_id"):
                per_opts.split_by_l1 = True
            export_row.options_json = json.dumps(
                per_opts.model_dump(mode="json"),
                ensure_ascii=False,
            )

        from app.domains.jobs.fencing import write_publication_receipt

        write_publication_receipt(
            job,
            claim,
            phase="export_committed",
            extra={
                "export_id": primary.id,
                "export_ids": [r.id for r in export_rows],
                "path": paths[0] if paths else None,
                "paths": paths,
            },
        )
        db.commit()

        logger.info(
            "export_docx succeeded project=%s exports=%s paths=%s",
            project_id,
            [r.id for r in export_rows],
            paths,
        )
        return {
            "export_id": primary.id,
            "export_ids": [r.id for r in export_rows],
            "path": paths[0] if paths else None,
            "paths": paths,
            "formal_published": True,
            "publish_phase": "export_committed",
        }
    except ExportJobError:
        raise
    except LeaseLostError as exc:
        db.rollback()
        raise ExportJobError(exc.message) from exc
    except Exception as exc:  # noqa: BLE001
        # 仅在仍持有正式写回权时标记 Export 失败
        msg = f"{type(exc).__name__}: {exc}"
        try:
            require_publish(db, job, claim)
            for row in export_rows:
                _fail_export(row, msg)
            db.commit()
        except LeaseLostError:
            db.rollback()
        raise ExportJobError(msg) from exc
