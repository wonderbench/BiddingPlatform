"""源文件上传：两阶段临时区 → 正式目录。"""

import logging
import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.models import User
from app.domains.projects.access import assert_project_access
from app.domains.sources.enums import SourceKind
from app.domains.sources.errors import SourceUploadError
from app.domains.sources.models import SourceFile
from app.domains.sources.repository import SourceRepository
from app.domains.sources.schemas import SourceFilePublic

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES =200 * 1024 * 1024

ALLOWED_ORIGINAL_EXT = {".pdf", ".doc", ".docx"}
ALLOWED_MD_EXT = {".md", ".markdown", ".txt"}
ALLOWED_ATTACH_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".doc"}


class SourceService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._sources = SourceRepository(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_sources(self, user: User, project_id: str) -> list[SourceFilePublic]:
        assert_project_access(self._db, user, project_id, write=False)
        return [self._to_public(row) for row in self._sources.list_by_project(project_id)]

    def upload_from_temp_file(
        self,
        user: User,
        project_id: str,
        kind: str,
        filename: str,
        tmp_path: Path,
        size: int,
        sha256: str,
    ) -> SourceFilePublic:
        project = assert_project_access(self._db, user, project_id, write=True)

        try:
            source_kind = SourceKind(kind)
        except ValueError as exc:
            raise SourceUploadError("kind 须为 original / md / attach / addendum") from exc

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

        if source_kind == SourceKind.ADDENDUM:
            self._ingest_addendum_facts(row, formal_path)
        return self._to_public(row)

    def _ingest_addendum_facts(self, row: SourceFile, path: Path) -> None:
        """补遗为 md/txt/docx 时规则抽取事实并走候选逻辑；PDF/DOC 需 MinerU 解析，暂不接入。失败不影响上传。"""
        ext = path.suffix.lower()
        if ext not in ALLOWED_MD_EXT and ext != ".docx":
            return
        try:
            from app.domains.audit.text_extract import _docx_plain
            from app.domains.projects.facts_service import ingest_addendum_facts

            text = _docx_plain(path) if ext == ".docx" else path.read_text(encoding="utf-8", errors="replace")
            ingest_addendum_facts(self._db, row.project_id, row, text)
            self._db.commit()
        except Exception:  # noqa: BLE001
            self._db.rollback()
            logger.exception("补遗事实抽取失败 source=%s", row.id)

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
        if kind == SourceKind.ADDENDUM and ext not in (ALLOWED_ORIGINAL_EXT | ALLOWED_MD_EXT):
            raise SourceUploadError("补遗仅支持 PDF / DOC / DOCX / Markdown")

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
