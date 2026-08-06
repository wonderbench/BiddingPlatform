"""源文件仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.sources.models import SourceFile


class SourceRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, row: SourceFile) -> SourceFile:
        self._db.add(row)
        self._db.flush()
        return row

    def get_by_id_for_project(self, source_id: str, project_id: str) -> SourceFile | None:
        stmt = select(SourceFile).where(
            SourceFile.id == source_id,
            SourceFile.project_id == project_id,
        )
        return self._db.scalars(stmt).first()

    def list_by_project(self, project_id: str) -> list[SourceFile]:
        stmt = (
            select(SourceFile)
            .where(SourceFile.project_id == project_id)
            .order_by(SourceFile.created_at.desc())
        )
        return list(self._db.scalars(stmt).all())
