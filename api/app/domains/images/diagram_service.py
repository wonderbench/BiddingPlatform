"""流程图编辑、版本保存与发布用例。"""

from __future__ import annotations

import logging
import os
import shutil
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import replace_file
from app.domains.admin.logging import record_activity
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.images.access import assert_diagram_access
from app.domains.images.diagram_repository import DiagramRepository
from app.domains.images.diagram_validation import (
    source_sha256,
    validate_diagram_png,
    validate_diagram_source,
)
from app.domains.images.enums import (
    DiagramIdempotencyStatus,
    DiagramStatus,
    GalleryImageStatus,
    GalleryScope,
)
from app.domains.images.errors import (
    DiagramGalleryLockedError,
    DiagramIdempotencyMismatchError,
    DiagramIdempotencyPendingError,
    DiagramVersionConflictError,
    GalleryNotFoundError,
    GallerySystemReadOnlyError,
)
from app.domains.images.models import DiagramIdempotencyKey, DiagramProject, GalleryImage
from app.domains.images.repository import ImageGalleryRepository
from app.domains.images.schemas import (
    DiagramCreateRequest,
    DiagramProjectDetail,
    DiagramProjectListItem,
    DiagramProjectListPublic,
    DiagramPublishResult,
    DiagramRenameRequest,
    DiagramSourceSaveRequest,
    DiagramSourceSaveResult,
)
from app.domains.images.service import ImageGalleryService

logger = logging.getLogger(__name__)


