"""项目步骤事件（追加写）。"""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.projects.models import ProjectStepEvent


def append_step_event(
    db: Session,
    *,
    project_id: str,
    from_step: str,
    to_step: str,
    reason: str,
    actor_user_id: str | None,
    summary: dict | None = None,
) -> ProjectStepEvent:
    row = ProjectStepEvent(
        id=str(uuid4()),
        project_id=project_id,
        from_step=from_step,
        to_step=to_step,
        reason=reason,
        actor_user_id=actor_user_id,
        summary_json=json.dumps(summary, ensure_ascii=False) if summary else None,
    )
    db.add(row)
    db.flush()
    return row
