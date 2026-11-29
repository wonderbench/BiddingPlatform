"""图片库 HTTP。"""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.core.uploads import stage_upload
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.images.diagram_service import DiagramService
from app.domains.images.diagram_validation import MAX_PNG_BYTES
from app.domains.images.schemas import (
    DiagramCreateRequest,
    DiagramProjectDetail,
    DiagramProjectListItem,
    DiagramProjectListPublic,
    DiagramPublishResult,
    DiagramRenameRequest,
    DiagramSourceSaveRequest,
    DiagramSourceSaveResult,
    GalleryCreateRequest,
    GalleryImageBatchTagsRequest,
    GalleryImageListPublic,
    GalleryImagePublic,
    GalleryImageUpdateRequest,
    GalleryPublic,
    GalleryUpdateRequest,
    ImageFacetsPublic,
    ImageReferenceListPublic,
)
from app.domains.images.enums import ImageSort
from app.domains.images.errors import GalleryUploadError
from app.domains.images.service import MAX_IMAGE_BYTES, ImageGalleryService

router = APIRouter(prefix="/images", tags=["images"])


@router.get("/diagram-projects", response_model=ApiResponse[DiagramProjectListPublic])
def list_diagrams(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = DiagramService(db).list_projects(user, limit=limit, offset=offset)
    return success(data=data.model_dump(mode="json"))


@router.post("/diagram-projects", response_model=ApiResponse[DiagramProjectDetail])
def create_diagram(payload: DiagramCreateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = DiagramService(db).create(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/diagram-projects/{project_id}", response_model=ApiResponse[DiagramProjectDetail])
def get_diagram(project_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = DiagramService(db).detail(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.patch("/diagram-projects/{project_id}", response_model=ApiResponse[DiagramProjectListItem])
def rename_diagram(project_id: str, payload: DiagramRenameRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = DiagramService(db).rename(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/diagram-projects/{project_id}", response_model=ApiResponse[None])
def delete_diagram(project_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    DiagramService(db).delete(user, project_id)
    return success(data=None)


@router.put("/diagram-projects/{project_id}/source", response_model=ApiResponse[DiagramSourceSaveResult])
def save_diagram_source(project_id: str, payload: DiagramSourceSaveRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = DiagramService(db).save_source(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/diagram-projects/{project_id}/publish", response_model=ApiResponse[DiagramPublishResult])
async def publish_diagram(
    project_id: str,
    gallery_id: str = Form(...),
    expected_source_version: int = Form(..., ge=0),
    expected_publish_version: int = Form(..., ge=0),
    expected_content_version: int = Form(..., ge=0),
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = DiagramService(db).publish(
        user,
        project_id,
        gallery_id=gallery_id,
        expected_source_version=expected_source_version,
        expected_publish_version=expected_publish_version,
        expected_content_version=expected_content_version,
        content=await file.read(MAX_PNG_BYTES + 1),
        idempotency_key=idempotency_key,
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/galleries", response_model=ApiResponse[list[GalleryPublic]])
def list_galleries(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).list_galleries(user)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.get("/search", response_model=ApiResponse[list[GalleryImagePublic]])
def search_images(
    q: str | None = Query(default=None, max_length=64),
    tag: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=24, ge=1, le=48),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """写作插图面板：仅返回 ready 图片，按名称/说明/分类/标签检索。"""
    data = ImageGalleryService(db).query_images(
        user, q=q, tag=tag, ready_only=True, limit=limit
    )
    return success(data=[item.model_dump(mode="json") for item in data.items])


@router.get("/images", response_model=ApiResponse[GalleryImageListPublic])
def list_images(
    gallery_id: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=64),
    tag: str | None = Query(default=None, max_length=32),
    category: str | None = Query(default=None, max_length=64),
    unused_only: bool = Query(default=False),
    sort: ImageSort = Query(default=ImageSort.RECENT),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).query_images(
        user,
        gallery_id=gallery_id,
        q=q,
        tag=tag,
        category=category,
        unused_only=unused_only,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/facets", response_model=ApiResponse[ImageFacetsPublic])
def list_image_facets(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).list_facets(user)
    return success(data=data.model_dump(mode="json"))


@router.post("/images/batch-tags", response_model=ApiResponse[list[GalleryImagePublic]])
def batch_edit_image_tags(
    payload: GalleryImageBatchTagsRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).batch_edit_tags(user, payload)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.patch("/images/{image_id}", response_model=ApiResponse[GalleryImagePublic])
def update_gallery_image(
    image_id: str,
    payload: GalleryImageUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).update_image(user, image_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/galleries", response_model=ApiResponse[GalleryPublic])
def create_gallery(
    payload: GalleryCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).create_gallery(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/galleries/{gallery_id}", response_model=ApiResponse[GalleryPublic])
def update_gallery(
    gallery_id: str,
    payload: GalleryUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).update_gallery(user, gallery_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/galleries/{gallery_id}", response_model=ApiResponse[None])
def delete_gallery(
    gallery_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ImageGalleryService(db).delete_gallery(user, gallery_id)
    return success(data=None)


@router.get("/galleries/{gallery_id}/images", response_model=ApiResponse[list[GalleryImagePublic]])
def list_gallery_images(
    gallery_id: str,
    q: str | None = Query(default=None, description="按图片名称子串检索"),
    category: str | None = Query(default=None, description="按分类精确筛选，如 沥青/水泥"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ImageGalleryService(db).list_images(user, gallery_id, q=q, category=category)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/galleries/{gallery_id}/images", response_model=ApiResponse[GalleryImagePublic])
async def upload_gallery_image(
    gallery_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "image.png"
    staged = await stage_upload(
        file,
        Path(get_settings().FILES_ROOT),
        max_bytes=MAX_IMAGE_BYTES,
        too_large=lambda: GalleryUploadError("单张图片最大 10MB"),
        suffix=Path(filename).suffix.lower(),
    )
    try:
        data = ImageGalleryService(db).upload_image(
            user,
            gallery_id,
            filename=filename,
            staged=staged,
            content_type=file.content_type,
        )
    finally:
        staged.discard()
    return success(data=data.model_dump(mode="json"))


@router.delete("/images/{image_id}", response_model=ApiResponse[None])
def delete_gallery_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ImageGalleryService(db).delete_image(user, image_id)
    return success(data=None)


@router.get("/images/{image_id}/references", response_model=ApiResponse[ImageReferenceListPublic])
def list_gallery_image_references(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ImageGalleryService(db).list_image_references(user, image_id)
    return success(data=data.model_dump(mode="json"))


@router.get(
    "/images/{image_id}/file",
    response_class=Response,
    responses={
        200: {"description": "下载图库图片", "content": {"application/octet-stream": {}}}
    },
)
def download_gallery_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from fastapi.responses import FileResponse

    path, filename, media_type = ImageGalleryService(db).resolve_image_file(user, image_id)
    return FileResponse(path, media_type=media_type, filename=filename)
