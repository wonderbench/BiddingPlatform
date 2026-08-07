"""编写方向 / 章目录预览流式过程中的增量解析。

流式输出可能尚未闭合 JSON；在落库前尽量抽出已可见正文或已完整的数组项，
避免弹窗整段干等。终态仍走完整 extract_* 校验。
"""

from __future__ import annotations

import json
import re

from app.integrations.llm.json_util import _strip_fence, extract_json_array, extract_json_object
from app.integrations.llm.base import LlmError

_CONTENT_OPEN = re.compile(r'"content"\s*:\s*"')
_NUMBERED_LINE = re.compile(r"(?m)^\s*\d+[\.、]\s*\S")


def peek_direction_content(accumulated: str) -> str:
    """从流式累积文本中尽量取出编写方向正文。"""
    text = (accumulated or "").strip()
    if not text:
        return ""
    try:
        obj = extract_json_object(text, kind="编写方向")
        return str(obj.get("content") or obj.get("content_md") or "").strip()
    except LlmError:
        pass

    cleaned = _strip_fence(text)
    m = _CONTENT_OPEN.search(cleaned)
    if m:
        return _read_partial_json_string(cleaned, m.end())

    # 模型偶发直接输出分点正文（无 JSON 外壳）
    if _NUMBERED_LINE.search(cleaned):
        return cleaned.strip()
    return ""


def finalize_direction_content(accumulated: str) -> str:
    """终态解析：优先 JSON.content，否则整段正文。"""
    text = (accumulated or "").strip()
    if not text:
        return ""
    try:
        obj = extract_json_object(text, kind="编写方向")
        content = str(obj.get("content") or obj.get("content_md") or "").strip()
        if content:
            return content
    except LlmError:
        pass
    cleaned = _strip_fence(text).strip()
    peeked = peek_direction_content(text)
    return peeked or cleaned


def peek_preview_items(accumulated: str) -> list[dict]:
    """从可能未闭合的 JSON 数组中提取已完整的对象项。"""
    text = (accumulated or "").strip()
    if not text:
        return []
    try:
        return extract_json_array(text, kind="章目录预览")
    except LlmError:
        pass

    cleaned = _strip_fence(text)
    start = cleaned.find("[")
    if start < 0:
        return []

    items: list[dict] = []
    i = start + 1
    n = len(cleaned)
    while i < n:
        while i < n and cleaned[i] in " \n\r\t,":
            i += 1
        if i >= n or cleaned[i] == "]":
            break
        if cleaned[i] != "{":
            break
        end = _find_matching_brace(cleaned, i)
        if end < 0:
            break
        chunk = cleaned[i : end + 1]
        try:
            obj = json.loads(chunk)
        except json.JSONDecodeError:
            break
        if isinstance(obj, dict) and isinstance(obj.get("title"), str) and obj["title"].strip():
            items.append(obj)
        i = end + 1
    return items


def _read_partial_json_string(text: str, start: int) -> str:
    """读取 JSON 字符串字面量（允许尚未遇到收尾引号）。"""
    out: list[str] = []
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/"}
            out.append(escapes.get(nxt, nxt))
            i += 2
            continue
        if ch == '"':
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _find_matching_brace(text: str, start: int) -> int:
    """返回与 text[start]=='{' 匹配的 '}' 下标；未闭合返回 -1。"""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return -1
