"""知识库用例。"""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.knowledge import fts
from app.domains.knowledge.enums import KnowledgeScope, KnowledgeStatus
from app.domains.knowledge.errors import KnowledgeNotFoundError, KnowledgeUploadError
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository
from app.domains.knowledge.schemas import KnowledgeItemPublic

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
ALLOWED_EXT = {".md", ".markdown", ".txt", ".pdf", ".docx"}
_PARSE_EXT = {".pdf", ".docx"}


class KnowledgeService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = KnowledgeRepository(db)
        self._jobs = JobService(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_items(self, user_id: str) -> list[KnowledgeItemPublic]:
        return [self._to_public(row) for row in self._repo.list_for_user(user_id)]

    def upload(self, user_id: str, filename: str, content: bytes) -> KnowledgeItemPublic:
        if not content:
            raise KnowledgeUploadError("文件内容为空")
        if len(content) > MAX_UPLOAD_BYTES:
            raise KnowledgeUploadError("单文件最大 100MB")

        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise KnowledgeUploadError("仅支持 .md / .txt / .pdf / .docx")

        item_id = str(uuid4())
        safe_name = self._safe_filename(filename)
        title = Path(filename).stem or safe_name
        formal_rel = f"knowledge/{user_id}/{item_id}_{safe_name}"
        formal_path = self._files_root / formal_rel

        tmp_dir = self._files_root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        formal_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{item_id}{ext}"

        try:
            tmp_path.write_bytes(content)
            shutil.move(str(tmp_path), str(formal_path))
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise KnowledgeUploadError(f"文件写入失败: {exc}") from exc

        needs_parse = ext in _PARSE_EXT
        status = (
            KnowledgeStatus.PROCESSING.value if needs_parse else KnowledgeStatus.READY.value
        )
        row = KnowledgeItem(
            id=item_id,
            user_id=user_id,
            title=title[:255],
            path=formal_rel,
            status=status,
            scope=KnowledgeScope.USER.value,
            size=len(content),
        )
        try:
            self._repo.add(row)
            if not needs_parse:
                # 文本类直接就绪并入 FTS，再排队关键词摘要
                fts.ensure_schema(self._db)
                body = resolve_item_body(self._files_root, row)
                fts.upsert_item(self._db, row.id, row.title, row.keywords, body)
                self._jobs.create_job(
                    JobCreateInput(
                        type=JobType.ENRICH_KNOWLEDGE.value,
                        project_id=None,
                        user_id=user_id,
                        payload={"knowledge_item_id": item_id},
                    ),
                    commit=False,
                )
            else:
                # PDF/DOCX：先 processing，解析成功后再 FTS + enrich
                self._jobs.create_job(
                    JobCreateInput(
                        type=JobType.PARSE_KNOWLEDGE.value,
                        project_id=None,
                        user_id=user_id,
                        payload={"knowledge_item_id": item_id},
                    ),
                    commit=False,
                )
            self._db.commit()
            self._db.refresh(row)
        except Exception:
            self._db.rollback()
            if formal_path.exists():
                formal_path.unlink(missing_ok=True)
            raise

        return self._to_public(row)

    def delete(self, user_id: str, item_id: str) -> None:
        row = self._repo.get_by_id_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()

        abs_path = self._files_root / row.path
        fts.ensure_schema(self._db)
        fts.delete_item(self._db, row.id)
        self._repo.delete(row)
        self._db.commit()
        if abs_path.is_file():
            abs_path.unlink(missing_ok=True)

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"

    @staticmethod
    def _to_public(row: KnowledgeItem) -> KnowledgeItemPublic:
        ext = Path(row.path).suffix.lstrip(".").lower() or None
        return KnowledgeItemPublic(
            id=row.id,
            title=row.title,
            status=row.status,
            scope=row.scope,
            keywords=row.keywords,
            summary=row.summary,
            size=row.size,
            created_at=row.created_at,
            file_ext=ext,
        )
