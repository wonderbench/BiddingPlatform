"""导出用例。"""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import FilePathEscapeError, export_rel_path as build_export_rel_path, resolve_stored_path
from app.domains.auth.models import User
from app.domains.chapters.qc import run_project_qc_unchecked
from app.domains.chapters.repository import ChapterRepository
from app.domains.chapters.errors import ChapterNotFoundError
from app.domains.export.enums import DownloadFormat, ExportStatus
from app.domains.export.errors import (
    ExportBlockedError,
    ExportImageInvalidError,
    ExportNotFoundError,
    ExportNotReadyError,
    ExportQcBlockedError,
)
from app.domains.export.models import Export
from app.domains.export.options import (
    options_to_payload,
    resolve_export_options,
    scan_blind_risks,
)
from app.domains.export.repository import ExportRepository
from app.domains.export.schemas import (
    ExportCheckItem,
    ExportImageIssue,
    ExportListPublic,
    ExportOptions,
    ExportPrefsPublic,
    ExportPrefsUpdateRequest,
    ExportPreflightPublic,
    ExportPublic,
    ExportStartRequest,
    ExportStartResponse,
)
from app.domains.images.refs import scan_export_image_issues
from app.domains.images.access import assert_gallery_image_access
from app.domains.images.enums import GalleryImageStatus
from app.domains.images.errors import GalleryImageNotFoundError, GalleryNotFoundError
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.score_coverage import compute_score_coverage
from app.domains.projects.access import assert_project_access
from app.domains.projects.models import Project
from app.domains.projects.repository import ProjectRepository
from app.integrations.docx_export import DocxExportOptions, build_project_docx

_REASON_LABEL = {
    "missing": "图片已删除",
    "file_missing": "图片文件缺失",
    "inaccessible": "无权限访问",
}


def export_content_fingerprint(flat: list, chapters: list) -> str:
    """参与渲染的目录与正文指纹：入队时记录，Worker 渲染前比对，防止导出未经预检的新稿。"""
    by_node = {c.outline_node_id: c.content_md or "" for c in chapters}
    rows = [
        [n.id, n.parent_id, int(n.level), n.title or "", by_node.get(n.id, "")] for n in flat
    ]
    return sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()


