"""项目可见性唯一断言入口（跨域须调用此函数）。"""

from sqlalchemy.orm import Session

from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.models import Project
from app.domains.projects.repository import ProjectRepository


def assert_project_access(
    db: Session,
    user: User,
    project_id: str,
    *,
    write: bool,
) -> Project:
    bound_project_id = getattr(user, "_integration_project_id", None)
    if bound_project_id is not None and bound_project_id != project_id:
        raise ProjectNotFoundError()
    repo = ProjectRepository(db)
    project = repo.get_by_id(project_id)
    if project is None:
        raise ProjectNotFoundError()

    role = user.role

    if role == UserRole.VIEWER.value:
        if write:
            raise ViewerWriteForbiddenError()
        return project

    if role == UserRole.ADMIN.value:
        return project

    # worker：非本人项目与不存在统一 404，避免枚举
    if project.user_id != user.id:
        raise ProjectNotFoundError()
    return project
