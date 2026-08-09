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
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.enums import (
    CATEGORY_DIR_NAMES,
    KnowledgeEnrichStatus,
    KnowledgeScope,
    KnowledgeStatus,
)
from app.domains.knowledge.errors import (
    KnowledgeInUseError,
    KnowledgeNotFoundError,
    KnowledgeReparseError,
    KnowledgeUploadError,
)
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.refs import list_active_knowledge_references
from app.domains.knowledge.repository import KnowledgeRepository
from app.domains.knowledge.schemas import (
    KnowledgeContentPublic,
    KnowledgeFacetCount,
    KnowledgeFacetsPublic,
    KnowledgeItemPublic,
    KnowledgeReferenceListPublic,
    KnowledgeReferencePublic,
)

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
ALLOWED_EXT = {".md", ".markdown", ".txt", ".pdf", ".docx"}
_PARSE_EXT = {".pdf", ".docx"}
_TEXT_EXT = {".md", ".markdown", ".txt"}
_FTS_LIST_LIMIT = 80


class KnowledgeService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = KnowledgeRepository(db)
        self._jobs = JobService(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_items(
        self,
        user_id: str,
        *,
        scope: str | None = None,
        category: str | None = None,
        status: str | None = None,
        q: str | None = None,
    ) -> list[KnowledgeItemPublic]:
        ids: list[str] | None = None
        keyword = (q or "").strip()
        if keyword:
            fts.ensure_schema(self._db)
            hits = fts.search(self._db, keyword, limit=_FTS_LIST_LIMIT)
            ids = [item_id for item_id, _rank in hits]
            if not ids:
                return []
        rows = self._repo.list_for_user(
            user_id,
            scope=scope,
            category=category,
            status=status,
            ids=ids,
        )
        return [self._to_public(row) for row in rows]

    def facets(self, user_id: str) -> KnowledgeFacetsPublic:
        scopes, categories = self._repo.facet_counts(user_id)
        return KnowledgeFacetsPublic(
            scopes=[KnowledgeFacetCount(key=k, count=v) for k, v in sorted(scopes.items())],
            categories=[
                KnowledgeFacetCount(key=k, count=v) for k, v in sorted(categories.items())
            ],
        )

    def get_content(self, user_id: str, item_id: str) -> KnowledgeContentPublic:
        row = self._repo.get_visible_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()
        body = resolve_item_body(self._files_root, row)
        if not body.strip():
            raise KnowledgeReparseError("暂无可预览正文（解析未完成或源文件不可读）")
        ext = Path(row.path).suffix.lower()
        content_type = "markdown" if ext in {".md", ".markdown"} or row.parsed_md_path else "plain"
        return KnowledgeContentPublic(
            id=row.id,
            title=row.title,
            content=body,
            content_type=content_type,
        )

    def upload(
        self,
        user_id: str,
        filename: str,
        content: bytes,
        *,
        category: str | None = None,
    ) -> KnowledgeItemPublic:
        if not content:
            raise KnowledgeUploadError("文件内容为空")
        if len(content) > MAX_UPLOAD_BYTES:
            raise KnowledgeUploadError("单文件最大 100MB")

        ext = Path(filename).suffix.lower()
        if ext == ".doc":
            raise KnowledgeUploadError("P0 不支持 .doc（OLE 二进制），请另存为 .docx 后上传")
        if ext not in ALLOWED_EXT:
            raise KnowledgeUploadError("仅支持 .md / .txt / .pdf / .docx")

        cat = (category or "").strip() or None
        if cat is not None and cat not in CATEGORY_DIR_NAMES:
            raise KnowledgeUploadError("类目无效")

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
        enrich_status = (
            KnowledgeEnrichStatus.PENDING.value
            if needs_parse
            else KnowledgeEnrichStatus.ENRICHING.value
        )
        row = KnowledgeItem(
            id=item_id,
            user_id=user_id,
            title=title[:255],
            path=formal_rel,
            status=status,
            enrich_status=enrich_status,
            scope=KnowledgeScope.USER.value,
            category=cat,
            size=len(content),
        )
        try:
            self._repo.add(row)
            if not needs_parse:
                body = resolve_item_body(self._files_root, row)
                chunking.index_item_text(self._db, row, body=body)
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

    def reparse(self, user_id: str, item_id: str) -> KnowledgeItemPublic:
        """失败/就绪条目重解析或重索引；系统预置不可重解析。"""
        row = self._repo.get_by_id_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()

        abs_path = self._files_root / row.path
        if not abs_path.is_file():
            row.status = KnowledgeStatus.FAILED.value
            self._db.commit()
            raise KnowledgeReparseError("源文件缺失，无法重试")

        ext = abs_path.suffix.lower()
        if ext in _PARSE_EXT:
            row.status = KnowledgeStatus.PROCESSING.value
            row.enrich_status = KnowledgeEnrichStatus.PENDING.value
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
            return self._to_public(row)

        if ext in _TEXT_EXT:
            row.status = KnowledgeStatus.READY.value
            row.enrich_status = KnowledgeEnrichStatus.ENRICHING.value
            body = resolve_item_body(self._files_root, row)
            chunking.index_item_text(self._db, row, body=body)
            self._jobs.create_job(
                JobCreateInput(
                    type=JobType.ENRICH_KNOWLEDGE.value,
                    project_id=None,
                    user_id=user_id,
                    payload={"knowledge_item_id": item_id},
                ),
                commit=False,
            )
            self._db.commit()
            self._db.refresh(row)
            return self._to_public(row)

        raise KnowledgeReparseError(f"不支持重解析的格式: {ext or '未知'}")

    def delete(self, user_id: str, item_id: str) -> None:
        row = self._repo.get_by_id_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()

        locations = list_active_knowledge_references(self._db, item_id)
        if locations:
            raise KnowledgeInUseError(locations=locations)

        abs_path = self._files_root / row.path
        fts.ensure_schema(self._db)
        fts.delete_item(self._db, row.id)
        chunking.delete_item_chunks(self._db, row.id)
        self._repo.delete(row)
        self._db.commit()
        if abs_path.is_file():
            abs_path.unlink(missing_ok=True)

    def list_references(self, user_id: str, item_id: str) -> KnowledgeReferenceListPublic:
        row = self._repo.get_visible_for_user(item_id, user_id)
        if row is None:
            raise KnowledgeNotFoundError()
        locs = list_active_knowledge_references(self._db, item_id)
        return KnowledgeReferenceListPublic(
            items=[KnowledgeReferencePublic.model_validate(x) for x in locs]
        )

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"

    @staticmethod
    def _to_public(row: KnowledgeItem) -> KnowledgeItemPublic:
        ext = Path(row.path).suffix.lstrip(".").lower() or None
        enrich_raw = getattr(row, "enrich_status", None) or KnowledgeEnrichStatus.PENDING.value
        try:
            enrich_status = KnowledgeEnrichStatus(enrich_raw)
        except ValueError:
            enrich_status = KnowledgeEnrichStatus.PENDING
        return KnowledgeItemPublic(
            id=row.id,
            title=row.title,
            status=KnowledgeStatus(row.status),
            enrich_status=enrich_status,
            scope=KnowledgeScope(row.scope),
            category=row.category,
            keywords=row.keywords,
            summary=row.summary,
            size=row.size,
            created_at=row.created_at,
            file_ext=ext,
        )
