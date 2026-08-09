"""多区域证据包与规则硬事实（无付费 API）。

本机 data/ 样例存在时做黄金核对；CI 无文件则 skip。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.evidence_pack import bootstrap_facts_from_text, collect_evidence_regions
from app.domains.parse.structure import extract_structure_from_markdown

_SAMPLE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "files"
    / "projects"
    / "597f9155-11cd-4be9-8252-1369796c358f"
    / "parse_mineru_d1665b1b.md"
)


@pytest.mark.skipif(not _SAMPLE.is_file(), reason="无本机监理样例 MD")
def test_sample_evidence_pack_hard_facts() -> None:
    text = _SAMPLE.read_text(encoding="utf-8")
    keys = {r["key"] for r in collect_evidence_regions(text)}
    assert "procurement" in keys
    assert "cover" in keys
    facts = bootstrap_facts_from_text(text)
    assert facts["project_no"] == "SJX-2026-677"
    assert facts["purchaser"] and "监测中心" in facts["purchaser"]
    assert facts["budget"] and "444600" in facts["budget"]
    assert facts["budget"].endswith("元") or "万元" in facts["budget"]
    assert facts["location"] and "乌鲁木齐" in facts["location"]
    assert facts["duration"] and "12" in facts["duration"]


@pytest.mark.skipif(not _SAMPLE.is_file(), reason="无本机监理样例 MD")
def test_supervision_subtype_not_combo_from_buyer_name() -> None:
    """采购人含「监测」不得把监理服务升为组合。"""
    ov = extract_structure_from_markdown(_SAMPLE.read_text(encoding="utf-8"))["overview"]
    assert ov["detected_biz_type"] == "监理检测"
    assert ov["detected_biz_subtype"] == "监理"
