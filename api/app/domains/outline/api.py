"""方案目录 HTTP。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.outline.schemas import (
    OutlineGenerateRequest,
    OutlineDirectionUpdateRequest,
    OutlineReplaceRequest,
)
from app.domains.outline.service import OutlineService

router = APIRouter(prefix="/projects", tags=["outline"])


@router.post("/{project_id}/outline/generate")
def generate_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline")
def get_outline(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).get_outline(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline")
def put_outline(
    project_id: str,
    payload: OutlineReplaceRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).replace_outline(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/confirm")
def confirm_outline(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).confirm_outline(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline/directions")
def list_outline_directions(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).list_directions(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline/directions/{direction_id}")
def update_outline_direction(
    project_id: str,
    direction_id: str,
    payload: OutlineDirectionUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).update_direction(user, project_id, direction_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/directions/generate")
def generate_outline_directions(
    project_id: str,
    payload: OutlineGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate_directions(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))
