"""质检项目可见性与写权限断言。"""

from sqlalchemy.orm import Session

from app.domains.audit.errors import AuditProjectNotFoundError
from app.domains.audit.models import AuditProject
from app.domains.audit.repository import AuditRepository
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User


def assert_audit_project_access(
    db: Session,
    user: User,
    project_id: str,
    *,
    write: bool,
) -> AuditProject:
    repo = AuditRepository(db)
    project = repo.get_by_id(project_id)
    if project is None:
        raise AuditProjectNotFoundError()

    role = user.role

    if role == UserRole.VIEWER.value:
        if write:
            raise ViewerWriteForbiddenError()
        return project

    if role == UserRole.ADMIN.value:
        return project

    if project.user_id != user.id:
        raise AuditProjectNotFoundError()
    return project
