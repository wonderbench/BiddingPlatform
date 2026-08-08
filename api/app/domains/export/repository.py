"""导出仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.export.models import Export


class ExportRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, row: Export) -> None:
        self._db.add(row)
        self._db.flush()

    def get_by_id(self, export_id: str) -> Export | None:
        return self._db.get(Export, export_id)

    def get_for_project(self, project_id: str, export_id: str) -> Export | None:
        stmt = select(Export).where(
            Export.id == export_id,
            Export.project_id == project_id,
        )
        return self._db.scalars(stmt).first()

    def list_by_project(self, project_id: str, *, limit: int = 50) -> list[Export]:
        stmt = (
            select(Export)
            .where(Export.project_id == project_id)
            .order_by(Export.created_at.desc())
            .limit(limit)
        )
        return list(self._db.scalars(stmt).all())
