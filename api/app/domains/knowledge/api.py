"""知识库 HTTP。"""

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user, require_roles
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.knowledge.service import KnowledgeService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

_writer = require_roles(UserRole.ADMIN.value, UserRole.WORKER.value)


@router.get("")
def list_knowledge(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = KnowledgeService(db).list_items(user.id)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.get("/{item_id}/content")
def get_knowledge_content(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).get_content(user.id, item_id)
    return success(data=data.model_dump(mode="json"))


@router.post("")
async def upload_knowledge(
    file: UploadFile = File(...),
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read()
    data = KnowledgeService(db).upload(
        user.id,
        filename=file.filename or "upload.bin",
        content=content,
    )
    return success(data=data.model_dump(mode="json"))


@router.post("/{item_id}/reparse")
def reparse_knowledge(
    item_id: str,
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgeService(db).reparse(user.id, item_id)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{item_id}")
def delete_knowledge(
    item_id: str,
    user: User = Depends(_writer),
    db: Session = Depends(get_db),
) -> dict:
    KnowledgeService(db).delete(user.id, item_id)
    return success(data=None)
