"""图片库 HTTP。"""

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.images.schemas import GalleryCreateRequest, GalleryUpdateRequest
from app.domains.images.service import ImageGalleryService

router = APIRouter(prefix="/images", tags=["images"])


@router.get("/galleries")
def list_galleries(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).list_galleries(user)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.get("/search")
def search_images(
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=24, ge=1, le=48),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).search_images(user, q, limit=limit)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/galleries")
def create_gallery(
    payload: GalleryCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).create_gallery(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/galleries/{gallery_id}")
def update_gallery(
    gallery_id: str,
    payload: GalleryUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).update_gallery(user, gallery_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/galleries/{gallery_id}")
def delete_gallery(
    gallery_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ImageGalleryService(db).delete_gallery(user, gallery_id)
    return success(data=None)


@router.get("/galleries/{gallery_id}/images")
def list_gallery_images(
    gallery_id: str,
    q: str | None = Query(default=None, description="按图片名称子串检索"),
    category: str | None = Query(default=None, description="按分类精确筛选，如 沥青/水泥"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).list_images(user, gallery_id, q=q, category=category)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/galleries/{gallery_id}/images")
async def upload_gallery_image(
    gallery_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read()
    data = ImageGalleryService(db).upload_image(
        user,
        gallery_id,
        filename=file.filename or "image.png",
        content=content,
        content_type=file.content_type,
    )
    return success(data=data.model_dump(mode="json"))


@router.delete("/images/{image_id}")
def delete_gallery_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ImageGalleryService(db).delete_image(user, image_id)
    return success(data=None)


@router.get("/images/{image_id}/references")
def list_gallery_image_references(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).list_image_references(user, image_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/images/{image_id}/file")
def download_gallery_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from fastapi.responses import FileResponse

    path, filename, media_type = ImageGalleryService(db).resolve_image_file(user, image_id)
    return FileResponse(path, media_type=media_type, filename=filename)
