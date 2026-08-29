"""图片库用例。"""

from __future__ import annotations

import logging
import shutil
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.images.access import assert_gallery_access, assert_gallery_image_access
from app.domains.images.diagram_repository import DiagramRepository
from app.domains.images.enums import GalleryImageStatus, GalleryScope
from app.domains.images.errors import (
    GalleryImageNotFoundError,
    GalleryUploadError,
    ImageInUseError,
)
from app.domains.images.models import GalleryImage, ImageGallery
from app.domains.images.refs import list_references_for_image, list_references_for_images
from app.domains.images.repository import ImageGalleryRepository
from app.domains.images.schemas import (
    GalleryCreateRequest,
    GalleryImagePublic,
    GalleryPublic,
    GalleryUpdateRequest,
    ImageReferenceListPublic,
    ImageReferencePublic,
)

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ALLOWED_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
}


class ImageGalleryService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = ImageGalleryRepository(db)
        self._users = UserRepository(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_galleries(self, user: User) -> list[GalleryPublic]:
        if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value):
            rows = self._repo.list_all_galleries()
        else:
            rows = self._repo.list_galleries_for_user(user.id)
        return [self._gallery_to_public(row) for row in rows]

    def create_gallery(self, user: User, payload: GalleryCreateRequest) -> GalleryPublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        name = payload.name.strip()[:255]
        row = ImageGallery(
            id=str(uuid4()),
            user_id=user.id,
            name=name,
            scope=GalleryScope.USER.value,
        )
        self._repo.add_gallery(row)
        self._db.commit()
        self._db.refresh(row)
        return self._gallery_to_public(row)

    def update_gallery(
        self,
        user: User,
        gallery_id: str,
        payload: GalleryUpdateRequest,
    ) -> GalleryPublic:
        row = assert_gallery_access(self._db, user, gallery_id, write=True)
        row.name = payload.name.strip()[:255]
        self._db.commit()
        self._db.refresh(row)
        return self._gallery_to_public(row)

    def delete_gallery(self, user: User, gallery_id: str) -> None:
        row = assert_gallery_access(self._db, user, gallery_id, write=True)
        images = self._repo.list_images_for_gallery(gallery_id)
        image_ids = [image.id for image in images]
        locations = list_references_for_images(self._db, image_ids)
        if locations:
            raise ImageInUseError(locations)
        paths = [image.path for image in images]
        DiagramRepository(self._db).detach_by_gallery(row.id, image_ids)
        self._repo.delete_gallery(row)
        self._db.commit()
        for path in paths:
            self._unlink_image_file(path)

    def list_images(
        self,
        user: User,
        gallery_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
    ) -> list[GalleryImagePublic]:
        assert_gallery_access(self._db, user, gallery_id, write=False)
        rows = self._repo.list_images_for_gallery(gallery_id, q=q, category=category)
        return [self._image_to_public(row) for row in rows]

    def search_images(
        self,
        user: User,
        query: str | None = None,
        *,
        limit: int = 24,
    ) -> list[GalleryImagePublic]:
        """跨可访问图库按名称检索 ready 图片；query 空则返回最近上传。"""
        galleries = self.list_galleries(user)
        gallery_ids = [g.id for g in galleries]
        rows = self._repo.search_ready_images(gallery_ids, query, limit=limit)
        return [self._image_to_public(row) for row in rows]

    def upload_image(
        self,
        user: User,
        gallery_id: str,
        filename: str,
        content: bytes,
        content_type: str | None,
    ) -> GalleryImagePublic:
        gallery = assert_gallery_access(self._db, user, gallery_id, write=True)
        if not content:
            raise GalleryUploadError("文件内容为空")
        if len(content) > MAX_IMAGE_BYTES:
            raise GalleryUploadError("单张图片最大 10MB")

        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise GalleryUploadError("仅支持 PNG / JPEG / WebP / GIF")
        if content_type and content_type not in ALLOWED_MIME:
            raise GalleryUploadError("不支持的图片类型")

        image_id = str(uuid4())
        safe_name = self._safe_filename(filename)
        # 用户图仍按 owner/gallery 分目录；系统图走 seed，不经此路径
        owner_id = gallery.user_id or user.id
        rel_path = f"galleries/{owner_id}/{gallery_id}/{image_id}_{safe_name}"
        abs_path = self._files_root / rel_path

        tmp_dir = self._files_root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{image_id}{ext}"

        status = GalleryImageStatus.READY.value
        try:
            tmp_path.write_bytes(content)
            shutil.move(str(tmp_path), str(abs_path))
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            status = GalleryImageStatus.FAILED.value
            raise GalleryUploadError(f"文件写入失败: {exc}") from exc

        row = GalleryImage(
            id=image_id,
            gallery_id=gallery_id,
            user_id=gallery.user_id,
            name=Path(filename).stem[:512] or Path(filename).name[:512],
            path=rel_path,
            size=len(content),
            status=status,
            category=None,
            content_version=1,
            sha256=sha256(content).hexdigest(),
        )
        try:
            self._repo.add_image(row)
            self._db.commit()
            self._db.refresh(row)
        except Exception:
            self._unlink_image_file(rel_path)
            raise

        return self._image_to_public(row)

    def delete_image(self, user: User, image_id: str) -> None:
        row = assert_gallery_image_access(self._db, user, image_id, write=True)
        locations = list_references_for_image(self._db, image_id)
        if locations:
            raise ImageInUseError(locations)
        path = row.path
        DiagramRepository(self._db).detach_by_image_ids([row.id])
        self._repo.delete_image(row)
        self._db.commit()
        self._unlink_image_file(path)

    def list_image_references(self, user: User, image_id: str) -> ImageReferenceListPublic:
        assert_gallery_image_access(self._db, user, image_id, write=False)
        locations = list_references_for_image(self._db, image_id)
        return ImageReferenceListPublic(
            items=[ImageReferencePublic.model_validate(item) for item in locations]
        )

    def resolve_image_file(self, user: User, image_id: str) -> tuple[Path, str, str]:
        """鉴权后返回图片绝对路径、下载文件名与 media_type。"""
        row = assert_gallery_image_access(self._db, user, image_id, write=False)
        abs_path = self._files_root / row.path
        if not abs_path.is_file():
            raise GalleryImageNotFoundError()
        ext = abs_path.suffix.lower()
        media = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(ext, "application/octet-stream")
        # 下载文件名带后缀，便于本地保存
        download_name = row.name if Path(row.name).suffix else f"{row.name}{ext}"
        return abs_path, download_name, media

    def _gallery_to_public(self, row: ImageGallery) -> GalleryPublic:
        nickname: str | None = None
        if row.user_id:
            owner = self._users.get_by_id(row.user_id)
            nickname = owner.nickname if owner else None
        elif row.scope == GalleryScope.SYSTEM.value:
            nickname = "系统"
        return GalleryPublic(
            id=row.id,
            user_id=row.user_id,
            name=row.name,
            scope=row.scope,
            owner_nickname=nickname,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _image_to_public(self, row: GalleryImage) -> GalleryImagePublic:
        # 鉴权下载入口，禁止再暴露公开 /files/galleries 路径
        url = f"/api/v1/images/images/{row.id}/file?v={row.content_version}"
        return GalleryImagePublic(
            id=row.id,
            gallery_id=row.gallery_id,
            name=row.name,
            url=url,
            size=row.size,
            status=row.status,
            category=row.category,
            content_version=row.content_version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def image_to_public(self, row: GalleryImage) -> GalleryImagePublic:
        return self._image_to_public(row)

    def _unlink_image_file(self, rel_path: str) -> None:
        abs_path = self._files_root / rel_path
        try:
            if abs_path.is_file():
                abs_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("清理图库文件失败 path=%s", abs_path)

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "image"
