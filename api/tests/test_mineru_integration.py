"""MinerU 适配器单元测试（MockTransport，无真实外网）。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import pytest

from app.integrations.mineru import MineruError, parse_document_to_markdown

MINERU_ROOT = "https://mineru.net/api/v4"
UPLOAD_HOST = "https://upload.example.com"
ZIP_HOST = "https://cdn.example.com"


def _make_result_zip(md_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("demo/full.md", md_text)
    return buf.getvalue()


def test_parse_success_path(tmp_path: Path) -> None:
    pdf = tmp_path / "tender.pdf"
    pdf.write_bytes(b"%PDF-1.4 minimal")
    expected_md = "# 招标正文\n\n## 工程概况\n内容"

    poll_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/file-urls/batch"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "msg": "ok",
                    "data": {
                        "batch_id": "batch-abc",
                        "file_urls": [f"{UPLOAD_HOST}/put-here"],
                    },
                },
            )
        if request.method == "PUT" and str(request.url).startswith(UPLOAD_HOST):
            return httpx.Response(200)
        if request.method == "GET" and "/extract-results/batch/" in request.url.path:
            poll_calls["n"] += 1
            if poll_calls["n"] < 2:
                state = "running"
            else:
                state = "done"
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-abc",
                        "extract_result": [
                            {
                                "file_name": "tender.pdf",
                                "state": state,
                                "full_zip_url": f"{ZIP_HOST}/out.zip",
                            }
                        ],
                    },
                },
            )
        if request.method == "GET" and str(request.url).startswith(ZIP_HOST):
            return httpx.Response(200, content=_make_result_zip(expected_md))
        return httpx.Response(404, text="unexpected")

    transport = httpx.MockTransport(handler)
    md = parse_document_to_markdown(
        token="sk-test",
        file_path=pdf,
        poll_interval_sec=0.01,
        poll_timeout_sec=5.0,
        _transport=transport,
    )
    assert md == expected_md
    assert poll_calls["n"] >= 2


def test_parse_auth_failure(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"x")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(401, json={"code": -1, "msg": "unauthorized"})
        return httpx.Response(404)

    with pytest.raises(MineruError, match="鉴权失败"):
        parse_document_to_markdown(
            token="bad",
            file_path=pdf,
            _transport=httpx.MockTransport(handler),
        )


def test_parse_poll_timeout(tmp_path: Path) -> None:
    pdf = tmp_path / "slow.pdf"
    pdf.write_bytes(b"pdf")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/file-urls/batch"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-slow",
                        "file_urls": [f"{UPLOAD_HOST}/u"],
                    },
                },
            )
        if request.method == "PUT":
            return httpx.Response(200)
        if request.method == "GET" and "/extract-results/batch/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {"file_name": "slow.pdf", "state": "running"},
                        ],
                    },
                },
            )
        return httpx.Response(404)

    with pytest.raises(MineruError, match="超时"):
        parse_document_to_markdown(
            token="sk-test",
            file_path=pdf,
            poll_interval_sec=0.02,
            poll_timeout_sec=0.05,
            _transport=httpx.MockTransport(handler),
        )
