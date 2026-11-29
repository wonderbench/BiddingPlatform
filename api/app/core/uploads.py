"""上传流式落盘：分块写入临时文件，边写边算 sha256，超限即中止，再原子提升到正式路径。"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.core.files import replace_file, resolve_stored_path

UPLOAD_CHUNK_BYTES = 1024 * 1024
_UPLOAD_TMP_SUBDIR = ("tmp", "upload")


class _AsyncReadable(Protocol):
    async def read(self, size: int = -1) -> bytes: ...


@dataclass
class StagedUpload:
    """已落到 FILES_ROOT/tmp/upload/ 的上传内容。"""

    path: Path
    size: int
    sha256: str

    def promote(self, files_root: Path, rel_path: str) -> Path:
        """os.replace 原子提升到 FILES_ROOT 相对路径；成功后临时文件不再存在。"""
        final_path = resolve_stored_path(files_root, rel_path)
        final_path.parent.mkdir(parents=True, exist_ok=True)
        replace_file(self.path, final_path)
        return final_path

    def discard(self) -> None:
        """删除未提升的临时文件；已提升则为空操作。"""
        self.path.unlink(missing_ok=True)


async def stage_upload(
    file: _AsyncReadable,
    files_root: Path,
    *,
    max_bytes: int,
    too_large: Callable[[], Exception],
    suffix: str = "",
    chunk_bytes: int = UPLOAD_CHUNK_BYTES,
) -> StagedUpload:
    """分块读取 UploadFile 写入临时文件；超过 max_bytes 立即删除临时文件并抛出 too_large()。"""
    tmp_dir = Path(files_root).joinpath(*_UPLOAD_TMP_SUBDIR)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{uuid4().hex}{suffix}"
    hasher = hashlib.sha256()
    size = 0
    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await file.read(chunk_bytes)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise too_large()
                hasher.update(chunk)
                out.write(chunk)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return StagedUpload(path=tmp_path, size=size, sha256=hasher.hexdigest())
