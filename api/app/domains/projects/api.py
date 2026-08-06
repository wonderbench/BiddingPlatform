"""项目 HTTP 接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.projects.schemas import ProjectCreateRequest, ProjectUpdateRequest
from app.domains.projects.service import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
def list_projects(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ProjectService(db).list_projects(user.id)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("")
def create_project(
    payload: ProjectCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).create_project(user.id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}")
def get_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).get_project(user.id, project_id)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}")
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).update_project(user.id, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{project_id}")
def delete_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ProjectService(db).delete_project(user.id, project_id)
    return success(data=None)
