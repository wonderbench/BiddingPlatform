"""解析结果仓储。"""

from sqlalchemy.orm import Session

from app.domains.parse.models import ParseResult


class ParseRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get(self, project_id: str) -> ParseResult | None:
        return self._db.get(ParseResult, project_id)

    def upsert(self, row: ParseResult) -> ParseResult:
        existing = self.get(row.project_id)
        if existing is None:
            self._db.add(row)
            self._db.flush()
            return row
        existing.overview_json = row.overview_json
        existing.scores_json = row.scores_json
        existing.veto_json = row.veto_json
        existing.quality_json = row.quality_json
        existing.boq_text = row.boq_text
        existing.boq_items_json = row.boq_items_json
        existing.markdown_path = row.markdown_path
        existing.revision = int(getattr(existing, "revision", 1) or 1) + 1
        self._db.flush()
        return existing
