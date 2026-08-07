"""企业信息仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.enterprise.models import EnterpriseProfile


class EnterpriseRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_user_id(self, user_id: str) -> EnterpriseProfile | None:
        stmt = select(EnterpriseProfile).where(EnterpriseProfile.user_id == user_id)
        return self._db.scalars(stmt).first()

    def save(self, row: EnterpriseProfile) -> EnterpriseProfile:
        existing = self.get_by_user_id(row.user_id)
        if existing is None:
            self._db.add(row)
            self._db.flush()
            return row
        existing.basic_json = row.basic_json
        existing.certificates_json = row.certificates_json
        existing.personnel_json = row.personnel_json
        existing.performance_json = row.performance_json
        existing.finance_json = row.finance_json
        self._db.flush()
        return existing
