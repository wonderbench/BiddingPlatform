"""知识库章节匹配摘录单测（无 LLM / 无外网）。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.knowledge.matching import match_knowledge_excerpts, _score_title
from app.domains.knowledge.models import KnowledgeItem
from app.models import Base
import app.domains.knowledge.models  # noqa: F401
import app.domains.auth.models  # noqa: F401


def test_score_title_overlap() -> None:
    assert _score_title("施工组织设计", "市政工程施工组织设计模板") >= 1
    assert _score_title("完全无关章节", "财务审计报告") == 0


def test_match_knowledge_excerpts_injects_body(tmp_path: Path, monkeypatch) -> None:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db: Session = SessionLocal()

    user_id = "u-kb-1"
    rel = f"knowledge/{user_id}/item1_施工组织.md"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True)
    abs_path.write_text("# 施工组织\n\n本方案采用流水施工。", encoding="utf-8")

    db.add(
        KnowledgeItem(
            id="item1",
            user_id=user_id,
            title="市政工程施工组织设计模板",
            path=rel,
            status="ready",
            size=abs_path.stat().st_size,
        )
    )
    db.add(
        KnowledgeItem(
            id="item2",
            user_id=user_id,
            title="财务审计报告",
            path=f"knowledge/{user_id}/other.md",
            status="ready",
            size=10,
        )
    )
    db.commit()

    text = match_knowledge_excerpts(db, user_id, "施工组织设计专篇")
    assert "流水施工" in text
    assert "市政工程施工组织设计模板" in text
    assert "财务审计报告" not in text

    db.close()
    get_settings.cache_clear()
