"""知识库 HTTP。"""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.core.uploads import stage_upload
from app.domains.auth.deps import get_current_user, require_roles
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.knowledge.errors import KnowledgeUploadError
from app.domains.knowledge.service import MAX_UPLOAD_BYTES, KnowledgeService
from app.domains.knowledge.schemas import KnowledgeContentPublic, KnowledgeFacetsPublic, KnowledgeItemPublic, KnowledgeReferenceListPublic

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

_writer = require_roles(UserRole.ADMIN.value, UserRole.WORKER.value)


@router.get("", response_model=ApiResponse[list[KnowledgeItemPublic]])
def list_knowledge(
    scope: str | None = Query(default=None, description="system|user；空=全部可见"),
    category: str | None = Query(
        default=None,
        description="类目枚举或 uncategorized",
    ),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=128, description="FTS5 检索"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = KnowledgeService(db).list_items(
        user.id,
        scope=scope,
        category=category,
        status=status,
        q=q,
    )
    return success(data=[item.model_dump(mode="json") for item in items])


@router.get("/facets", response_model=ApiResponse[KnowledgeFacetsPublic])
def knowledge_facets(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).facets(user.id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{item_id}/content", response_model=ApiResponse[KnowledgeContentPublic])
def get_knowledge_content(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).get_content(user.id, item_id)
    return success(data=data.model_dump(mode="json"))


@router.post("", response_model=ApiResponse[KnowledgeItemPublic])
async def upload_knowledge(
    file: UploadFile = File(...),
    category: str | None = Form(default=None),
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    filename = file.filename or "upload.bin"
    staged = await stage_upload(
        file,
        Path(get_settings().FILES_ROOT),
        max_bytes=MAX_UPLOAD_BYTES,
        too_large=lambda: KnowledgeUploadError("单文件最大 100MB"),
        suffix=Path(filename).suffix.lower(),
    )
    try:
        data = KnowledgeService(db).upload(
            user.id,
            filename=filename,
            staged=staged,
            category=category,
        )
    finally:
        staged.discard()
    return success(data=data.model_dump(mode="json"))


@router.post("/{item_id}/reparse", response_model=ApiResponse[KnowledgeItemPublic])
def reparse_knowledge(
    item_id: str,
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).reparse(user.id, item_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{item_id}/references", response_model=ApiResponse[KnowledgeReferenceListPublic])
def list_knowledge_references(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).list_references(user.id, item_id)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{item_id}", response_model=ApiResponse[None])
def delete_knowledge(
    item_id: str,
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    KnowledgeService(db).delete(user.id, item_id)
    return success(data=None)
