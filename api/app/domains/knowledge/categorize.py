"""知识库类目推断：目录约定 > 映射文件 > 启发式。"""

from __future__ import annotations

import json
from pathlib import Path

from app.domains.knowledge.enums import CATEGORY_DIR_NAMES, KnowledgeCategory


def category_from_rel_path(rel: str) -> str | None:
    """knowledge/_system/{category}/file.md → category；非法名忽略。"""
    parts = Path(rel).parts
    # expected: knowledge, _system, <cat>, file
    if len(parts) >= 4 and parts[0] == "knowledge" and parts[1] == "_system":
        cat = parts[2]
        if cat in CATEGORY_DIR_NAMES:
            return cat
    return None


def load_category_map(system_dir: Path) -> dict[str, str]:
    """可选 _categories.json：文件名 → category。"""
    path = system_dir / "_categories.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, val in raw.items():
        name = str(key).strip()
        cat = str(val).strip()
        if name and cat in CATEGORY_DIR_NAMES:
            out[name] = cat
            out[Path(name).name] = cat
    return out


def infer_category(*, rel: str, filename: str, title: str, mapping: dict[str, str]) -> str:
    """目录 → 映射 → 启发式 → other。"""
    from_dir = category_from_rel_path(rel)
    if from_dir:
        return from_dir
    mapped = mapping.get(filename) or mapping.get(Path(filename).name)
    if mapped:
        return mapped
    return _heuristic(filename=filename, title=title)


def _heuristic(*, filename: str, title: str) -> str:
    u = f"{filename} {title}".upper()
    # 施工
    if any(
        x in u
        for x in (
            "施工",
            "JTG_F",
            "JTG/T F",
            "JTG F",
            "F40",
            "F80",
            "F90",
            "F30",
            "F20",
            "F31",
            "3610",
            "3650",
        )
    ):
        return KnowledgeCategory.CONSTRUCTION.value
    # 养护
    if any(
        x in u
        for x in (
            "养护",
            "JTG_H",
            "JTG H",
            "H10",
            "H12",
            "H30",
            "H21",
            "5110",
            "5120",
            "5142",
            "5150",
            "5210",
            "5211",
            "5220",
            "5610",
            "5421",
        )
    ):
        return KnowledgeCategory.MAINTENANCE.value
    # 设计
    if any(
        x in u
        for x in (
            "设计",
            "绿化",
            "JTG_B",
            "JTG B",
            "JTG_D",
            "JTG D",
            "B01",
            "B02",
            "B03",
            "B04",
            "B05",
            "D40",
            "D50",
            "D60",
            "D81",
            "D82",
        )
    ):
        return KnowledgeCategory.DESIGN.value
    # 检测试验
    if any(
        x in u
        for x in (
            "试验",
            "检测",
            "检验",
            "GB_T",
            "GB/T",
            "E20",
            "E61",
            "3420",
            "2182",
            "5214",
        )
    ):
        return KnowledgeCategory.TESTING.value
    # 管理/办法
    if any(x in u for x in ("办法", "规程", "管理", "措施", "TAOPA", "编制办法", "资产管理")):
        return KnowledgeCategory.MANAGEMENT.value
    return KnowledgeCategory.OTHER.value
