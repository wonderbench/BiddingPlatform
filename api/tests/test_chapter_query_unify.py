"""ChapterQuery 自解析与确认 biz 不被标题猜角色覆盖。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.plan.chapter_context import ChapterQuery, assemble_chapter_context
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.models import Base
from tests.auth_helpers import create_user
from app.domains.auth.enums import UserRole


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Session, None, None]:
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
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        get_settings.cache_clear()


def test_confirmed_jianli_not_overridden_by_construction_title(db: Session) -> None:
    user = create_user(db, "cq_worker", UserRole.WORKER.value, password="Passw0rd1")
    project = Project(
        id=str(uuid4()),
        title="某某工程施工组织设计",
        user_id=user.id,
        current_step=ProjectStep.OUTLINE.value,
        biz_type="监理检测",
        biz_subtype="监理",
    )
    db.add(project)
    db.commit()
    pack = assemble_chapter_context(
        db,
        ChapterQuery(
            project_id=project.id,
            title="施工方案",
            project_role="施工",  # 故意传入错误猜测
            biz_type="监理检测",
            biz_subtype="监理",
        ),
    )
    assert pack["project_role"] == "监理"


def test_outline_node_id_resolves_ancestors_and_l1_direction(db: Session) -> None:
    user = create_user(db, "cq_worker2", UserRole.WORKER.value, password="Passw0rd1")
    project_id = str(uuid4())
    project = Project(
        id=project_id,
        title="公路养护工程",
        user_id=user.id,
        current_step=ProjectStep.OUTLINE.value,
        biz_type="道路养护",
    )
    ck = str(uuid4())
    l1_id = str(uuid4())
    l2_id = str(uuid4())
    db.add(project)
    db.add(
        OutlineDirection(
            id=str(uuid4()),
            project_id=project_id,
            sort=0,
            title="一、总体部署",
            content_md="方向正文：按监理旁站闭环写。",
            chapter_key=ck,
        )
    )
    db.add(
        OutlineNode(
            id=l1_id,
            project_id=project_id,
            parent_id=None,
            title="一、总体部署",
            level=1,
            sort=0,
            chapter_key=ck,
            score_refs_json='["s1"]',
        )
    )
    db.add(
        OutlineNode(
            id=l2_id,
            project_id=project_id,
            parent_id=l1_id,
            title="（一）进度保障",
            level=2,
            sort=1,
            score_refs_json=None,
        )
    )
    db.commit()
    pack = assemble_chapter_context(
        db,
        ChapterQuery(project_id=project_id, outline_node_id=l2_id),
    )
    assert pack["chapter_key"] == ck
    assert "方向正文" in (pack.get("l1_direction_md") or "")
    assert pack.get("effective_score_refs") == ["s1"]
    assert pack["project_role"] == "养护"

    from app.domains.plan.chapter_context import format_chapter_context_compact

    compact = format_chapter_context_compact(pack)
    assert "编写方向" in compact
    assert "方向正文" in compact
