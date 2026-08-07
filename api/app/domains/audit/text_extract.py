"""招文/投标稿纯文本抽取（供 LLM 输入）。"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

LLM_TEXT_LIMIT = 20_000


def extract_plain_text(file_path: Path, original_name: str) -> str:
    """从已落盘文件抽取 UTF-8 文本；不可解析格式返回占位说明。"""
    if not file_path.is_file():
        return f"（文件不存在：{original_name}）"

    ext = file_path.suffix.lower()
    if ext in {".txt", ".md", ".markdown"}:
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        return truncate_for_llm(text)

    if ext == ".docx":
        try:
            text = _docx_plain(file_path)
        except OSError:
            text = ""
        if text.strip():
            return truncate_for_llm(text)
        return _stub_message(ext, original_name)

    if ext in {".doc", ".pdf"}:
        return _stub_message(ext, original_name)

    return _stub_message(ext or "unknown", original_name)


def truncate_for_llm(text: str, limit: int = LLM_TEXT_LIMIT) -> str:
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    return stripped[:limit] + "\n…（正文已截断）"


def write_extracted_text(files_root: Path, rel_path: str, text: str) -> str:
    """将抽取文本写入 FILES_ROOT 下相对路径，返回相对路径。"""
    out_rel = rel_path
    abs_path = files_root / out_rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_text(text, encoding="utf-8")
    return out_rel


def read_stored_text(files_root: Path, rel_path: str | None) -> str:
    if not rel_path:
        return ""
    path = files_root / rel_path
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _stub_message(ext: str, name: str) -> str:
    return (
        f"【格式占位】当前无法从 {ext} 文件「{name}」自动抽取全文，"
        "后续质检将结合文件名与启发式规则；建议上传 .txt/.md 或 .docx 以获得更准确结果。"
    )


def _docx_plain(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
    # 段落换行 + 去标签
    xml = re.sub(r"</w:p>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
