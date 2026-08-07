"""项目用例。"""

import json
import logging
import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.admin.logging import record_activity
from app.domains.projects.access import assert_project_access
from app.domains.projects.errors import ProjectDeleteForbiddenError
from app.domains.projects.models import Project
from app.domains.projects.repository import ProjectRepository
from app.domains.projects.schemas import (
    ProjectCreateRequest,
    ProjectPublic,
    ProjectUpdateRequest,
)

logger = logging.getLogger(__name__)


def _dumps_knowledge_ids(ids: list[str] | None) -> str | None:
    if not ids:
        return None
    cleaned = [str(x).strip() for x in ids if str(x).strip()]
    if not cleaned:
        return None
    return json.dumps(cleaned, ensure_ascii=False)


def _loads_knowledge_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if str(x).strip()]


class ProjectService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)

    def list_projects(self, user: User) -> list[ProjectPublic]:
        if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value):
            rows = self._projects.list_all()
        else:
            rows = self._projects.list_by_user(user.id)
        return [self._to_public(p) for p in rows]

    def create_project(self, user: User, payload: ProjectCreateRequest) -> ProjectPublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        project = Project(
            id=str(uuid4()),
            user_id=user.id,
            title=payload.title.strip(),
            biz_type=payload.biz_type,
            appellation=payload.appellation,
            current_step=payload.current_step.value,
            parse_status=None,
            knowledge_ids_json=_dumps_knowledge_ids(payload.knowledge_ids),
        )
        self._projects.add(project)
        self._db.commit()
        self._db.refresh(project)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.create",
            resource_type="project",
            resource_id=project.id,
            project_id=project.id,
            summary=f"创建项目「{project.title}」",
        )
        self._db.commit()
        return self._to_public(project)

    def get_project(self, user: User, project_id: str) -> ProjectPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        return self._to_public(project)

    def update_project(
        self,
        user: User,
        project_id: str,
        payload: ProjectUpdateRequest,
    ) -> ProjectPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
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
            status = data["parse_status"]
            project.parse_status = status.value if hasattr(status, "value") else status
        if "knowledge_ids" in data:
            project.knowledge_ids_json = _dumps_knowledge_ids(data["knowledge_ids"])
        self._db.commit()
        self._db.refresh(project)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.update",
            resource_type="project",
            resource_id=project.id,
            project_id=project.id,
            summary=f"更新项目「{project.title}」",
        )
        self._db.commit()
        return self._to_public(project)

    def delete_project(self, user: User, project_id: str) -> None:
        if user.role != UserRole.ADMIN.value:
            raise ProjectDeleteForbiddenError()
        project = assert_project_access(self._db, user, project_id, write=False)
        title = project.title
        self._projects.delete(project)
        self._db.commit()
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.delete",
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
            summary=f"删除项目「{title}」",
        )
        self._db.commit()
        self._cleanup_project_files(project_id)

    @staticmethod
    def _cleanup_project_files(project_id: str) -> None:
        """删除 FILES_ROOT/projects/{id}；路径须落在 FILES_ROOT 内。"""
        root = Path(get_settings().FILES_ROOT).resolve()
        target = (root / "projects" / project_id).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            logger.warning("拒绝清理越界路径 project_id=%s", project_id)
            return
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)

    @staticmethod
    def _to_public(project: Project) -> ProjectPublic:
        return ProjectPublic(
            id=project.id,
            title=project.title,
            biz_type=project.biz_type,
            appellation=project.appellation,
            current_step=project.current_step,
            parse_status=project.parse_status,
            knowledge_ids=_loads_knowledge_ids(project.knowledge_ids_json),
            created_at=project.created_at,
            updated_at=project.updated_at,
        )
