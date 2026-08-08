"""P0-03：目录 upsert 不因改标题级联删正文。"""

from __future__ import annotations

from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.outline.errors import OutlineNodeDeleteBlockedError
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.models import Project
from app.models import Base


def _seed_project(db: Session) -> tuple[str, str]:
    uid = str(uuid4())
    pid = str(uuid4())
    db.add(
        User(
            id=uid,
            username=f"u_{uid[:8]}",
            password_hash="x",
            role="worker",
            nickname="t",
        )
    )
    db.flush()
    db.add(
        Project(
            id=pid,
            user_id=uid,
            title="t",
            biz_type="道路工程",
            current_step="write",
        )
    )
    db.flush()
    return pid, uid


@pytest.fixture()
def db() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # SQLite 外键
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_rename_keeps_chapter_content(db: Session) -> None:
    pid, _uid = _seed_project(db)
    nid = str(uuid4())
    db.add(
        OutlineNode(
            id=nid,
            project_id=pid,
            parent_id=None,
            title="原标题",
            level=1,
            target_words=1200,
            sort=0,
        )
    )
    db.flush()
    cid = str(uuid4())
    db.add(
        Chapter(
            id=cid,
            project_id=pid,
            outline_node_id=nid,
            content_md="正式正文不应丢失",
            status=ChapterStatus.DRAFT.value,
            version=2,
        )
    )
    db.commit()

    repo = OutlineRepository(db)
    repo.upsert_tree(
        pid,
        [
            OutlineNode(
                id=nid,
                project_id=pid,
                parent_id=None,
                title="新标题",
                level=1,
                target_words=1200,
                sort=0,
            )
        ],
    )
    db.commit()

    chapter = db.get(Chapter, cid)
    assert chapter is not None
    assert chapter.content_md == "正式正文不应丢失"
    node = db.get(OutlineNode, nid)
    assert node is not None
    assert node.title == "新标题"


def test_delete_node_with_content_blocked(db: Session) -> None:
    pid, _uid = _seed_project(db)
    n1, n2 = str(uuid4()), str(uuid4())
    db.add_all(
        [
            OutlineNode(
                id=n1, project_id=pid, parent_id=None, title="a", level=1, target_words=0, sort=0
            ),
            OutlineNode(
                id=n2, project_id=pid, parent_id=None, title="b", level=1, target_words=0, sort=1
            ),
        ]
    )
    db.flush()
    db.add(
        Chapter(
            id=str(uuid4()),
            project_id=pid,
            outline_node_id=n1,
            content_md="有正文",
            status=ChapterStatus.DRAFT.value,
        )
    )
    db.commit()

    repo = OutlineRepository(db)
    with pytest.raises(OutlineNodeDeleteBlockedError):
        repo.upsert_tree(
            pid,
            [
                OutlineNode(
                    id=n2, project_id=pid, parent_id=None, title="b", level=1, target_words=0, sort=0
                )
            ],
        )
