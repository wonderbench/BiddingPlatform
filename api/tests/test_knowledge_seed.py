"""系统知识库 seed：H1 标题与孤儿清理。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.knowledge import fts
from app.domains.knowledge.enums import KnowledgeScope
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.seed import scan_and_register_system_knowledge, title_from_text_file
from app.models import Base
import app.domains.knowledge.models  # noqa: F401
import app.domains.auth.models  # noqa: F401


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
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
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    fts.ensure_schema(db)
    db.commit()
    return db


def test_title_from_text_file_prefers_h1(tmp_path: Path) -> None:
    path = tmp_path / "JTG_T_F30-2014_RAG_CLEAN.md"
    path.write_text(
        "# 公路水泥混凝土路面施工技术细则（JTG/T F30-2014）\n\n## 总则\n正文\n",
        encoding="utf-8",
    )
    assert "公路水泥混凝土路面施工技术细则" in title_from_text_file(path)


def test_seed_h1_title_and_orphan_prune(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _session(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    system_dir = files_root / "knowledge" / "_system"
    system_dir.mkdir(parents=True)

    keep = system_dir / "keep.md"
    keep.write_text("# 保留规范名称\n\n正文 A", encoding="utf-8")
    gone = system_dir / "gone.md"
    gone.write_text("# 将删除规范\n\n正文 B", encoding="utf-8")

    stats1 = scan_and_register_system_knowledge(db)
    db.commit()
    assert stats1["created"] == 2

    rows = list(db.scalars(select(KnowledgeItem)).all())
    assert len(rows) == 2
    titles = {r.title for r in rows}
    assert "保留规范名称" in titles
    assert "将删除规范" in titles

    gone.unlink()
    stats2 = scan_and_register_system_knowledge(db)
    db.commit()
    assert stats2["pruned"] == 1

    remaining = list(db.scalars(select(KnowledgeItem)).all())
    assert len(remaining) == 1
    assert remaining[0].title == "保留规范名称"
    assert remaining[0].scope == KnowledgeScope.SYSTEM.value

    db.close()
    get_settings.cache_clear()
