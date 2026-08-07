"""图库可见性与写权限断言。"""

from sqlalchemy.orm import Session

from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.images.errors import GalleryNotFoundError, GalleryImageNotFoundError
from app.domains.images.models import GalleryImage, ImageGallery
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
