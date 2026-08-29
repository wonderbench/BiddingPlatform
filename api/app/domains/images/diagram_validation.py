"""流程图源码与发布 PNG 的安全边界校验。"""

from __future__ import annotations

import re
import warnings
from hashlib import sha256
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from app.domains.images.errors import (
    DiagramNotPublishableError,
    DiagramPngInvalidError,
    DiagramSourceInvalidError,
)

MAX_SOURCE_CHARS = 50_000
MAX_DIAGRAM_NODES = 80
MAX_DIAGRAM_EDGES = 120
MAX_PNG_BYTES = 8 * 1024 * 1024
MAX_PNG_SIDE = 2_400
MAX_PNG_PIXELS = 3_600_000

_FRONTMATTER_RE = re.compile(r"^\ufeff?\s*---(?:\s*$|\r?\n)", re.I)
_DIRECTIVE_RE = re.compile(r"%%\s*(?:\{|init\b)|\binitialize\s*\(", re.I)
_COMMENT_LINE_RE = re.compile(r"^\s*%%(?!\s*\{).*$", re.M)
_GRAPH_HEADER_RE = re.compile(r"^(?:flowchart|graph)\s+(?:TB|TD|BT|LR|RL)\b", re.I)
_EDGE_RE = re.compile(r"-->|---|-\.\->|==>")
_NODE_RE = re.compile(r"(?m)(?:^|[;\s])(\w[\w-]*)\s*(?:\[|\(|\{)")
_EDGE_NODE_RE = re.compile(
    r"(\w[\w-]*)\s*(?=(?:-->|---|-\.\->|==>))|"
    r"(?:-->|---|-\.\->|==>)\s*(\w[\w-]*)"
)
_BARE_NODE_RE = re.compile(r"(?m)^\s*(\w[\w-]*)\s*(?:::{1}[\w-]+)?\s*;?\s*$")
_FORBIDDEN_RE = re.compile(
    r"https?:|//|<\s*(?:img|image|svg)\b|xlink:href|\]\(\s*http|"
    r"\bclick\s+|javascript:|data:|\bimg\s*:|\bimage\s+",
    re.I,
)


def effective_source(source: str) -> str:
    """去 BOM、Mermaid 行注释与空白，供空图和首 token 判断。"""
    text = (source or "").lstrip("\ufeff")
    return _COMMENT_LINE_RE.sub("", text).strip()


def validate_diagram_source(source: str, *, publishing: bool = False) -> str:
    """保存做安全粗检；发布另外要求有效源码非空。"""
    text = source or ""
    if len(text) > MAX_SOURCE_CHARS:
        raise DiagramSourceInvalidError("流程图源码不能超过 50000 字符")
    if _FRONTMATTER_RE.search(text):
        raise DiagramSourceInvalidError("流程图源码不允许 YAML frontmatter")
    if _DIRECTIVE_RE.search(text):
        raise DiagramSourceInvalidError("流程图源码不允许配置 directive")
    if _FORBIDDEN_RE.search(text):
        raise DiagramSourceInvalidError("流程图源码不允许外链、HTML、图片或点击指令")

    effective = effective_source(text)
    if not effective:
        if publishing:
            raise DiagramNotPublishableError()
        return effective
    if not _GRAPH_HEADER_RE.match(effective):
        raise DiagramSourceInvalidError("F1 仅支持 flowchart/graph 与标准方向")
    nodes = set(_NODE_RE.findall(effective))
    for left, right in _EDGE_NODE_RE.findall(effective):
        nodes.add(left or right)
    nodes.update(_BARE_NODE_RE.findall(effective))
    if len(nodes) > MAX_DIAGRAM_NODES:
        raise DiagramSourceInvalidError("流程图节点不能超过 80 个")
    if len(_EDGE_RE.findall(effective)) > MAX_DIAGRAM_EDGES:
        raise DiagramSourceInvalidError("流程图连线不能超过 120 条")
    return effective


def source_sha256(source: str) -> str | None:
    if not effective_source(source):
        return None
    return sha256(source.encode("utf-8")).hexdigest()


def validate_diagram_png(content: bytes) -> tuple[str, int, int]:
    """严格验证浏览器发布的 PNG，返回 sha256、宽、高。"""
    if len(content) < 8 or len(content) > MAX_PNG_BYTES:
        raise DiagramPngInvalidError("PNG 大小必须在 8 字节至 8MiB 之间")
    if not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise DiagramPngInvalidError("发布文件不是有效 PNG")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                if image.format != "PNG":
                    raise DiagramPngInvalidError("发布文件必须为 PNG")
                width, height = image.size
                if width <= 0 or height <= 0 or width > MAX_PNG_SIDE or height > MAX_PNG_SIDE:
                    raise DiagramPngInvalidError("PNG 宽高不能超过 2400 像素")
                if width * height > MAX_PNG_PIXELS:
                    raise DiagramPngInvalidError("PNG 总像素不能超过 360 万")
                if int(getattr(image, "n_frames", 1) or 1) != 1:
                    raise DiagramPngInvalidError("流程图 PNG 只能包含单帧")
                if len(repr(image.info)) > 65_536:
                    raise DiagramPngInvalidError("PNG 元数据过大")
                # 先以头部尺寸拒绝超大图，再解码，避免恶意尺寸在校验前占用大量内存。
                image.load()
    except DiagramPngInvalidError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise DiagramPngInvalidError("PNG 无法解码") from exc
    return sha256(content).hexdigest(), width, height
