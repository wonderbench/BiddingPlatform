"""目录启发式：原生 TOC / ATX / 条款分离（落盘样例可测，无付费 API）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.structure import extract_structure_from_markdown

# api/tests → 仓库根
_REPO_ROOT = Path(__file__).resolve().parents[2]
_REAL_MD_CANDIDATES = list(
    (_REPO_ROOT / "data" / "files" / "projects").glob("*/parse_mineru_*.md")
)


def test_prefers_native_toc_and_strips_bold() -> None:
    md = """**总目录**

第一章投标邀请函\t3
第二章投标人须知\t8
第三章投标文件格式\t22

# **第一章投标邀请函**

1、总预算金额最高限价：人民币壹佰万元。
2.落实政府采购政策要求。

# **第二章投标人须知**
"""
    result = extract_structure_from_markdown(md, "sample.md")
    ov = result["overview"]
    toc = ov["toc"]
    assert toc == ["第一章投标邀请函", "第二章投标人须知", "第三章投标文件格式"]
    assert ov["sections"] == toc
    assert result["quality"]["toc_source"] == "native"
    assert all("**" not in t for t in toc)
    # 条款噪声不进 sections
    assert not any("总预算" in t for t in toc)
    assert any("总预算" in c for c in ov["clauses"])


def test_atx_fallback_chapter_and_format_sections() -> None:
    md = """# **第一章投标邀请函**

正文条款：

1、总预算金额最高限价。

# **第三章投标文件格式**

## **1、授权委托书**

## **2、投标函**

# **第六章评分标准**
"""
    result = extract_structure_from_markdown(md)
    toc = result["overview"]["toc"]
    assert "第一章投标邀请函" in toc
    assert "1、授权委托书" in toc
    assert "2、投标函" in toc
    assert "第六章评分标准" in toc
    assert not any("总预算" in t for t in toc)
    assert result["quality"]["toc_source"] == "atx"


def test_atx_near_duplicate_toc_normalized() -> None:
    md = """# 第三章投标文件格式

## **7、拟投入本项目设备配备一览表**

## <strong>拟投入本项目设备配备一览表（第__标段）</strong>

# 第六章评分标准
"""
    result = extract_structure_from_markdown(md)
    toc = result["overview"]["toc"]
    assert "7、拟投入本项目设备配备一览表" in toc
    assert not any("第__标段" in t or "第_标段" in t for t in toc)


@pytest.mark.skipif(not _REAL_MD_CANDIDATES, reason="无本地 MinerU 落盘样例")
def test_real_mineru_md_toc_reasonable() -> None:
    text = _REAL_MD_CANDIDATES[0].read_text(encoding="utf-8", errors="replace")
    result = extract_structure_from_markdown(text, _REAL_MD_CANDIDATES[0].name)
    toc = result["overview"]["toc"]
    assert 3 <= len(toc) <= 40
    assert any("章" in t for t in toc)
    assert all("**" not in t for t in toc)
    # 不应撞满旧逻辑的 80 条条款噪声
    assert len(toc) < 80
    assert result["quality"]["section_count"] == len(toc)
