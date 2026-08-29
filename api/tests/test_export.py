"""M6：DOCX 导出 Job。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import zipfile
from collections.abc import Generator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.export.handlers import handle_export_docx
from app.domains.jobs.models import Job
from app.main import app
from app.models import Base
from tests.test_chapters import _seed_outline_leaves, _token


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _db_session() -> Session:
    override = app.dependency_overrides[get_db]
    gen = override()
    return next(gen)


def test_export_docx_handler_writes_nonempty_docx(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "第一节正文。\n\n第二段说明。", "expected_version": 1},
    )

    started = client.post(f"/api/v1/projects/{project_id}/export", headers=headers)
    assert started.status_code == 200
    body = started.json()["data"]
    export_id = body["export_id"]
    job_id = body["job_id"]

    session = _db_session()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_export_docx(session, job, ExecutionClaim.from_job(job))
        assert result["export_id"] == export_id
        out_path = Path(result["path"])
        assert out_path.is_file()
        assert out_path.stat().st_size > 0
        with zipfile.ZipFile(out_path) as zf:
            assert "word/document.xml" in zf.namelist()
    finally:
        session.close()

    status = client.get(f"/api/v1/exports/{export_id}", headers=headers)
    assert status.status_code == 200
    public = status.json()["data"]
    assert public["status"] == "succeeded"
    assert public["download_ready"] is True
    assert "path" not in public

    session = _db_session()
    try:
        from app.domains.export.models import Export

        row = session.get(Export, export_id)
        assert row is not None
        assert row.path == f"{project_id}/exports/{export_id}.docx"
        assert not Path(row.path).is_absolute()
    finally:
        session.close()

    download = client.get(f"/api/v1/exports/{export_id}/download", headers=headers)
    assert download.status_code == 200
    assert (
        download.headers.get("content-type", "")
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    from docx import Document

    doc = Document(BytesIO(download.content))
    assert doc.sections, "应有节/页设置"
    section = doc.sections[0]
    assert section.page_width is not None
    texts = [p.text for p in doc.paragraphs if p.text.strip()]
    assert texts, "应有段落文本"
    assert any("第一节正文" in t or "第二段" in t for t in texts)
    with zipfile.ZipFile(BytesIO(download.content)) as zf:
        document_xml = zf.read("word/document.xml")
    assert b"w:sectPr" in document_xml
    assert b"w:spacing" in document_xml or b"w:rFonts" in document_xml


def test_outline_and_chapter_downloads_support_markdown_and_docx(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    chapters = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = chapters.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "章节下载正文。", "expected_version": 1},
    )

    outline_md = client.get(
        f"/api/v1/projects/{project_id}/outline/download?format=md", headers=headers
    )
    assert outline_md.status_code == 200
    assert outline_md.headers["content-type"].startswith("text/markdown")
    assert "第一章" in outline_md.text
    assert "filename*=" in outline_md.headers["content-disposition"]

    outline_docx = client.get(
        f"/api/v1/projects/{project_id}/outline/download?format=docx", headers=headers
    )
    assert outline_docx.status_code == 200
    with zipfile.ZipFile(BytesIO(outline_docx.content)) as archive:
        assert "word/document.xml" in archive.namelist()
        assert "第一章" in archive.read("word/document.xml").decode("utf-8")

    chapter_md = client.get(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}/download?format=md",
        headers=headers,
    )
    assert chapter_md.status_code == 200
    assert "章节下载正文。" in chapter_md.text

    chapter_docx = client.get(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}/download?format=docx",
        headers=headers,
    )
    assert chapter_docx.status_code == 200
    with zipfile.ZipFile(BytesIO(chapter_docx.content)) as archive:
        assert "word/document.xml" in archive.namelist()
        assert "章节下载正文。" in archive.read("word/document.xml").decode("utf-8")


def test_export_options_prefs_list_and_preflight(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={
            "content_md": "路润科技有限公司\n\n| A | B |\n| --- | --- |\n| 1 | 2 |",
            "expected_version": 1,
        },
    )

    pre = client.get(f"/api/v1/projects/{project_id}/export/preflight", headers=headers)
    assert pre.status_code == 200
    pre_data = pre.json()["data"]
    assert pre_data["can_export"] is True
    assert any(c["id"] == "content" and c["ok"] for c in pre_data["checks"])
    empty_chk = next(c for c in pre_data["checks"] if c["id"] == "empty_chapters")
    assert empty_chk["ok"] is True
    assert "均有正文" in empty_chk["message"]
    assert any("有限公司" in h for h in pre_data["blind_hits"])

    prefs = client.put(
        f"/api/v1/projects/{project_id}/export/prefs",
        headers=headers,
        json={
            "options": {
                "profile": "table",
                "font_cn": "仿宋",
                "body_font_size_pt": 10.5,
                "include_static_toc": True,
            }
        },
    )
    assert prefs.status_code == 200
    assert prefs.json()["data"]["options"]["profile"] == "table"

    got = client.get(f"/api/v1/projects/{project_id}/export/prefs", headers=headers)
    assert got.json()["data"]["options"]["font_cn"] == "仿宋"

    started = client.post(
        f"/api/v1/projects/{project_id}/export",
        headers=headers,
        json={
            "options": {
                "profile": "table",
                "font_cn": "仿宋",
                "margin_mm": 22,
                "include_static_toc": True,
            },
            "save_as_prefs": True,
        },
    )
    assert started.status_code == 200
    export_id = started.json()["data"]["export_id"]
    job_id = started.json()["data"]["job_id"]

    session = _db_session()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        handle_export_docx(session, job, ExecutionClaim.from_job(job))
    finally:
        session.close()

    history = client.get(f"/api/v1/projects/{project_id}/exports", headers=headers)
    assert history.status_code == 200
    items = history.json()["data"]["items"]
    assert len(items) >= 1
    assert items[0]["id"] == export_id
    assert items[0]["profile"] == "table"
    assert items[0]["download_ready"] is True


def test_export_preflight_validates_body_background_and_blind_mode(
    client: TestClient,
) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    chapter_id = client.get(
        f"/api/v1/projects/{project_id}/chapters", headers=headers
    ).json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "可导出正文。", "expected_version": 1},
    )

    missing = client.put(
        f"/api/v1/projects/{project_id}/export/prefs",
        headers=headers,
        json={"options": {"header_background_key": "missing-background"}},
    )
    assert missing.status_code == 200
    preflight = client.get(
        f"/api/v1/projects/{project_id}/export/preflight", headers=headers
    ).json()["data"]
    background = next(
        item for item in preflight["checks"] if item["id"] == "header_background"
    )
    assert background["ok"] is False
    assert preflight["can_export"] is False
    blocked_start = client.post(
        f"/api/v1/projects/{project_id}/export",
        headers=headers,
        json={"options": {"header_background_key": "missing-background"}},
    )
    assert blocked_start.status_code == 400
    assert "正文背景图" in blocked_start.json()["message"]

    custom_profile = client.put(
        f"/api/v1/projects/{project_id}/export/prefs",
        headers=headers,
        json={
            "options": {
                "profile": "blind",
                "header_background_key": "missing-background",
            }
        },
    )
    assert custom_profile.status_code == 200
    assert custom_profile.json()["data"]["options"]["blind_mode"] is False
    assert client.get(
        f"/api/v1/projects/{project_id}/export/preflight", headers=headers
    ).json()["data"]["can_export"] is False

    blind = client.put(
        f"/api/v1/projects/{project_id}/export/prefs",
        headers=headers,
        json={
            "options": {
                "blind_mode": True,
                "header_background_key": "missing-background",
            }
        },
    )
    assert blind.status_code == 200
    assert blind.json()["data"]["options"]["header_background_key"] is None
    preflight = client.get(
        f"/api/v1/projects/{project_id}/export/preflight", headers=headers
    ).json()["data"]
    background = next(
        item for item in preflight["checks"] if item["id"] == "header_background"
    )
    assert background["ok"] is True
    assert preflight["can_export"] is True


def test_export_split_by_l1_creates_multiple_rows(client: TestClient) -> None:
    """两个 L1 → 一次导出创建两条 Export，Job payload 含 export_ids。"""
    import json

    headers = {"Authorization": f"Bearer {_token(client)}"}
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "分册样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护"},
            "markdown_text": "# 招标",
            "expected_revision": 1,
        },
    )
    client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})

    outline = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章 组织", "level": 1, "target_words": 1000, "sort": 0},
                {"title": "第二章 质量", "level": 1, "target_words": 1000, "sort": 1},
            ],
            "expected_revision": 1,
        },
    )
    nodes = outline.json()["data"]["nodes"]
    assert len(nodes) == 2
    l1_a, l1_b = nodes[0]["id"], nodes[1]["id"]
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": l1_a,
                    "title": "第一章 组织",
                    "level": 1,
                    "target_words": 1000,
                    "sort": 0,
                },
                {
                    "title": "第一节",
                    "level": 2,
                    "target_words": 400,
                    "sort": 1,
                    "parent_id": l1_a,
                },
                {
                    "id": l1_b,
                    "title": "第二章 质量",
                    "level": 1,
                    "target_words": 1000,
                    "sort": 2,
                },
                {
                    "title": "第一节",
                    "level": 2,
                    "target_words": 400,
                    "sort": 3,
                    "parent_id": l1_b,
                },
            ],
            "expected_revision": 2,
        },
    )
    client.post(f"/api/v1/projects/{project_id}/outline/confirm", headers=headers, json={})

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapters = listed.json()["data"]["chapters"]
    assert len(chapters) >= 1
    for ch in chapters:
        client.patch(
            f"/api/v1/projects/{project_id}/chapters/{ch['id']}",
            headers=headers,
            json={"content_md": f"{ch.get('title') or '章'}正文。", "expected_version": ch["version"]},
        )

    started = client.post(
        f"/api/v1/projects/{project_id}/export",
        headers=headers,
        json={
            "options": {
                "profile": "blind",
                "blind_mode": False,
                "split_by_l1": True,
                "include_static_toc": False,
                "include_score_index": False,
                "chapter_section_break": False,
            }
        },
    )
    assert started.status_code == 200
    body = started.json()["data"]
    assert body["export_id"]
    assert len(body["export_ids"]) == 2
    assert body["export_ids"][0] == body["export_id"]
    job_id = body["job_id"]

    session = _db_session()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        payload = json.loads(job.payload_json or "{}")
        assert len(payload["export_ids"]) == 2
        assert payload["export_ids"][0]["l1_node_id"] == l1_a
        assert payload["export_ids"][1]["l1_node_id"] == l1_b
        result = handle_export_docx(session, job, ExecutionClaim.from_job(job))
        assert len(result["export_ids"]) == 2
        assert len(result["paths"]) == 2
        for p in result["paths"]:
            assert Path(p).is_file()
            with zipfile.ZipFile(p) as zf:
                assert "word/document.xml" in zf.namelist()
    finally:
        session.close()

    history = client.get(f"/api/v1/projects/{project_id}/exports", headers=headers)
    items = history.json()["data"]["items"]
    succeeded = [i for i in items if i["status"] == "succeeded"]
    assert len(succeeded) >= 2
    titles = {
        (i.get("options") or {}).get("split_chapter_title")
        for i in succeeded
        if (i.get("options") or {}).get("split_by_l1")
    }
    assert "第一章 组织" in titles
    assert "第二章 质量" in titles

    # 下载文件名用章标题
    for item in succeeded:
        if not (item.get("options") or {}).get("split_chapter_title"):
            continue
        dl = client.get(f"/api/v1/exports/{item['id']}/download", headers=headers)
        assert dl.status_code == 200
        cd = dl.headers.get("content-disposition", "")
        assert "组织" in cd or "质量" in cd or "docx" in cd.lower()
