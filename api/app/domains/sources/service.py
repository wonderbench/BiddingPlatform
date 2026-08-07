"""源文件上传：两阶段临时区 → 正式目录。"""

import hashlib
import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.repository import ProjectRepository
from app.domains.sources.enums import SourceKind
from app.domains.sources.errors import SourceNotFoundError, SourceUploadError
from app.domains.sources.models import SourceFile
from app.domains.sources.repository import SourceRepository
from app.domains.sources.schemas import SourceFilePublic

MAX_UPLOAD_BYTES = 200 * 1024 * 1024

ALLOWED_ORIGINAL_EXT = {".pdf", ".doc", ".docx"}
ALLOWED_MD_EXT = {".md", ".markdown", ".txt"}
ALLOWED_ATTACH_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".doc"}


class SourceService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._sources = SourceRepository(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def upload(
        self,
        user_id: str,
        project_id: str,
        kind: str,
        filename: str,
        content: bytes,
    ) -> SourceFilePublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        try:
            source_kind = SourceKind(kind)
        except ValueError as exc:
            raise SourceUploadError("kind 须为 original / md / attach") from exc

        if not content:
            raise SourceUploadError("文件内容为空")
        if len(content) > MAX_UPLOAD_BYTES:
            raise SourceUploadError("单文件最大 200MB")

        ext = Path(filename).suffix.lower()
        self._validate_ext(source_kind, ext)

        sha256 = hashlib.sha256(content).hexdigest()
        tmp_dir = self._files_root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        source_id = str(uuid4())
        tmp_path = tmp_dir / f"{source_id}{ext}"
        try:
            tmp_path.write_bytes(content)
            return self._finalize_upload(
                project_id=project_id,
                source_kind=source_kind,
                filename=filename,
                tmp_path=tmp_path,
                size=len(content),
                sha256=sha256,
                source_id=source_id,
                ext=ext,
            )
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise SourceUploadError(f"文件写入失败: {exc}") from exc

    def upload_from_temp_file(
        self,
        user_id: str,
        project_id: str,
        kind: str,
        filename: str,
        tmp_path: Path,
        size: int,
        sha256: str,
    ) -> SourceFilePublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        try:
            source_kind = SourceKind(kind)
        except ValueError as exc:
            raise SourceUploadError("kind 须为 original / md / attach") from exc

        if size <= 0:
            raise SourceUploadError("文件内容为空")
        if size > MAX_UPLOAD_BYTES:
            raise SourceUploadError("单文件最大 200MB")

        ext = Path(filename).suffix.lower()
        self._validate_ext(source_kind, ext)

        source_id = str(uuid4())
        return self._finalize_upload(
            project_id=project_id,
            source_kind=source_kind,
            filename=filename,
            tmp_path=tmp_path,
            size=size,
            sha256=sha256,
            source_id=source_id,
            ext=ext,
        )

    def _finalize_upload(
        self,
        *,
        project_id: str,
        source_kind: SourceKind,
        filename: str,
        tmp_path: Path,
        size: int,
        sha256: str,
        source_id: str,
        ext: str,
    ) -> SourceFilePublic:
        safe_name = self._safe_filename(filename)
        formal_dir = self._files_root / "projects" / project_id
        formal_dir.mkdir(parents=True, exist_ok=True)
        formal_rel = f"projects/{project_id}/{source_id}_{safe_name}"
        formal_path = self._files_root / formal_rel

        try:
            shutil.move(str(tmp_path), str(formal_path))
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise SourceUploadError(f"文件写入失败: {exc}") from exc

        row = SourceFile(
            id=source_id,
            project_id=project_id,
            kind=source_kind.value,
            path=formal_rel,
            original_name=filename,
            size=size,
            sha256=sha256,
        )
        try:
            self._sources.add(row)
            self._db.commit()
            self._db.refresh(row)
        except Exception:
            if formal_path.exists():
                formal_path.unlink(missing_ok=True)
            raise

        return self._to_public(row)

    def require_owned_source(
        self,
        user_id: str,
        project_id: str,
        source_file_id: str,
    ) -> SourceFile:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        row = self._sources.get_by_id_for_project(source_file_id, project_id)
        if row is None:
            raise SourceNotFoundError()
        return row

    def absolute_path(self, source: SourceFile) -> Path:
        return self._files_root / source.path

    @staticmethod
    def _validate_ext(kind: SourceKind, ext: str) -> None:
        if kind == SourceKind.ORIGINAL and ext not in ALLOWED_ORIGINAL_EXT:
            raise SourceUploadError("原件仅支持 PDF / DOC / DOCX")
        if kind == SourceKind.MD and ext not in ALLOWED_MD_EXT:
            raise SourceUploadError("Markdown 仅支持 .md / .markdown / .txt")
        if kind == SourceKind.ATTACH and ext not in ALLOWED_ATTACH_EXT:
            raise SourceUploadError("附件类型不支持")

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"

    @staticmethod
    def _to_public(row: SourceFile) -> SourceFilePublic:
        return SourceFilePublic(
            id=row.id,
            project_id=row.project_id,
            kind=row.kind,
            original_name=row.original_name,
            size=row.size,
            sha256=row.sha256,
            created_at=row.created_at,
        )
