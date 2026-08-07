"""标书审核仓储。"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.audit.models import AuditFinding, AuditProject


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_all(self) -> list[AuditProject]:
        stmt = select(AuditProject).order_by(AuditProject.created_at.desc())
        return list(self._db.scalars(stmt).all())

    def list_by_user(self, user_id: str) -> list[AuditProject]:
        stmt = (
            select(AuditProject)
            .where(AuditProject.user_id == user_id)
            .order_by(AuditProject.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())

    def get_by_id(self, project_id: str) -> AuditProject | None:
        return self._db.get(AuditProject, project_id)

    def add_project(self, row: AuditProject) -> AuditProject:
        self._db.add(row)
        self._db.flush()
        return row

    def delete_project(self, row: AuditProject) -> None:
        self._db.delete(row)
        self._db.flush()

    def list_findings(self, project_id: str) -> list[AuditFinding]:
        stmt = (
            select(AuditFinding)
            .where(AuditFinding.project_id == project_id)
            .order_by(AuditFinding.created_at.asc())
        )
        return list(self._db.scalars(stmt).all())

    def replace_findings(self, project_id: str, rows: list[AuditFinding]) -> None:
        self._db.execute(delete(AuditFinding).where(AuditFinding.project_id == project_id))
        for row in rows:
            self._db.add(row)
        self._db.flush()
