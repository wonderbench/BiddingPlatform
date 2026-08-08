"""规划仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.plan.models import WritingPlan


class PlanRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get(self, project_id: str) -> WritingPlan | None:
        return self._db.get(WritingPlan, project_id)

    def upsert(self, row: WritingPlan) -> WritingPlan:
        existing = self.get(row.project_id)
        if existing is None:
            self._db.add(row)
        else:
            existing.content_md = row.content_md
            existing.meta_json = row.meta_json
            existing.model_ref = row.model_ref
            existing.confirmed = row.confirmed
            existing.revision = int(getattr(row, "revision", 1) or 1)
        self._db.flush()
        return existing or row
