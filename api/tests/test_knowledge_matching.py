"""知识库章节匹配摘录单测（FTS5 + 分块，无 LLM / 无外网）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.matching import match_knowledge_excerpts, _score_title
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.models import Base
import app.domains.knowledge.models  # noqa: F401
import app.domains.auth.models  # noqa: F401


def test_score_title_overlap() -> None:
    assert _score_title("施工组织设计", "市政工程施工组织设计模板") >= 1
    assert _score_title("完全无关章节", "财务审计报告") == 0


def _make_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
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
    fts.ensure_chunk_schema(db)
    db.commit()
    return db


def _upsert_item(db: Session, item: KnowledgeItem, files_root: Path) -> None:
    db.add(item)
    db.flush()
    body = resolve_item_body(files_root, item)
    chunking.index_item_text(db, item, body=body)
    db.commit()


def test_match_knowledge_excerpts_injects_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-kb-1"
    rel = f"knowledge/{user_id}/item1_施工组织.md"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True)
    abs_path.write_text("# 施工组织\n\n本方案采用流水施工。", encoding="utf-8")

    _upsert_item(
        db,
        KnowledgeItem(
            id="item1",
            user_id=user_id,
            title="市政工程施工组织设计模板",
            path=rel,
            status="ready",
            scope="user",
            size=abs_path.stat().st_size,
        ),
        files_root,
    )
    _upsert_item(
        db,
        KnowledgeItem(
            id="item2",
            user_id=user_id,
            title="财务审计报告",
            path=f"knowledge/{user_id}/other.md",
            status="ready",
            scope="user",
            size=10,
        ),
        files_root,
    )

    text = match_knowledge_excerpts(db, user_id, "施工组织设计专篇").text
    assert "流水施工" in text
    assert "市政工程施工组织设计模板" in text
    assert "财务审计报告" not in text

    db.close()
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("chapter_title", "score_query_text", "must_contain", "must_not_contain"),
    [
        (
            "质量保证措施",
            "工程验收合格标准与抽检要求",
            "验收抽检应按批次执行",
            "前言占位请勿命中",
        ),
    ],
)
def test_match_prefers_heading_chunk_not_file_head(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chapter_title: str,
    score_query_text: str,
    must_contain: str,
    must_not_contain: str,
) -> None:
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-kb-2"
    rel = f"knowledge/{user_id}/养护验收规范.md"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True)
    abs_path.write_text(
        "\n".join(
            [
                "# 公路养护工程规范",
                "",
                "## 总则",
                "前言占位请勿命中。本节仅说明编制目的与适用范围。",
                "",
                "## 验收标准与质量保证",
                "验收抽检应按批次执行，质量保证措施须覆盖材料进场与工序交接。",
                "",
                "## 附录",
                "术语表与引用标准列表。",
            ]
        ),
        encoding="utf-8",
    )
    _upsert_item(
        db,
        KnowledgeItem(
            id="spec1",
            user_id=user_id,
            title="公路养护工程验收规范",
            path=rel,
            status="ready",
            scope="user",
            size=abs_path.stat().st_size,
        ),
        files_root,
    )

    text = match_knowledge_excerpts(
        db,
        user_id,
        chapter_title,
        score_query_text=score_query_text,
    ).text
    assert must_contain in text
    assert must_not_contain not in text
    assert "验收标准与质量保证" in text

    db.close()
    get_settings.cache_clear()


def test_explicit_ids_prefer_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """selected 严格白名单：只注入指定条目，不 FTS 补召回。"""
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-kb-explicit"
    for item_id, title, body in [
        ("exp1", "无关标题甲", "# 施工组织\n\n显式优先段落：专项安全管控细则。"),
        ("fts1", "施工组织设计模板", "流水施工组织设计正文。"),
    ]:
        rel = f"knowledge/{user_id}/{item_id}.md"
        abs_path = files_root / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(body, encoding="utf-8")
        _upsert_item(
            db,
            KnowledgeItem(
                id=item_id,
                user_id=user_id,
                title=title,
                path=rel,
                status="ready",
                scope="user",
                size=len(body),
            ),
            files_root,
        )

    result = match_knowledge_excerpts(
        db,
        user_id,
        "施工组织设计",
        explicit_ids=["exp1"],
    )
    text = result.text
    assert "专项安全管控细则" in text
    assert "无关标题甲" in text
    assert "流水施工组织设计正文" not in text
    assert any(h.id == "exp1" for h in result.hits)
    assert all(h.id == "exp1" for h in result.hits)

    db.close()
    get_settings.cache_clear()


def test_zero_score_chunks_do_not_include_file_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """弱相关分块不得回退注入文首散文。"""
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-kb-zero"
    rel = f"knowledge/{user_id}/weak.md"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True)
    head_prose = "文首散文请勿注入ZERO_SCORE_HEAD。"
    abs_path.write_text(
        "\n".join(
            [
                head_prose,
                "",
                "## 附录索引",
                "本附录仅罗列表格编号与页码。",
            ]
        ),
        encoding="utf-8",
    )
    _upsert_item(
        db,
        KnowledgeItem(
            id="weak1",
            user_id=user_id,
            title="通用资料汇编",
            path=rel,
            status="ready",
            scope="user",
            size=abs_path.stat().st_size,
        ),
        files_root,
    )

    chapter_title = "深空探测器热控设计"
    # 无强相关分块：selected / auto 均不得注入标题占位或文首散文
    explicit = match_knowledge_excerpts(
        db,
        user_id,
        chapter_title,
        explicit_ids=["weak1"],
    )
    assert explicit.text == ""
    assert explicit.unused_reason == "no_strong_chunk"
    assert head_prose not in explicit.text
    assert "未找到与本章强相关的分块" not in explicit.text

    auto = match_knowledge_excerpts(db, user_id, chapter_title)
    assert head_prose not in auto.text
    assert "可供参考的标题" not in auto.text
    assert auto.text == ""

    db.close()
    get_settings.cache_clear()


def test_long_txt_later_window_recallable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """长 TXT 后部内容经滑窗分块后可被 chunk FTS 召回。"""
    from app.domains.knowledge.chunking import MAX_CHUNK_CHARS

    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    user_id = "u-kb-long"
    filler = "前言占位段落。" * 200
    # 保证后部标记落在后续滑窗（超过单块上限）
    assert len(filler) > MAX_CHUNK_CHARS
    marker = "后部独有关键词滑窗召回标记ALPHA_TAIL_ZONE"
    body = filler + "\n\n" + marker + "\n\n结尾说明。"
    rel = f"knowledge/{user_id}/long.txt"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True)
    abs_path.write_text(body, encoding="utf-8")
    _upsert_item(
        db,
        KnowledgeItem(
            id="long1",
            user_id=user_id,
            title="超长纯文本资料",
            path=rel,
            status="ready",
            scope="user",
            size=abs_path.stat().st_size,
        ),
        files_root,
    )

    hits = fts.search_chunks(db, "ALPHA_TAIL_ZONE", item_ids=["long1"], limit=5)
    assert hits, "后部窗口应进入 chunk FTS"

    text = match_knowledge_excerpts(
        db,
        user_id,
        "滑窗召回标记专篇",
        score_query_text="ALPHA_TAIL_ZONE 后部独有关键词",
    ).text
    assert marker in text
    assert "前言占位段落" not in text or marker in text

    db.close()
    get_settings.cache_clear()


def test_selected_scope_no_cross_user_chunk_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)
    owner = "owner-x"
    other = "other-y"
    for uid, kid, secret in [
        (owner, "own1", "业主可见质量保证专段OWNER_ONLY"),
        (other, "oth1", "他人私有质量秘密段落OTHER_ONLY"),
    ]:
        rel = f"knowledge/{uid}/{kid}.md"
        path = files_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# 质量保证\n\n{secret}", encoding="utf-8")
        _upsert_item(
            db,
            KnowledgeItem(
                id=kid,
                user_id=uid,
                title=f"{uid}质量资料",
                path=rel,
                status="ready",
                scope="user",
                size=40,
            ),
            files_root,
        )

    result = match_knowledge_excerpts(
        db,
        owner,
        "质量保证措施",
        mode="selected",
        selected_ids=["own1", "oth1"],
    )
    assert "OWNER_ONLY" in result.text
    assert "OTHER_ONLY" not in result.text

    db.close()
    get_settings.cache_clear()


def test_auto_scopes_chunk_fts_to_visible_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """auto 先限定可见条目再 FTS，他人高分不得挤占召回窗。"""
    db = _make_db(tmp_path, monkeypatch)
    files_root = Path(get_settings().FILES_ROOT)

    for item_id, user_id, title, body in [
        (
            "owner-weak",
            "owner-u",
            "一般养护",
            "# 养护\n\n弱相关：日常巡查记录表。",
        ),
        (
            "other-strong",
            "other-u",
            "施工组织设计专项",
            "# 施工组织设计\n\nOTHER_STRONG 强相关施工组织设计流水施工。",
        ),
    ]:
        rel = f"knowledge/{user_id}/{item_id}.md"
        abs_path = files_root / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(body, encoding="utf-8")
        _upsert_item(
            db,
            KnowledgeItem(
                id=item_id,
                user_id=user_id,
                title=title,
                path=rel,
                status="ready",
                scope="user",
                size=len(body),
            ),
            files_root,
        )

    result = match_knowledge_excerpts(
        db,
        "owner-u",
        "施工组织设计",
        mode="auto",
    )
    assert "OTHER_STRONG" not in result.text
    db.close()
    get_settings.cache_clear()
