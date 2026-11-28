"""流式上传 helper 单测。"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest

from app.core.uploads import stage_upload


class _FakeUpload:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    async def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self._data) - self._pos
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


class _TooLarge(Exception):
    pass


def _upload_tmp_files(root: Path) -> list[Path]:
    tmp = root / "tmp" / "upload"
    return [p for p in tmp.glob("*") if p.is_file()] if tmp.exists() else []


def test_stage_upload_normal_and_promote(tmp_path: Path) -> None:
    data = b"hello world" * 1000
    staged = asyncio.run(
        stage_upload(
            _FakeUpload(data), tmp_path, max_bytes=len(data), too_large=_TooLarge, suffix=".txt",
            chunk_bytes=100,
        )
    )
    assert staged.size == len(data)
    assert staged.sha256 == hashlib.sha256(data).hexdigest()
    assert staged.path.parent == tmp_path / "tmp" / "upload"
    assert staged.path.suffix == ".txt"
    final = staged.promote(tmp_path, "a/b/c.txt")
    assert final == (tmp_path / "a" / "b" / "c.txt").resolve()
    assert final.read_bytes() == data
    assert _upload_tmp_files(tmp_path) == []
    staged.discard()  # 已提升后为空操作


def test_stage_upload_oversize_aborts_and_cleans(tmp_path: Path) -> None:
    data = b"x" * 1000
    with pytest.raises(_TooLarge):
        asyncio.run(
            stage_upload(
                _FakeUpload(data), tmp_path, max_bytes=999, too_large=_TooLarge, chunk_bytes=100
            )
        )
    assert _upload_tmp_files(tmp_path) == []


def test_stage_upload_empty_and_discard(tmp_path: Path) -> None:
    staged = asyncio.run(
        stage_upload(_FakeUpload(b""), tmp_path, max_bytes=10, too_large=_TooLarge)
    )
    assert staged.size == 0
    assert staged.sha256 == hashlib.sha256(b"").hexdigest()
    staged.discard()
    assert _upload_tmp_files(tmp_path) == []
