"""项目仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.projects.models import Project


class ProjectRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_all(self) -> list[Project]:
        stmt = select(Project).order_by(Project.updated_at.desc())
        return list(self._db.scalars(stmt).all())

    def get_by_id(self, project_id: str) -> Project | None:
        return self._db.get(Project, project_id)

    def list_by_user(self, user_id: str) -> list[Project]:
        stmt = (
            select(Project)
            .where(Project.user_id == user_id)
            .order_by(Project.updated_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def get_by_id_for_user(self, project_id: str, user_id: str) -> Project | None:
        stmt = select(Project).where(
            Project.id == project_id,
            Project.user_id == user_id,
        )
        return self._db.scalars(stmt).first()

    def add(self, project: Project) -> Project:
        self._db.add(project)
        self._db.flush()
        return project

    def delete(self, project: Project) -> None:
        self._db.delete(project)
