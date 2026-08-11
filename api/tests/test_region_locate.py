"""章节定位：排除交叉引用，命中真章（不实调 LLM）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.evidence_pack import collect_evidence_regions
from app.domains.parse.overview_extract import _overview_region_text
from app.domains.parse.region_locate import (
    is_cross_ref_title,
    is_embedded_anchor,
    pick_atx_start,
)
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
_JS_MD = (
    _REPO_ROOT
    / "data"
    / "files"
    / "projects"
    / "7ef0be79-4fe6-4783-bdc4-74231000bfa1"
    / "parse_mineru_7cd89c6a.md"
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

# 磋商文件：句中「采购需求」伪锚 + 真章「项目需求」
_PROJECT_REQ_FIXTURE = """## 第一章 竞争性磋商公告

## 一、项目基本情况

1.4 采购需求：本项目开展两轮检查。

## 第二章 磋商须知

6.2.1 经磋商确定最终采购需求和提交最后报价的供应商后，由磋商小组采用综合评分法。

## 6.2.2 评审标准

见本磋商文件第五章。

## 第四章 项目需求

## 一、项目背景

建设地点：南京市

## 二、项目内容

检查对象：全省普通国省道。

## 第五章 评审方法和评审标准

评分表略。
"""

# 公路检测标：无「采购需求」章；真范围在公告「招标范围」，须知另有「1.1 项目概况」套话
_BID_SCOPE_VS_NOTICE_FIXTURE = """## 招标公告

## 2．项目概况与招标范围

## 2.1工程概况

本次招标共涉及界龙线等8条道路。

## 2.2招标范围及标段划分

具体工作内容（包括但不限于）：对项目涉及到的各类标准试验进行标准试验验证，验证频率100%；对原材料进行抽检试验，检测频率不低于5%。

## 投标人须知前附表

条款略。

## 1.1 项目概况

1.1.1根据《中华人民共和国招标投标法》等有关法律、法规和规章的规定，本招标项目已具备招标条件，现对本标段试验检测进行招标。

1.1.2 本招标项目招标人：见投标人须知前附表。
"""


def test_cross_ref_title_detection() -> None:
    assert is_cross_ref_title("8.2 对应第五章《采购需求》所列内容投标")
    assert is_cross_ref_title("优先采购规定见第六章《评标标准》")
    assert not is_cross_ref_title("第五章采购需求**")
    assert not is_cross_ref_title("第六章 评标程序、评标方法和评标标准**")


@pytest.mark.parametrize(
    ("line", "key", "embedded"),
    [
        ("最终采购需求和提交最后报价的供应商后", "采购需求", True),
        ("采购需求中的技术、服务要求", "采购需求", True),
        ("第五章采购需求", "采购需求", False),
        ("1.4 采购需求：", "采购需求", False),
        ("第四章 项目需求", "项目需求", False),
    ],
)
def test_embedded_anchor_detection(line: str, key: str, embedded: bool) -> None:
    pos = line.find(key)
    assert pos >= 0
    assert is_embedded_anchor(line, pos, key) is embedded


def test_overview_region_skips_cross_ref_to_chapter_five() -> None:
    region = _overview_region_text(_CROSS_REF_FIXTURE)
    assert "乌鲁木齐" in region
    assert "1804.54" in region
    assert "第五章采购需求" in region
    assert "对应第五章" not in region
    assert region.strip().startswith("#")


def test_project_requirement_chapter_preferred_over_mid_sentence() -> None:
    region = _overview_region_text(_PROJECT_REQ_FIXTURE)
    assert "第四章 项目需求" in region[:40]
    assert "建设地点：南京市" in region
    assert "提交最后报价" not in region
    # 止于评审章，不吞全文
    assert "评审方法和评审标准" not in region

    proc = next(
        (r for r in collect_evidence_regions(_PROJECT_REQ_FIXTURE) if r["key"] == "procurement"),
        None,
    )
    assert proc is not None
    assert "第四章 项目需求" in proc["text"][:40]
    assert "建设地点：南京市" in proc["text"]
    assert "提交最后报价" not in proc["text"]


def test_procurement_region_prefers_bid_scope_over_notice_overview() -> None:
    """无采购需求章时，应用公告招标范围，而非须知「1.1 项目概况」套话。"""
    from app.domains.parse.procurement_scope import extract_procurement_scope

    proc = next(
        (
            r
            for r in collect_evidence_regions(_BID_SCOPE_VS_NOTICE_FIXTURE)
            if r["key"] == "procurement"
        ),
        None,
    )
    assert proc is not None
    assert "标准试验验证" in proc["text"]
    assert "招标投标法" not in proc["text"]
    assert proc["text"].lstrip().startswith("## 2")

    scope = extract_procurement_scope(_BID_SCOPE_VS_NOTICE_FIXTURE)
    titles = [str(i.get("title") or "") for i in (scope.get("items") or [])]
    blob = " ".join(
        f"{i.get('title') or ''} {i.get('detail') or ''}" for i in (scope.get("items") or [])
    )
    assert any("标准试验验证" in t for t in titles)
    assert "招标投标法" not in blob
    assert "见投标人须知前附表" not in blob
    assert not any(t.startswith("1.1") for t in titles)


def test_score_region_skips_cross_ref_to_chapter_six() -> None:
    region = _score_region_text(_CROSS_REF_FIXTURE)
    assert "详细评审标准" in region
    assert "监理服务总体方案" in region
    assert "见第六章" not in region
    start = pick_atx_start(_CROSS_REF_FIXTURE, _ATX_SCORE_RE)
    assert start is not None
    assert "第六章 评标程序" in _CROSS_REF_FIXTURE[start : start + 80]


def test_real_xj_md_regions_when_present() -> None:
    if not _XJ_MD.is_file():
        pytest.skip("无乌鲁木齐落盘样例")
    text = _XJ_MD.read_text(encoding="utf-8", errors="replace")
    region = _overview_region_text(text)
    assert "乌鲁木齐" in region or "1804" in region


@pytest.mark.skipif(not _JS_MD.is_file(), reason="无江苏落盘样例")
def test_real_jiangsu_md_hits_project_requirement_chapter() -> None:
    text = _JS_MD.read_text(encoding="utf-8", errors="replace")
    region = _overview_region_text(text)
    assert region.lstrip().startswith("## 第四章 项目需求")
    assert "检查对象" in region
    assert "付款方式" in region
    assert "提交最后报价" not in region
    proc = next(
        (r for r in collect_evidence_regions(text) if r["key"] == "procurement"),
        None,
    )
    assert proc is not None
    assert "第四章 项目需求" in proc["text"][:40]
    assert "提交最后报价" not in proc["text"]
