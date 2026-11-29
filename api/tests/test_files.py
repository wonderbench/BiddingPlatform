"""FILES_ROOT 路径解析与原子发布。"""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from app.core.files import (
    FilePathEscapeError,
    FilePathTooLongError,
    atomic_publish_text,
    resolve_stored_path,
    to_rel_path,
)


def test_resolve_stored_path_rejects_escape(tmp_path: Path) -> None:
    root = tmp_path / "files"
    root.mkdir()
    with pytest.raises(FilePathEscapeError):
        resolve_stored_path(root, "../secret.txt")
    with pytest.raises(FilePathEscapeError):
        resolve_stored_path(root, str(tmp_path / "outside.txt"))


def test_atomic_publish_then_rel_roundtrip(tmp_path: Path) -> None:
    root = tmp_path / "files"
    rel = "projects/p1/parse_manual_abcd.md"
    final = atomic_publish_text(root, rel, "正文")
    assert final.is_file()
    assert final.read_text(encoding="utf-8") == "正文"
    assert to_rel_path(root, final) == rel
    assert resolve_stored_path(root, rel) == final.resolve()


class _WinPathNotFound(OSError):
    winerror = 3


@pytest.mark.parametrize(
    "exc",
    [
        OSError(errno.ENAMETOOLONG, "File name too long"),
        _WinPathNotFound(3, "The system cannot find the path specified"),
    ],
    ids=["enametoolong", "winerror3"],
)
def test_publish_path_too_long_gives_readable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exc: OSError
) -> None:
    def _boom(*_args: object) -> None:
        raise exc

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(FilePathTooLongError) as caught:
        atomic_publish_text(tmp_path / "files", "p1/a.md", "正文")
    assert "FILES_ROOT" in caught.value.message
    assert caught.value.code == 50010
    # 失败后临时文件不残留
    assert not list((tmp_path / "files" / "tmp" / "publish").glob("*.tmp"))


def test_publish_other_oserror_is_not_masked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: object) -> None:
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(PermissionError):
        atomic_publish_text(tmp_path / "files", "p1/a.md", "正文")