class DiagramService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = DiagramRepository(db)
        self._galleries = ImageGalleryRepository(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_projects(
        self, user: User, *, limit: int, offset: int
    ) -> DiagramProjectListPublic:
        owner = None if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value) else user.id
        rows, total = self._repo.list_projects(owner, limit=limit, offset=offset)
        return DiagramProjectListPublic(items=[self._list_item(row) for row in rows], total=total)

    def create(self, user: User, payload: DiagramCreateRequest) -> DiagramProjectDetail:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        row = DiagramProject(id=str(uuid4()), user_id=user.id, name=payload.name)
        self._repo.add(row)
        self._audit(user, "diagram.create", row, "创建流程图项目")
        self._db.commit()
        self._db.refresh(row)
        return self._detail(row)

    def detail(self, user: User, project_id: str) -> DiagramProjectDetail:
        return self._detail(assert_diagram_access(self._db, user, project_id, write=False))

    def rename(self, user: User, project_id: str, payload: DiagramRenameRequest) -> DiagramProjectListItem:
        row = assert_diagram_access(self._db, user, project_id, write=True)
        row.name = payload.name
        self._audit(user, "diagram.rename", row, "重命名流程图项目")
        self._db.commit()
        self._db.refresh(row)
        return self._list_item(row)

    def delete(self, user: User, project_id: str) -> None:
        row = assert_diagram_access(self._db, user, project_id, write=True)
        source_dir = self._files_root / "diagrams" / row.user_id / row.id
        self._audit(user, "diagram.delete", row, "删除流程图项目")
        self._db.delete(row)
        self._db.commit()
        self._remove_source_directory(source_dir)

    def save_source(
        self, user: User, project_id: str, payload: DiagramSourceSaveRequest
    ) -> DiagramSourceSaveResult:
        row = assert_diagram_access(self._db, user, project_id, write=True)
        validate_diagram_source(payload.source)
        digest = source_sha256(payload.source)
        next_version = payload.expected_version + 1
        rel_path = f"diagrams/{row.user_id}/{row.id}/{next_version}_{uuid4().hex}.mmd"
        tmp_path, final_path = self._stage_file(
            rel_path, payload.source.encode("utf-8"), temp_subdir="diagram-source"
        )
        old_path = row.source_path
        try:
            replace_file(tmp_path, final_path)
            if not self._repo.cas_source(row.id, payload.expected_version, path=rel_path, digest=digest):
                raise DiagramVersionConflictError()
            self._audit(user, "diagram.save", row, "暂存流程图源码", {"source_version": next_version})
            self._db.commit()
        except Exception:
            self._db.rollback()
            self._discard_path(final_path)
            self._discard_path(tmp_path)
            raise
        if old_path and old_path != rel_path:
            self._unlink(old_path)
        fresh = self._repo.get(row.id)
        assert fresh is not None
        return DiagramSourceSaveResult(
            source_version=fresh.source_version,
            source_sha256=fresh.source_sha256,
            status=self._status(fresh),
            updated_at=fresh.updated_at,
        )

    def publish(
        self,
        user: User,
        project_id: str,
        *,
        gallery_id: str,
        expected_source_version: int,
        expected_publish_version: int,
        expected_content_version: int,
        content: bytes,
        idempotency_key: str | None,
    ) -> DiagramPublishResult:
        row = assert_diagram_access(self._db, user, project_id, write=True)
        source = self._read_source(row.source_path)
        validate_diagram_source(source, publishing=True)
        digest = source_sha256(source)
        assert digest is not None
        if row.source_version != expected_source_version or row.source_sha256 != digest:
            raise DiagramVersionConflictError()
        png_digest, _width, _height = validate_diagram_png(content)
        gallery = self._galleries.get_gallery_by_id(gallery_id)
        if gallery is None:
            raise GalleryNotFoundError()
        if gallery.scope != GalleryScope.USER.value:
            raise GallerySystemReadOnlyError()
        if gallery.user_id != row.user_id:
            raise GalleryNotFoundError()
        if row.published_gallery_id and row.published_gallery_id != gallery_id:
            raise DiagramGalleryLockedError()

        fingerprint = sha256(
            f"{gallery_id}|{expected_source_version}|{digest}|{png_digest}".encode("utf-8")
        ).hexdigest()
        claimed, cached = self._claim_idempotency(user, row, idempotency_key, fingerprint)
        if cached is not None:
            return cached

        if not idempotency_key and row.published_image_id and row.published_source_sha256 == digest:
            current_image = self._galleries.get_image_by_id(row.published_image_id)
            if current_image and current_image.gallery_id == gallery_id and current_image.sha256 == png_digest:
                return DiagramPublishResult(
                    image=ImageGalleryService(self._db).images_to_public(user, [current_image])[0],
                    project=self._list_item(row),
                )

        image_id = row.published_image_id or str(uuid4())
        rel_path = f"galleries/{row.user_id}/{gallery_id}/{image_id}_{uuid4().hex}.png"
        tmp_path, final_path = self._stage_file(
            rel_path, content, temp_subdir="diagram-publish"
        )
        old_path: str | None = None
        try:
            replace_file(tmp_path, final_path)
            if row.publish_version != expected_publish_version:
                raise DiagramVersionConflictError()
            if row.published_image_id:
                old_image = self._galleries.get_image_by_id(row.published_image_id)
                if old_image is None or old_image.gallery_id != gallery_id:
                    raise DiagramVersionConflictError()
                old_path = old_image.path
                if not self._repo.cas_image_content(
                    old_image.id,
                    expected_content_version,
                    path=rel_path,
                    size=len(content),
                    digest=png_digest,
                    name=f"{row.name}.png",
                ):
                    raise DiagramVersionConflictError()
            else:
                if expected_content_version != 0:
                    raise DiagramVersionConflictError()
                self._galleries.add_image(
                    GalleryImage(
                        id=image_id,
                        gallery_id=gallery_id,
                        user_id=row.user_id,
                        name=f"{row.name}.png",
                        path=rel_path,
                        size=len(content),
                        status=GalleryImageStatus.READY.value,
                        content_version=1,
                        sha256=png_digest,
                    )
                )
            if not self._repo.cas_publish_project(
                row.id,
                expected_source=expected_source_version,
                expected_publish=expected_publish_version,
                image_id=image_id,
                gallery_id=gallery_id,
                source_digest=digest,
                current_image_id=row.published_image_id,
            ):
                raise DiagramVersionConflictError()
            self._audit(user, "diagram.publish", row, "发布流程图 PNG", {"gallery_id": gallery_id})
            self._db.flush()
            fresh = self._repo.get(row.id)
            assert fresh is not None
            image = self._galleries.get_image_by_id(image_id)
            assert image is not None
            result = DiagramPublishResult(
                image=ImageGalleryService(self._db).images_to_public(user, [image])[0],
                project=self._list_item(fresh),
            )
            if claimed is not None:
                claimed.status = DiagramIdempotencyStatus.SUCCEEDED.value
                claimed.response_json = result.model_dump_json()
            self._db.commit()
        except Exception:
            self._db.rollback()
            self._discard_path(final_path)
            self._discard_path(tmp_path)
            self._release_idempotency(user.id, row.id, idempotency_key, fingerprint)
            raise
        if old_path and old_path != rel_path:
            self._unlink(old_path)
        return result

    def _claim_idempotency(
        self, user: User, row: DiagramProject, key: str | None, fingerprint: str
    ) -> tuple[DiagramIdempotencyKey | None, DiagramPublishResult | None]:
        if not key:
            return None, None
        existing = self._repo.get_idempotency(user.id, row.id, key)
        if existing:
            if existing.fingerprint != fingerprint:
                raise DiagramIdempotencyMismatchError()
            if existing.status == DiagramIdempotencyStatus.SUCCEEDED.value and existing.response_json:
                return None, DiagramPublishResult.model_validate_json(existing.response_json)
            raise DiagramIdempotencyPendingError()
        claim = DiagramIdempotencyKey(
            id=str(uuid4()),
            user_id=user.id,
            project_id=row.id,
            key=key[:128],
            fingerprint=fingerprint,
            status=DiagramIdempotencyStatus.PENDING.value,
        )
        self._db.add(claim)
        try:
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            existing = self._repo.get_idempotency(user.id, row.id, key)
            if existing and existing.fingerprint != fingerprint:
                raise DiagramIdempotencyMismatchError() from None
            raise DiagramIdempotencyPendingError() from None
        return claim, None

    def _release_idempotency(self, user_id: str, project_id: str, key: str | None, fingerprint: str) -> None:
        if not key:
            return
        claim = self._repo.get_idempotency(user_id, project_id, key)
        if claim and claim.fingerprint == fingerprint and claim.status == DiagramIdempotencyStatus.PENDING.value:
            self._repo.clear_idempotency(claim)
            self._db.commit()

    def _detail(self, row: DiagramProject) -> DiagramProjectDetail:
        item = self._list_item(row)
        return DiagramProjectDetail(**item.model_dump(), source=self._read_source(row.source_path), source_sha256=row.source_sha256, user_id=row.user_id)

    def _list_item(self, row: DiagramProject) -> DiagramProjectListItem:
        thumbnail = None
        if row.published_image_id:
            image = self._galleries.get_image_by_id(row.published_image_id)
            if image:
                thumbnail = f"/api/v1/images/images/{image.id}/file?v={image.content_version}"
        return DiagramProjectListItem(
            id=row.id,
            name=row.name,
            status=self._status(row),
            source_version=row.source_version,
            publish_version=row.publish_version,
            published_source_version=row.published_source_version,
            published_image_id=row.published_image_id,
            published_gallery_id=row.published_gallery_id,
            thumbnail_url=thumbnail,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _status(row: DiagramProject) -> DiagramStatus:
        if not row.published_image_id:
            return DiagramStatus.DRAFT
        if row.source_sha256 == row.published_source_sha256:
            return DiagramStatus.PUBLISHED
        return DiagramStatus.MODIFIED

    def _stage_file(
        self, rel_path: str, content: bytes, *, temp_subdir: str
    ) -> tuple[Path, Path]:
        final_path = self._files_root / rel_path
        final_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = self._files_root / "tmp" / temp_subdir
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{uuid4().hex}.tmp"
        with tmp_path.open("wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        return tmp_path, final_path

    def _read_source(self, rel_path: str | None) -> str:
        if not rel_path:
            return ""
        path = self._files_root / rel_path
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _unlink(self, rel_path: str) -> None:
        self._discard_path(self._files_root / rel_path)

    @staticmethod
    def _discard_path(path: Path) -> None:
        try:
            if path.is_file():
                path.unlink(missing_ok=True)
        except OSError:
            logger.exception("清理流程图文件失败 path=%s", path)

    def _remove_source_directory(self, source_dir: Path) -> None:
        root = (self._files_root / "diagrams").resolve()
        target = source_dir.resolve()
        if target != root and root in target.parents and target.is_dir():
            try:
                shutil.rmtree(target)
            except OSError:
                logger.exception("清理流程图源码目录失败 path=%s", target)

    def _audit(self, user: User, action: str, row: DiagramProject, summary: str, detail: dict | None = None) -> None:
        record_activity(
            self._db,
            action=action,
            summary=summary,
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="diagram_project",
            resource_id=row.id,
            detail=detail,
        )
