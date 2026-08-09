"""章节定位：排除交叉引用，命中真章（不实调 LLM）。"""

from __future__ import annotations

from pathlib import Path

from app.domains.parse.overview_extract import _overview_region_text
from app.domains.parse.region_locate import is_cross_ref_title, pick_atx_start
from app.domains.parse.score_extract import _ATX_SCORE_RE, _score_region_text

_REPO_ROOT = Path(__file__).resolve().parents[2]
_XJ_MD = (
    _REPO_ROOT
    / "data"
    / "files"
    / "projects"
    / "597f9155-11cd-4be9-8252-1369796c358f"
    / "parse_mineru_ed4654bf.md"
)

# 复现「对应/见第N章」误命中的最小样例
_CROSS_REF_FIXTURE = """# 第一章投标邀请函

## 1.6.4 优先采购规定见第六章《评标程序、评标方法和评标标准》（如涉及）。

## 8.2 投标人应当对所投采购包对应第五章《采购需求》所列的全部内容进行投标。

短条款。

# **第五章采购需求**

## 一、项目概况

2.建设地点：乌鲁木齐市

5.工程建筑安装费1804.54万元，监理限价44.46万元。

# **第六章 评标程序、评标方法和评标标准**

## 2.15 **详细评审**

**详细评审标准**

<table><tr><td>评分因素</td><td>分值</td></tr>
<tr><td>监理服务总体方案</td><td>20</td></tr>
<tr><td>进度控制</td><td>10</td></tr></table>

# **第七章投标文件格式**

格式附件。
"""


def test_cross_ref_title_detection() -> None:
    assert is_cross_ref_title("8.2 对应第五章《采购需求》所列内容投标")
    assert is_cross_ref_title("优先采购规定见第六章《评标标准》")
    assert not is_cross_ref_title("第五章采购需求**")
    assert not is_cross_ref_title("第六章 评标程序、评标方法和评标标准**")


def test_overview_region_skips_cross_ref_to_chapter_five() -> None:
    region = _overview_region_text(_CROSS_REF_FIXTURE)
    assert "乌鲁木齐" in region
    assert "1804.54" in region
    assert "第五章采购需求" in region
    assert "对应第五章" not in region
    assert region.strip().startswith("#")


def test_score_region_skips_cross_ref_to_chapter_six() -> None:
    region = _score_region_text(_CROSS_REF_FIXTURE)
    assert "详细评审标准" in region
    assert "监理服务总体方案" in region
    assert "见第六章" not in region
    start = pick_atx_start(_CROSS_REF_FIXTURE, _ATX_SCORE_RE)
    assert start is not None
    assert "第六章 评标程序" in _CROSS_REF_FIXTURE[start : start + 80]


def test_real_xj_md_regions_when_present() -> None:
    """本地落盘样例（监理招文）：有则强校验，无则跳过。"""
    if not _XJ_MD.is_file():
        return
    text = _XJ_MD.read_text(encoding="utf-8")
    ov = _overview_region_text(text)
    assert "乌鲁木齐" in ov
    assert "1804.54" in ov
    assert len(ov) > 1000
    sc = _score_region_text(text)
    assert "详细评审标准" in sc or "监理服务总体方案" in sc
    assert "见第六章《评标程序" not in sc[:200]
