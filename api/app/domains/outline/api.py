"""方案目录 HTTP。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.outline.schemas import OutlineGenerateRequest, OutlineReplaceRequest
from app.domains.outline.service import OutlineService

router = APIRouter(prefix="/projects", tags=["outline"])


@router.post("/{project_id}/outline/generate")
def generate_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate(user.id, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline")
def get_outline(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).get_outline(user.id, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline")
def put_outline(
    project_id: str,
    payload: OutlineReplaceRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).replace_outline(user.id, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/confirm")
def confirm_outline(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).confirm_outline(user.id, project_id)
    return success(data=data.model_dump(mode="json"))
