"""项目用例。"""

from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.models import Project
from app.domains.projects.repository import ProjectRepository
from app.domains.projects.schemas import (
    ProjectCreateRequest,
    ProjectPublic,
    ProjectUpdateRequest,
)


class ProjectService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)

    def list_projects(self, user_id: str) -> list[ProjectPublic]:
        return [self._to_public(p) for p in self._projects.list_by_user(user_id)]

    def create_project(self, user_id: str, payload: ProjectCreateRequest) -> ProjectPublic:
        project = Project(
            id=str(uuid4()),
            user_id=user_id,
            title=payload.title.strip(),
            biz_type=payload.biz_type,
            appellation=payload.appellation,
            current_step=payload.current_step.value,
            parse_status=None,
        )
        self._projects.add(project)
        self._db.commit()
        self._db.refresh(project)
        return self._to_public(project)

    def get_project(self, user_id: str, project_id: str) -> ProjectPublic:
        project = self._require_owned(user_id, project_id)
        return self._to_public(project)

    def update_project(
        self,
        user_id: str,
        project_id: str,
        payload: ProjectUpdateRequest,
    ) -> ProjectPublic:
        project = self._require_owned(user_id, project_id)
        data = payload.model_dump(exclude_unset=True)
        if "title" in data and data["title"] is not None:
            project.title = data["title"].strip()
        if "biz_type" in data and data["biz_type"] is not None:
            project.biz_type = data["biz_type"]
        if "appellation" in data:
            project.appellation = data["appellation"]
        if "current_step" in data and data["current_step"] is not None:
            step = data["current_step"]
            project.current_step = step.value if hasattr(step, "value") else step
        if "parse_status" in data:
            project.parse_status = data["parse_status"]
        self._db.commit()
        self._db.refresh(project)
        return self._to_public(project)

    def delete_project(self, user_id: str, project_id: str) -> None:
        project = self._require_owned(user_id, project_id)
        self._projects.delete(project)
        self._db.commit()

    def _require_owned(self, user_id: str, project_id: str) -> Project:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        return project

    @staticmethod
    def _to_public(project: Project) -> ProjectPublic:
        return ProjectPublic(
            id=project.id,
            title=project.title,
            biz_type=project.biz_type,
            appellation=project.appellation,
            current_step=project.current_step,
            parse_status=project.parse_status,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )
