"""图片元数据规则：标签规范化与上限。"""

from collections.abc import Iterable

MAX_TAGS_PER_IMAGE = 10
MAX_TAG_LENGTH = 20


def normalize_tags(raw: Iterable[str]) -> list[str]:
    """合并空白、转小写、去空与去重，保持首次出现顺序。"""
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        tag = " ".join(item.split()).lower()
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


def validate_tags(tags: list[str]) -> list[str]:
    """已规范化标签的长度与数量校验；供 DTO 与批量合并后复用。"""
    if any(len(tag) > MAX_TAG_LENGTH for tag in tags):
        raise ValueError(f"单个标签最长 {MAX_TAG_LENGTH} 个字符")
    if len(tags) > MAX_TAGS_PER_IMAGE:
        raise ValueError(f"每张图片最多 {MAX_TAGS_PER_IMAGE} 个标签")
    return tags
