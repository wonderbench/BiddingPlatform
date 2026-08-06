"""知识库用例。"""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge.enums import KnowledgeStatus
from app.domains.knowledge.errors import KnowledgeNotFoundError, KnowledgeUploadError
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository
from app.domains.knowledge.schemas import KnowledgeItemPublic

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
ALLOWED_EXT = {".md", ".markdown", ".txt", ".pdf"}


class KnowledgeService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = KnowledgeRepository(db)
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
            raise KnowledgeUploadError("仅支持 .md / .txt / .pdf")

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

        # MVP：文本类直接就绪；PDF 仅落盘标记就绪（不做解析）
        status = KnowledgeStatus.READY.value
        row = KnowledgeItem(
            id=item_id,
            user_id=user_id,
            title=title[:255],
            path=formal_rel,
            status=status,
            size=len(content),
        )
        try:
            self._repo.add(row)
            self._db.commit()
            self._db.refresh(row)
        except Exception:
            if formal_path.exists():
                formal_path.unlink(missing_ok=True)
            raise

        return self._to_public(row)

    def delete(self, user_id: str, item_id: str) -> None:
        row = self._repo.get_by_id_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()

        abs_path = self._files_root / row.path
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
            size=row.size,
            created_at=row.created_at,
            file_ext=ext,
        )
