"""分段质检：按章确定性规则（废标词/事实缺失/空章），fingerprint 去重。"""

from __future__ import annotations

import hashlib
import json
import re

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.errors import ChapterNotFoundError
from app.domains.chapters.repository import ChapterRepository
from app.domains.chapters.schemas import ChapterQcFindingPublic, ChapterQcPublic
from app.domains.parse.models import ParseResult
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import FactStatus
from app.domains.projects.models import ProjectFact
from sqlalchemy import select


def _fingerprint(rule_id: str, chapter_id: str, evidence: str) -> str:
    raw = f"{rule_id}|{chapter_id}|{evidence}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def run_chapter_qc(db: Session, user: User, project_id: str, chapter_id: str) -> ChapterQcPublic:
    assert_project_access(db, user, project_id, write=False)
    chapter = ChapterRepository(db).get_for_project(project_id, chapter_id)
    if chapter is None:
        raise ChapterNotFoundError()
    text = chapter.content_md or ""
    findings: list[ChapterQcFindingPublic] = []
    seen: set[str] = set()

    def add(rule_id: str, severity: str, message: str, evidence: str = "") -> None:
        fp = _fingerprint(rule_id, chapter.id, evidence or message)
        if fp in seen:
            return
        seen.add(fp)
        findings.append(
            ChapterQcFindingPublic(
                rule_id=rule_id,
                severity=severity,
                message=message,
                evidence=evidence or None,
                fingerprint=fp,
            )
        )

    if not text.strip():
        add("empty_content", "error", "章节正文为空")

    facts = list(
        db.scalars(
            select(ProjectFact).where(
                ProjectFact.project_id == project_id,
                ProjectFact.status == FactStatus.CONFIRMED.value,
            )
        )
    )
    for fact in facts:
        val = (fact.fact_value or "").strip()
        if len(val) < 2:
            continue
        if val not in text and fact.fact_key in {"project_name", "project_no", "purchaser"}:
            add(
                "fact_missing",
                "warning",
                f"已确认事实「{fact.fact_key}」未在本章出现",
                val[:80],
            )

    parse = db.get(ParseResult, project_id)
    veto_names: list[str] = []
    if parse is not None and parse.veto_json:
        try:
            raw = json.loads(parse.veto_json)
        except json.JSONDecodeError:
            raw = []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip()
                    if name:
                        veto_names.append(name)
    for name in veto_names[:20]:
        # 废标项名称出现在正文且伴随「承诺不」类否定不足时提示
        if name and name in text and not re.search(r"(不得|禁止|不发生|杜绝)", text):
            add("veto_mention", "warning", f"正文提及废标项「{name}」但未见禁止性表述", name[:80])

    return ChapterQcPublic(
        chapter_id=chapter.id,
        finding_count=len(findings),
        findings=findings,
    )