class ExportService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._outline = OutlineRepository(db)
        self._chapters = ChapterRepository(db)
        self._exports = ExportRepository(db)
        self._jobs = JobService(db)

    def _parse_options_json(self, raw: str | None) -> ExportOptions | None:
        if not raw:
            return None
        try:
            return ExportOptions.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValueError):
            return None

    def _file_ready(self, row: Export) -> bool:
        if row.status != ExportStatus.SUCCEEDED.value or not row.path:
            return False
        try:
            return resolve_stored_path(self.files_root(), row.path).is_file()
        except FilePathEscapeError:
            return False

    def _to_public(self, row: Export) -> ExportPublic:
        options = self._parse_options_json(row.options_json)
        return ExportPublic(
            id=row.id,
            project_id=row.project_id,
            status=row.status,
            error=row.error,
            created_at=row.created_at,
            download_ready=self._file_ready(row),
            profile=options.profile.value if options else None,
            blind_mode=bool(options.blind_mode) if options else False,
            options=options,
        )

    def _save_project_prefs(self, project: Project, options: ExportOptions) -> None:
        project.export_prefs_json = json.dumps(
            options.model_dump(mode="json"), ensure_ascii=False
        )

    def _check_header_background(
        self, user: User, files_root: Path, image_id: str | None
    ) -> tuple[bool, str]:
        if not image_id:
            return True, "未配置正文背景图"
        try:
            background = assert_gallery_image_access(
                self._db, user, image_id, write=False
            )
            background_path = files_root / (background.path or "")
            available = (
                background.status == GalleryImageStatus.READY.value
                and bool(background.path)
                and background_path.is_file()
            )
        except (GalleryImageNotFoundError, GalleryNotFoundError):
            available = False
        return (
            (True, "正文背景图可用（仅正文节使用）")
            if available
            else (False, "正文背景图不存在、无权访问或文件不可用")
        )

    def start_export(
        self,
        user: User,
        project_id: str,
        body: ExportStartRequest | None = None,
    ) -> ExportStartResponse:
        project = assert_project_access(self._db, user, project_id, write=True)
        options = resolve_export_options(body)

        flat = self._outline.list_flat(project_id)
        if not flat:
            raise ExportBlockedError("请先保存方案目录")

        chapters = self._chapters.list_for_project(project_id)
        has_content = any((c.content_md or "").strip() for c in chapters)
        if not has_content:
            raise ExportBlockedError("请至少完成一个章节的正文后再导出")

        titles = {n.id: n.title for n in flat}
        files_root = Path(get_settings().FILES_ROOT)
        background_ok, background_msg = self._check_header_background(
            user,
            files_root,
            None if options.blind_mode else options.header_background_key,
        )
        if not background_ok:
            raise ExportBlockedError(background_msg)
        image_issues = scan_export_image_issues(
            self._db, user, files_root, chapters, titles
        )
        allow_placeholder = bool(body and body.allow_image_placeholder)
        if image_issues and not allow_placeholder:
            raise ExportImageInvalidError(issues=image_issues)
        qc_errors = run_project_qc_unchecked(self._db, project_id).error_count
        if qc_errors and not (body and body.acknowledge_qc_errors):
            raise ExportQcBlockedError(qc_errors)

        if body and body.save_as_prefs:
            self._save_project_prefs(project, options)

        # 放行范围随 Job 固化：Worker 据此复核，超出即终止而不是照常出稿
        release_scope = {
            "content_fingerprint": export_content_fingerprint(flat, chapters),
            "acknowledged_qc_errors": qc_errors,
        }
        l1_nodes = [n for n in flat if int(n.level) == 1]
        # 分册：每个 L1 一条 Export；无 L1 时回退单文件
        if options.split_by_l1 and l1_nodes:
            export_items: list[dict] = []
            export_ids: list[str] = []
            for l1 in l1_nodes:
                export_id = str(uuid4())
                per_opts = options.model_copy(deep=True)
                per_opts.split_by_l1 = True
                per_opts.split_chapter_title = (l1.title or "").strip() or None
                self._exports.add(
                    Export(
                        id=export_id,
                        project_id=project_id,
                        status=ExportStatus.PENDING.value,
                        options_json=json.dumps(
                            per_opts.model_dump(mode="json"), ensure_ascii=False
                        ),
                    )
                )
                export_ids.append(export_id)
                export_items.append(
                    {
                        "export_id": export_id,
                        "l1_node_id": l1.id,
                        "title": l1.title,
                    }
                )
            first_id = export_ids[0]
            job = self._jobs.create_job(
                JobCreateInput(
                    type=JobType.EXPORT_DOCX.value,
                    project_id=project_id,
                    user_id=user.id,
                    payload={
                        "export_id": first_id,
                        "export_ids": export_items,
                        "blind_mode": options.blind_mode,
                        "options": options_to_payload(options),
                        "allow_image_placeholder": allow_placeholder,
                        **release_scope,
                    },
                )
            )
            self._db.commit()
            from app.domains.admin.logging import record_activity

            record_activity(
                self._db,
                action="export.start",
                summary="启动 DOCX 分册导出",
                actor_user_id=user.id,
                actor_username=user.username,
                resource_type="export",
                resource_id=first_id,
                project_id=project_id,
                detail={"job_id": job.id, "export_ids": export_ids},
            )
            self._record_qc_override(user, project_id, first_id, qc_errors)
            self._db.commit()
            return ExportStartResponse(
                job_id=job.id, export_id=first_id, export_ids=export_ids
            )

        export_id = str(uuid4())
        export_row = Export(
            id=export_id,
            project_id=project_id,
            status=ExportStatus.PENDING.value,
            options_json=json.dumps(options.model_dump(mode="json"), ensure_ascii=False),
        )
        self._exports.add(export_row)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.EXPORT_DOCX.value,
                project_id=project_id,
                user_id=user.id,
                payload={
                    "export_id": export_id,
                    "export_ids": [
                        {"export_id": export_id, "l1_node_id": None, "title": None}
                    ],
                    "blind_mode": options.blind_mode,
                    "options": options_to_payload(options),
                    "allow_image_placeholder": allow_placeholder,
                    **release_scope,
                },
            )
        )
        self._db.commit()
        from app.domains.admin.logging import record_activity

        record_activity(
            self._db,
            action="export.start",
            summary="启动 DOCX 导出",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="export",
            resource_id=export_id,
            project_id=project_id,
            detail={"job_id": job.id},
        )
        self._record_qc_override(user, project_id, export_id, qc_errors)
        self._db.commit()
        return ExportStartResponse(
            job_id=job.id, export_id=export_id, export_ids=[export_id]
        )

    def _record_qc_override(
        self, user: User, project_id: str, export_id: str, qc_errors: int
    ) -> None:
        """带着 error 级质检问题导出属显式越权确认，单独留痕。"""
        if not qc_errors:
            return
        from app.domains.admin.logging import record_activity

        record_activity(
            self._db,
            action="export.qc_override",
            summary="确认质检严重问题后继续导出",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="export",
            resource_id=export_id,
            project_id=project_id,
            detail={"qc_error_count": qc_errors},
        )

    def list_exports(self, user: User, project_id: str) -> ExportListPublic:
        assert_project_access(self._db, user, project_id, write=False)
        rows = self._exports.list_by_project(project_id)
        return ExportListPublic(items=[self._to_public(r) for r in rows])

    def get_prefs(self, user: User, project_id: str) -> ExportPrefsPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        stored = self._parse_options_json(project.export_prefs_json) or ExportOptions()
        # 读出时再 resolve，保证 blind_mode 匿名化、标题缺省与导出路径一致
        options = resolve_export_options(
            ExportStartRequest(options=stored, blind_mode=stored.blind_mode)
        )
        return ExportPrefsPublic(options=options)

    def update_prefs(
        self, user: User, project_id: str, body: ExportPrefsUpdateRequest
    ) -> ExportPrefsPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        options = resolve_export_options(
            ExportStartRequest(options=body.options, blind_mode=body.options.blind_mode)
        )
        self._save_project_prefs(project, options)
        self._db.commit()
        return ExportPrefsPublic(options=options)

    def preflight(self, user: User, project_id: str) -> ExportPreflightPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        flat = self._outline.list_flat(project_id)
        chapters = self._chapters.list_for_project(project_id)
        contents = [(c.content_md or "") for c in chapters]
        has_content = any(t.strip() for t in contents)
        heading_ok = bool(flat)
        titles = {n.id: n.title for n in flat}
        files_root = Path(get_settings().FILES_ROOT)
        raw_issues = scan_export_image_issues(
            self._db, user, files_root, chapters, titles
        )
        image_issues = [ExportImageIssue.model_validate(item) for item in raw_issues]
        image_count = sum(t.count("![") for t in contents)
        table_count = sum(
            1
            for t in contents
            for line in t.splitlines()
            if line.strip().startswith("|") and line.strip().endswith("|")
        )

        if not image_count:
            images_ok = True
            images_msg = "正文未引用 Markdown 图片"
        elif not image_issues:
            images_ok = True
            images_msg = f"正文含 Markdown 图片标记 {image_count} 处，图库引用均可解析"
        else:
            images_ok = False
            sample = "；".join(
                f"「{i.chapter_title or '未命名'}」{_REASON_LABEL.get(i.reason, i.reason)}"
                for i in image_issues[:3]
            )
            more = f"等 {len(image_issues)} 处" if len(image_issues) > 3 else f"共 {len(image_issues)} 处"
            images_msg = f"存在失效图片（{more}）：{sample}。默认阻断导出，确认后可以占位符继续"

        stored = self._parse_options_json(project.export_prefs_json) or ExportOptions()
        export_options = resolve_export_options(
            ExportStartRequest(options=stored, blind_mode=stored.blind_mode)
        )
        background_key = export_options.header_background_key
        background_ok, background_msg = self._check_header_background(
            user,
            files_root,
            None if export_options.blind_mode else background_key,
        )
        if export_options.blind_mode:
            background_msg = "匿名导出已移除正文背景图"

        checks = [
            ExportCheckItem(
                id="outline",
                ok=heading_ok,
                message="目录已保存，标题将映射为 Word 大纲" if heading_ok else "尚未保存目录",
            ),
            ExportCheckItem(
                id="content",
                ok=has_content,
                message="已有可导出正文" if has_content else "请至少完成一个章节正文",
            ),
            ExportCheckItem(
                id="images",
                ok=images_ok,
                message=images_msg,
            ),
            ExportCheckItem(
                id="header_background",
                ok=background_ok,
                message=background_msg,
            ),
            ExportCheckItem(
                id="tables",
                ok=True,
                message=f"正文含表格行约 {table_count} 行（将尝试转为可编辑表）",
            ),
        ]
        # 叶子无正文：不阻断导出（可编辑 DOCX 可手补），但须明示避免假绿灯
        parent_ids = {n.parent_id for n in flat if n.parent_id}
        leaves = [n for n in flat if n.id not in parent_ids]
        content_by_node = {
            c.outline_node_id: (c.content_md or "").strip() for c in chapters
        }
        empty_leaves = [
            n for n in leaves if not content_by_node.get(n.id, "").strip()
        ]
        if empty_leaves:
            checks.append(
                ExportCheckItem(
                    id="empty_chapters",
                    ok=True,
                    message=(
                        f"{len(empty_leaves)} 章无正文（导出仅保留标题，可稍后手补）"
                    ),
                )
            )
        elif leaves:
            checks.append(
                ExportCheckItem(
                    id="empty_chapters",
                    ok=True,
                    message="叶子章均有正文",
                )
            )
        coverage = compute_score_coverage(self._db, project_id)
        if coverage.total > 0:
            mat_n = len(coverage.material_unmapped)
            # 以技术方案类覆盖为准；材料/资信类仅提示核对附件
            if coverage.scheme_total <= 0:
                checks.append(
                    ExportCheckItem(
                        id="score_coverage",
                        ok=True,
                        message=(
                            f"评分项均为材料/资信类（{coverage.total} 项），"
                            "不要求目录映射；导出前请核对商务附件"
                        ),
                    )
                )
            elif coverage.scheme_mapped >= coverage.scheme_total:
                msg = (
                    f"技术评分项已映射 {coverage.scheme_mapped}/{coverage.scheme_total}"
                )
                if mat_n:
                    msg += f"；材料/资信类 {mat_n} 项不在目录映射范围，请核对商务附件"
                checks.append(
                    ExportCheckItem(id="score_coverage", ok=True, message=msg)
                )
            else:
                msg = (
                    f"技术评分项映射 {coverage.scheme_mapped}/{coverage.scheme_total}，"
                    "请核对方案响应完整性"
                )
                if mat_n:
                    msg += f"；另有材料类 {mat_n} 项请核对附件"
                checks.append(
                    ExportCheckItem(id="score_coverage", ok=False, message=msg)
                )
        blind_hits = scan_blind_risks(
            [*(n.title for n in flat), *contents],
        )
        qc = run_project_qc_unchecked(self._db, project_id)
        checks.append(
            ExportCheckItem(
                id="qc",
                ok=qc.error_count == 0,
                message=(
                    f"全文质检发现严重问题 {qc.error_count} 处，导出需显式确认"
                    if qc.error_count
                    else f"全文质检无严重问题（提示 {qc.warning_count} 处）"
                ),
            )
        )
        can_export = (
            heading_ok
            and has_content
            and images_ok
            and background_ok
            and qc.error_count == 0
        )
        return ExportPreflightPublic(
            checks=checks,
            blind_hits=blind_hits,
            can_export=can_export,
            image_issues=image_issues,
            qc_error_count=qc.error_count,
            qc_warning_count=qc.warning_count,
        )

    def get_export(self, user: User, export_id: str) -> ExportPublic:
        row = self._exports.get_by_id(export_id)
        if row is None:
            raise ExportNotFoundError()
        assert_project_access(self._db, user, row.project_id, write=False)
        return self._to_public(row)

    def resolve_download_path(self, user: User, export_id: str) -> tuple[Path, str]:
        row = self._exports.get_by_id(export_id)
        if row is None:
            raise ExportNotFoundError()
        project = assert_project_access(self._db, user, row.project_id, write=False)
        if row.status != ExportStatus.SUCCEEDED.value or not row.path:
            raise ExportNotReadyError()
        try:
            path = resolve_stored_path(self.files_root(), row.path)
        except FilePathEscapeError as exc:
            raise ExportNotReadyError("导出文件路径非法") from exc
        if not path.is_file():
            raise ExportNotReadyError("导出文件缺失，请重新导出")
        options = self._parse_options_json(row.options_json)
        if options and (options.split_chapter_title or "").strip():
            filename = f"{options.split_chapter_title.strip()}.docx"
        else:
            filename = f"{project.title or '投标文件'}.docx"
        safe_name = "".join(c if c not in '\\/:*?"<>|' else "_" for c in filename)
        if not safe_name.lower().endswith(".docx"):
            safe_name += ".docx"
        return path, safe_name

    @staticmethod
    def _safe_download_filename(title: str, suffix: str) -> str:
        base = "".join(c if c not in '\\/:*?\"<>|' else "_" for c in title).strip()
        return f"{base or '投标文件'}{suffix}"

    @staticmethod
    def _content_disposition(filename: str) -> str:
        """同时提供 ASCII 回退与 RFC 5987 中文文件名。"""
        return f'attachment; filename="download"; filename*=UTF-8\'\'{quote(filename)}'

    @staticmethod
    def _render_docx(
        project_title: str,
        sections: list[tuple[int, str, str | None, str | None]],
    ) -> bytes:
        """目录/单章下载不建 Job、不落临时文件，复用正式 DOCX 渲染器。"""
        options = DocxExportOptions(
            cover_enabled=False,
            toc_mode="none",
            include_score_index=False,
            chapter_section_break=False,
        )
        doc = build_project_docx(project_title, sections, options=options)
        buffer = BytesIO()
        doc.save(buffer)
        return buffer.getvalue()

    def download_outline(
        self, user: User, project_id: str, format: DownloadFormat
    ) -> tuple[bytes, str, str]:
        project = assert_project_access(self._db, user, project_id, write=False)
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise ExportBlockedError("请先保存方案目录")

        title = f"{project.title or '投标文件'}-目录"
        if format == DownloadFormat.MARKDOWN:
            payload = "\n".join(
                f"{'#' * min(max(int(node.level), 1), 6)} {node.title.strip() or '未命名'}"
                for node in flat
            ).encode("utf-8")
            return (
                payload,
                "text/markdown; charset=utf-8",
                self._content_disposition(self._safe_download_filename(title, ".md")),
            )

        payload = self._render_docx(
            project.title or "投标文件",
            [(node.level, node.title, None, node.id) for node in flat],
        )
        return (
            payload,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            self._content_disposition(self._safe_download_filename(title, ".docx")),
        )

    def download_chapter(
        self, user: User, project_id: str, chapter_id: str, format: DownloadFormat
    ) -> tuple[bytes, str, str]:
        project = assert_project_access(self._db, user, project_id, write=False)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        node = self._outline.get_node(project_id, chapter.outline_node_id)
        title = (node.title if node else "未命名章节").strip() or "未命名章节"
        content = chapter.content_md or ""

        if format == DownloadFormat.MARKDOWN:
            payload = f"# {title}\n\n{content}".encode("utf-8")
            return (
                payload,
                "text/markdown; charset=utf-8",
                self._content_disposition(self._safe_download_filename(title, ".md")),
            )

        payload = self._render_docx(
            project.title or "投标文件",
            [(1, title, content, chapter.outline_node_id)],
        )
        return (
            payload,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            self._content_disposition(self._safe_download_filename(title, ".docx")),
        )

    @staticmethod
    def export_rel_path(project_id: str, export_id: str) -> str:
        return build_export_rel_path(project_id, export_id)

    @staticmethod
    def export_file_path(project_id: str, export_id: str) -> Path:
        root = Path(get_settings().FILES_ROOT)
        return resolve_stored_path(root, build_export_rel_path(project_id, export_id))

    @staticmethod
    def files_root() -> Path:
        return Path(get_settings().FILES_ROOT)
