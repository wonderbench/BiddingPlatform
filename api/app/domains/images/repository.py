"""图片库仓储。"""

from collections.abc import Sequence

from sqlalchemy import ColumnElement, case, delete, exists, func, or_, select
from sqlalchemy.orm import Session

from app.domains.chapters.models import Chapter, ChapterImageRef
from app.domains.images.enums import GalleryImageStatus, GalleryScope, ImageSort
from app.domains.images.models import GalleryImage, GalleryImageTag, ImageGallery
from app.domains.projects.models import Project


class ImageGalleryRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    @staticmethod
    def _scope_order():
        # 系统图库置顶，便于侧栏与插入面板优先展示
        return case((ImageGallery.scope == GalleryScope.SYSTEM.value, 0), else_=1)

    def list_all_galleries(self) -> list[ImageGallery]:
        stmt = select(ImageGallery).order_by(
            self._scope_order(),
            ImageGallery.created_at.desc(),
        )
        return list(self._db.scalars(stmt).all())

    def list_galleries_for_user(self, user_id: str) -> list[ImageGallery]:
        stmt = (
            select(ImageGallery)
            .where(
                or_(
                    ImageGallery.user_id == user_id,
                    ImageGallery.scope == GalleryScope.SYSTEM.value,
                )
            )
            .order_by(self._scope_order(), ImageGallery.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def get_gallery_by_id(self, gallery_id: str) -> ImageGallery | None:
        stmt = select(ImageGallery).where(ImageGallery.id == gallery_id)
        return self._db.scalars(stmt).first()

    def get_system_gallery(self) -> ImageGallery | None:
        stmt = select(ImageGallery).where(ImageGallery.scope == GalleryScope.SYSTEM.value)
        return self._db.scalars(stmt).first()

    def add_gallery(self, row: ImageGallery) -> ImageGallery:
        self._db.add(row)
        self._db.flush()
        return row

    def delete_gallery(self, row: ImageGallery) -> None:
        self._db.delete(row)
        self._db.flush()

    def list_images_for_gallery(
        self,
        gallery_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
    ) -> list[GalleryImage]:
        stmt = select(GalleryImage).where(GalleryImage.gallery_id == gallery_id)
        cat = (category or "").strip()
        if cat:
            stmt = stmt.where(GalleryImage.category == cat)
        keyword = (q or "").strip()
        if keyword:
            # SQLite LIKE 子串匹配即可覆盖设备名检索，不引入 FTS
            stmt = stmt.where(GalleryImage.name.like(f"%{keyword}%"))
        stmt = stmt.order_by(GalleryImage.created_at.desc())
        return list(self._db.scalars(stmt).all())

    def list_system_images(self) -> list[GalleryImage]:
        stmt = (
            select(GalleryImage)
            .join(ImageGallery, ImageGallery.id == GalleryImage.gallery_id)
            .where(ImageGallery.scope == GalleryScope.SYSTEM.value)
        )
        return list(self._db.scalars(stmt).all())

    @staticmethod
    def _scoped_refs(project_filters: Sequence[ColumnElement[bool]]):
        """仅统计调用方可见项目内的图片引用。"""
        return (
            select(ChapterImageRef.image_id)
            .join(Chapter, Chapter.id == ChapterImageRef.chapter_id)
            .join(Project, Project.id == Chapter.project_id)
            .where(*project_filters)
        )

    def search_images(
        self,
        gallery_ids: list[str],
        *,
        q: str | None,
        tag: str | None,
        category: str | None,
        unused_only: bool,
        ready_only: bool,
        sort: ImageSort,
        project_filters: Sequence[ColumnElement[bool]],
        limit: int,
        offset: int,
    ) -> tuple[list[GalleryImage], int]:
        """名称/说明/分类/标签子串检索；数据量为百级，LIKE 已够用，不引入 FTS。"""
        if not gallery_ids:
            return [], 0
        filters: list[ColumnElement[bool]] = [GalleryImage.gallery_id.in_(gallery_ids)]
        if ready_only:
            filters.append(GalleryImage.status == GalleryImageStatus.READY.value)
        keyword = (q or "").strip()
        if keyword:
            tag_hit = exists().where(
                GalleryImageTag.image_id == GalleryImage.id,
                GalleryImageTag.tag.contains(keyword.lower(), autoescape=True),
            )
            filters.append(
                or_(
                    GalleryImage.name.contains(keyword, autoescape=True),
                    GalleryImage.description.contains(keyword, autoescape=True),
                    GalleryImage.category.contains(keyword, autoescape=True),
                    tag_hit,
                )
            )
        if tag:
            filters.append(
                exists().where(
                    GalleryImageTag.image_id == GalleryImage.id,
                    GalleryImageTag.tag == tag,
                )
            )
        if category:
            filters.append(GalleryImage.category == category)
        if unused_only:
            filters.append(GalleryImage.id.not_in(self._scoped_refs(project_filters)))

        total = self._db.scalar(select(func.count()).select_from(GalleryImage).where(*filters)) or 0
        if sort == ImageSort.NAME:
            order = (GalleryImage.name.asc(), GalleryImage.id.asc())
        else:
            order = (GalleryImage.created_at.desc(), GalleryImage.id.desc())
        stmt = select(GalleryImage).where(*filters).order_by(*order).limit(limit).offset(offset)
        return list(self._db.scalars(stmt).all()), total

    def tags_for_images(self, image_ids: list[str]) -> dict[str, list[str]]:
        if not image_ids:
            return {}
        stmt = (
            select(GalleryImageTag.image_id, GalleryImageTag.tag)
            .where(GalleryImageTag.image_id.in_(image_ids))
            .order_by(GalleryImageTag.tag)
        )
        out: dict[str, list[str]] = {}
        for image_id, tag in self._db.execute(stmt).all():
            out.setdefault(image_id, []).append(tag)
        return out

    def usage_counts(
        self, image_ids: list[str], project_filters: Sequence[ColumnElement[bool]]
    ) -> dict[str, int]:
        if not image_ids:
            return {}
        stmt = (
            select(ChapterImageRef.image_id, func.count())
            .join(Chapter, Chapter.id == ChapterImageRef.chapter_id)
            .join(Project, Project.id == Chapter.project_id)
            .where(ChapterImageRef.image_id.in_(image_ids), *project_filters)
            .group_by(ChapterImageRef.image_id)
        )
        return {image_id: count for image_id, count in self._db.execute(stmt).all()}

    def set_tags(self, image_id: str, tags: list[str]) -> None:
        self._db.execute(delete(GalleryImageTag).where(GalleryImageTag.image_id == image_id))
        self._db.add_all(GalleryImageTag(image_id=image_id, tag=tag) for tag in tags)
        self._db.flush()

    def facets(self, gallery_ids: list[str]) -> tuple[list[tuple[str, int]], list[str]]:
        if not gallery_ids:
            return [], []
        tag_stmt = (
            select(GalleryImageTag.tag, func.count())
            .join(GalleryImage, GalleryImage.id == GalleryImageTag.image_id)
            .where(GalleryImage.gallery_id.in_(gallery_ids))
            .group_by(GalleryImageTag.tag)
            .order_by(func.count().desc(), GalleryImageTag.tag)
            .limit(100)
        )
        cat_stmt = (
            select(GalleryImage.category)
            .where(GalleryImage.gallery_id.in_(gallery_ids), GalleryImage.category.is_not(None))
            .distinct()
            .order_by(GalleryImage.category)
        )
        tags = [(tag, count) for tag, count in self._db.execute(tag_stmt).all()]
        return tags, [c for c in self._db.scalars(cat_stmt).all() if c]

    def get_image_by_id(self, image_id: str) -> GalleryImage | None:
        stmt = select(GalleryImage).where(GalleryImage.id == image_id)
        return self._db.scalars(stmt).first()

    def get_system_image_by_path(self, rel_path: str) -> GalleryImage | None:
        stmt = (
            select(GalleryImage)
            .join(ImageGallery, ImageGallery.id == GalleryImage.gallery_id)
            .where(
                ImageGallery.scope == GalleryScope.SYSTEM.value,
                GalleryImage.path == rel_path,
            )
        )
        return self._db.scalars(stmt).first()

    def add_image(self, row: GalleryImage) -> GalleryImage:
        self._db.add(row)
        self._db.flush()
        return row

    def delete_image(self, row: GalleryImage) -> None:
        self._db.delete(row)
        self._db.flush()
