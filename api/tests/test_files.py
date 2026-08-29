"""FILES_ROOT 路径解析与原子发布。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.files import (
    FilePathEscapeError,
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
