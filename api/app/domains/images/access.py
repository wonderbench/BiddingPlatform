"""图库可见性与写权限断言。"""

from sqlalchemy.orm import Session

from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.images.enums import GalleryScope
from app.domains.images.errors import (
    DiagramNotFoundError,
    GalleryImageNotFoundError,
    GalleryNotFoundError,
    GallerySystemReadOnlyError,
)
from app.domains.images.models import DiagramProject, GalleryImage, ImageGallery
from app.domains.images.diagram_repository import DiagramRepository
from app.domains.images.repository import ImageGalleryRepository


def assert_gallery_access(
    db: Session,
    user: User,
    gallery_id: str,
    *,
    write: bool,
) -> ImageGallery:
    repo = ImageGalleryRepository(db)
    gallery = repo.get_gallery_by_id(gallery_id)
    if gallery is None:
        raise GalleryNotFoundError()

    is_system = gallery.scope == GalleryScope.SYSTEM.value
    if is_system:
        # 系统图库对已登录用户可读；任何角色均不可经 API 写入
        if write:
            raise GallerySystemReadOnlyError()
        return gallery

    role = user.role

    if role == UserRole.VIEWER.value:
        if write:
            raise ViewerWriteForbiddenError()
        return gallery

    if role == UserRole.ADMIN.value:
        return gallery

    if gallery.user_id != user.id:
        raise GalleryNotFoundError()
    return gallery


def assert_gallery_image_access(
    db: Session,
    user: User,
    image_id: str,
    *,
    write: bool,
) -> GalleryImage:
    repo = ImageGalleryRepository(db)
    image = repo.get_image_by_id(image_id)
    if image is None:
        raise GalleryImageNotFoundError()

    assert_gallery_access(db, user, image.gallery_id, write=write)
    return image


def assert_diagram_access(
    db: Session, user: User, project_id: str, *, write: bool
) -> DiagramProject:
    row = DiagramRepository(db).get(project_id)
    if row is None:
        raise DiagramNotFoundError()
    if user.role == UserRole.VIEWER.value:
        if write:
            raise ViewerWriteForbiddenError()
        return row
    if user.role == UserRole.ADMIN.value:
        return row
    if row.user_id != user.id:
        raise DiagramNotFoundError()
    return row
