"""章节上下文：共用的文本与 JSON 小工具。"""

from __future__ import annotations

import json
import re





_HEADING_RE = re.compile(r"(?m)^(#{1,3})\s+(.+?)\s*$")
_WS_RE = re.compile(r"\s+")


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip())
