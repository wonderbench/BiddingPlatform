"""图片库用例。"""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.uploads import StagedUpload
from app.domains.admin.logging import record_activity
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.images.access import assert_gallery_access, assert_gallery_image_access
from app.domains.images.diagram_repository import DiagramRepository
from app.domains.images.enums import GalleryImageStatus, GalleryScope, ImageSort
from app.domains.images.errors import (
    GalleryImageNotFoundError,
    GalleryMetaInvalidError,
    GalleryUploadError,
    ImageInUseError,
)
from app.domains.images.models import GalleryImage, ImageGallery
from app.domains.images.metadata import MAX_TAGS_PER_IMAGE, normalize_tags
from app.domains.images.refs import (
    list_references_for_image,
    list_references_for_images,
    list_usage_locations,
    project_visibility_filters,
)
from app.domains.images.repository import ImageGalleryRepository
from app.domains.images.schemas import (
    GalleryCreateRequest,
    GalleryImageBatchTagsRequest,
    GalleryImageListPublic,
    GalleryImagePublic,
    GalleryImageUpdateRequest,
    GalleryPublic,
    GalleryUpdateRequest,
    ImageFacetsPublic,
    ImageReferenceListPublic,
    ImageReferencePublic,
    ImageTagFacet,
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
        return self.images_to_public(user, rows)

    def query_images(
        self,
        user: User,
        *,
        gallery_id: str | None = None,
        q: str | None = None,
        tag: str | None = None,
        category: str | None = None,
        unused_only: bool = False,
        ready_only: bool = False,
        sort: ImageSort = ImageSort.RECENT,
        limit: int = 24,
        offset: int = 0,
    ) -> GalleryImageListPublic:
        """跨可访问图库（或指定图库）检索图片；可见范围与图库读权限一致。"""
        if gallery_id is not None:
            assert_gallery_access(self._db, user, gallery_id, write=False)
            gallery_ids = [gallery_id]
        else:
            gallery_ids = self._accessible_gallery_ids(user)
        tags = normalize_tags([tag]) if tag else []
        rows, total = self._repo.search_images(
            gallery_ids,
            q=q,
            tag=tags[0] if tags else None,
            category=(category or "").strip() or None,
            unused_only=unused_only,
            ready_only=ready_only,
            sort=sort,
            project_filters=project_visibility_filters(user),
            limit=limit,
            offset=offset,
        )
        return GalleryImageListPublic(items=self.images_to_public(user, rows), total=total)

    def list_facets(self, user: User) -> ImageFacetsPublic:
        tags, categories = self._repo.facets(self._accessible_gallery_ids(user))
        return ImageFacetsPublic(
            tags=[ImageTagFacet(tag=tag, count=count) for tag, count in tags],
            categories=categories,
        )

    def update_image(
        self, user: User, image_id: str, payload: GalleryImageUpdateRequest
    ) -> GalleryImagePublic:
        row = assert_gallery_image_access(self._db, user, image_id, write=True)
        fields = payload.model_fields_set
        changed: list[str] = []
        if payload.name is not None and payload.name != row.name:
            row.name = payload.name
            changed.append("name")
        if "description" in fields:
            description = (payload.description or "").strip() or None
            if description != row.description:
                row.description = description
                changed.append("description")
        if "category" in fields:
            category = (payload.category or "").strip() or None
            if category != row.category:
                row.category = category
                changed.append("category")
        if payload.tags is not None:
            current = self._repo.tags_for_images([row.id]).get(row.id, [])
            if set(payload.tags) != set(current):
                self._repo.set_tags(row.id, payload.tags)
                changed.append("tags")
        if changed:
            row.updated_at = func.now()
            self._audit(user, "gallery_image.update", f"更新图片元数据：{row.name}", [row.id], changed)
        self._db.commit()
        self._db.refresh(row)
        return self.images_to_public(user, [row])[0]

    def batch_edit_tags(
        self, user: User, payload: GalleryImageBatchTagsRequest
    ) -> list[GalleryImagePublic]:
        """批量增删标签；任一图片无权限或超出标签上限则整体不生效。"""
        image_ids = list(dict.fromkeys(payload.image_ids))
        rows = [assert_gallery_image_access(self._db, user, i, write=True) for i in image_ids]
        current = self._repo.tags_for_images(image_ids)
        remove = set(payload.remove_tags)
        for row in rows:
            merged = normalize_tags([*current.get(row.id, []), *payload.add_tags])
            merged = [t for t in merged if t not in remove]
            if len(merged) > MAX_TAGS_PER_IMAGE:
                raise GalleryMetaInvalidError(
                    f"「{row.name}」标签将超过 {MAX_TAGS_PER_IMAGE} 个，请先移除部分标签"
                )
            if set(merged) != set(current.get(row.id, [])):
                self._repo.set_tags(row.id, merged)
                row.updated_at = func.now()
        self._audit(
            user,
            "gallery_image.batch_tags",
            f"批量编辑 {len(rows)} 张图片标签",
            image_ids,
            [f"+{t}" for t in payload.add_tags] + [f"-{t}" for t in payload.remove_tags],
        )
        self._db.commit()
        for row in rows:
            self._db.refresh(row)
        return self.images_to_public(user, rows)

    def upload_image(
        self,
        user: User,
        gallery_id: str,
        filename: str,
        staged: StagedUpload,
        content_type: str | None,
    ) -> GalleryImagePublic:
        gallery = assert_gallery_access(self._db, user, gallery_id, write=True)
        if staged.size == 0:
            raise GalleryUploadError("文件内容为空")
        if staged.size > MAX_IMAGE_BYTES:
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

        status = GalleryImageStatus.READY.value
        try:
            staged.promote(self._files_root, rel_path)
        except OSError as exc:
            staged.discard()
            status = GalleryImageStatus.FAILED.value
            raise GalleryUploadError(f"文件写入失败: {exc}") from exc

        row = GalleryImage(
            id=image_id,
            gallery_id=gallery_id,
            user_id=gallery.user_id,
            name=Path(filename).stem[:512] or Path(filename).name[:512],
            path=rel_path,
            size=staged.size,
            status=status,
            category=None,
            content_version=1,
            sha256=staged.sha256,
        )
        try:
            self._repo.add_image(row)
            self._db.commit()
            self._db.refresh(row)
        except Exception:
            self._unlink_image_file(rel_path)
            raise

        return self.images_to_public(user, [row])[0]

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
        locations = list_usage_locations(self._db, user, image_id)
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

    def _accessible_gallery_ids(self, user: User) -> list[str]:
        if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value):
            rows = self._repo.list_all_galleries()
        else:
            rows = self._repo.list_galleries_for_user(user.id)
        return [row.id for row in rows]

    def _audit(
        self, user: User, action: str, summary: str, image_ids: list[str], changes: list[str]
    ) -> None:
        record_activity(
            self._db,
            action=action,
            summary=summary,
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="gallery_image",
            resource_id=image_ids[0] if len(image_ids) == 1 else None,
            detail={"image_ids": image_ids, "changes": changes},
        )

    def images_to_public(self, user: User, rows: list[GalleryImage]) -> list[GalleryImagePublic]:
        ids = [row.id for row in rows]
        tags = self._repo.tags_for_images(ids)
        usage = self._repo.usage_counts(ids, project_visibility_filters(user))
        # 鉴权下载入口，禁止再暴露公开 /files/galleries 路径
        return [
            GalleryImagePublic(
                id=row.id,
                gallery_id=row.gallery_id,
                name=row.name,
                url=f"/api/v1/images/images/{row.id}/file?v={row.content_version}",
                size=row.size,
                status=row.status,
                category=row.category,
                description=row.description,
                tags=tags.get(row.id, []),
                usage_count=usage.get(row.id, 0),
                content_version=row.content_version,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]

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
