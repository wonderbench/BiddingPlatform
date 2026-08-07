"""导出用例。"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.models import User
from app.domains.chapters.repository import ChapterRepository
from app.domains.export.enums import ExportStatus
from app.domains.export.errors import ExportBlockedError, ExportNotFoundError, ExportNotReadyError
from app.domains.export.models import Export
from app.domains.export.repository import ExportRepository
from app.domains.export.schemas import ExportPublic, ExportStartRequest, ExportStartResponse
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access
from app.domains.projects.repository import ProjectRepository


class ExportService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._outline = OutlineRepository(db)
        self._chapters = ChapterRepository(db)
        self._exports = ExportRepository(db)
        self._jobs = JobService(db)

    def _to_public(self, row: Export) -> ExportPublic:
        ready = (
            row.status == ExportStatus.SUCCEEDED.value
            and row.path is not None
            and Path(row.path).is_file()
        )
        return ExportPublic(
            id=row.id,
            project_id=row.project_id,
            status=row.status,
            path=row.path,
            error=row.error,
            created_at=row.created_at,
            download_ready=ready,
        )

    def start_export(
        self,
        user: User,
        project_id: str,
        *,
        blind_mode: bool = False,
    ) -> ExportStartResponse:
        assert_project_access(self._db, user, project_id, write=True)

        flat = self._outline.list_flat(project_id)
        if not flat:
            raise ExportBlockedError("请先保存方案目录")

        chapters = self._chapters.list_for_project(project_id)
        has_content = any((c.content_md or "").strip() for c in chapters)
        if not has_content:
            raise ExportBlockedError("请至少完成一个章节的正文后再导出")

        export_id = str(uuid4())
        export_row = Export(
            id=export_id,
            project_id=project_id,
            status=ExportStatus.PENDING.value,
        )
        self._exports.add(export_row)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.EXPORT_DOCX.value,
                project_id=project_id,
                user_id=user.id,
                payload={"export_id": export_id, "blind_mode": blind_mode},
            )
        )
        self._db.commit()
        return ExportStartResponse(job_id=job.id, export_id=export_id)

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
        path = Path(row.path)
        if not path.is_file():
            raise ExportNotReadyError("导出文件缺失，请重新导出")
        filename = f"{project.title or '投标文件'}.docx"
        safe_name = "".join(c if c not in '\\/:*?"<>|' else "_" for c in filename)
        if not safe_name.lower().endswith(".docx"):
            safe_name += ".docx"
        return path, safe_name

    @staticmethod
    def export_file_path(project_id: str, export_id: str) -> Path:
        root = Path(get_settings().FILES_ROOT)
        return root / project_id / "exports" / f"{export_id}.docx"

    @staticmethod
    def files_root() -> Path:
        return Path(get_settings().FILES_ROOT)
