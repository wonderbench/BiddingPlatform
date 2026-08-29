"""FILES_ROOT 相对路径解析与原子发布。"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import uuid4

_TMP_SUBDIR = "tmp"


class FilePathEscapeError(ValueError):
    """存储路径解析后落在 FILES_ROOT 之外。"""


def resolve_stored_path(files_root: Path, stored: str) -> Path:
    """将库内路径解析为绝对路径；必须落在 FILES_ROOT 内。

    兼容历史绝对路径：仅当其仍位于 FILES_ROOT 下时接受。
    """
    root = files_root.resolve()
    raw = (stored or "").strip()
    if not raw:
        raise FilePathEscapeError("空文件路径")
    candidate = Path(raw)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / raw).resolve()
    if not resolved.is_relative_to(root):
        raise FilePathEscapeError("文件路径超出 FILES_ROOT")
    return resolved


def to_rel_path(files_root: Path, abs_path: Path) -> str:
    rel = abs_path.resolve().relative_to(files_root.resolve())
    return rel.as_posix()


def export_rel_path(project_id: str, export_id: str) -> str:
    return f"{project_id}/exports/{export_id}.docx"


def atomic_publish_bytes(files_root: Path, rel_path: str, data: bytes) -> Path:
    """临时写入 → sha256 校验 → 原子提升到正式相对路径。"""
    root = files_root.resolve()
    final_path = resolve_stored_path(root, rel_path)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = root / _TMP_SUBDIR / "publish"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{uuid4().hex}.tmp"
    expected = hashlib.sha256(data).hexdigest()
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        actual = hashlib.sha256(tmp_path.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError("临时文件哈希与写入内容不一致")
        os.replace(tmp_path, final_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    written = hashlib.sha256(final_path.read_bytes()).hexdigest()
    if written != expected:
        raise RuntimeError("正式文件哈希校验失败")
    return final_path


def atomic_publish_text(files_root: Path, rel_path: str, text: str) -> Path:
    return atomic_publish_bytes(files_root, rel_path, text.encode("utf-8"))


def unlink_stored(files_root: Path, stored: str) -> None:
    try:
        path = resolve_stored_path(files_root, stored)
    except FilePathEscapeError:
        return
    if path.is_file():
        path.unlink(missing_ok=True)
