"""图片库仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.images.enums import GalleryImageStatus
from app.domains.images.models import GalleryImage, ImageGallery


class ImageGalleryRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_all_galleries(self) -> list[ImageGallery]:
        stmt = select(ImageGallery).order_by(ImageGallery.created_at.desc())
        return list(self._db.scalars(stmt).all())

    def list_galleries_for_user(self, user_id: str) -> list[ImageGallery]:
        stmt = (
            select(ImageGallery)
            .where(ImageGallery.user_id == user_id)
            .order_by(ImageGallery.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def get_gallery_by_id(self, gallery_id: str) -> ImageGallery | None:
        stmt = select(ImageGallery).where(ImageGallery.id == gallery_id)
        return self._db.scalars(stmt).first()

    def add_gallery(self, row: ImageGallery) -> ImageGallery:
        self._db.add(row)
        self._db.flush()
        return row

    def delete_gallery(self, row: ImageGallery) -> None:
        self._db.delete(row)
        self._db.flush()

    def list_images_for_gallery(self, gallery_id: str) -> list[GalleryImage]:
        stmt = (
            select(GalleryImage)
            .where(GalleryImage.gallery_id == gallery_id)
            .order_by(GalleryImage.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def search_ready_images(
        self,
        gallery_ids: list[str],
        query: str | None,
        *,
        limit: int = 24,
    ) -> list[GalleryImage]:
        if not gallery_ids:
            return []
        filters = [
            GalleryImage.gallery_id.in_(gallery_ids),
            GalleryImage.status == GalleryImageStatus.READY.value,
        ]
        q = (query or "").strip()
        if q:
            filters.append(GalleryImage.name.contains(q))
        stmt = (
            select(GalleryImage)
            .where(*filters)
            .order_by(GalleryImage.created_at.desc())
            .limit(limit)
        )
        return list(self._db.scalars(stmt).all())

    def get_image_by_id(self, image_id: str) -> GalleryImage | None:
        stmt = select(GalleryImage).where(GalleryImage.id == image_id)
        return self._db.scalars(stmt).first()

    def add_image(self, row: GalleryImage) -> GalleryImage:
        self._db.add(row)
        self._db.flush()
        return row

    def delete_image(self, row: GalleryImage) -> None:
        self._db.delete(row)
        self._db.flush()
