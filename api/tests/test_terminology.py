"""C2：确定性术语扫描与空生产规则包。"""

from __future__ import annotations

from app.domains.chapters.terminology import (
    DEFAULT_TERMINOLOGY_PACK,
    TerminologyPack,
    TerminologyRule,
    scan_text,
)


def _pack() -> TerminologyPack:
    return TerminologyPack(
        pack_id="test",
        version="v1",
        rules=(
            TerminologyRule(
                rule_id="database",
                phrases=("数据库", "数据"),
                match_mode="exact",
                confidence="high",
                suggestion="改为工程资料表述",
                rationale="测试",
                applicable_profiles=("工程",),
                exemptions=(),
                source_reference="fixture",
            ),
            TerminologyRule(
                rule_id="sdk",
                phrases=("SDK",),
                match_mode="exact",
                confidence="high",
                suggestion="改为工程资料表述",
                rationale="测试",
                applicable_profiles=("工程",),
                exemptions=(),
                source_reference="fixture",
            ),
        ),
    )


def test_scan_text_uses_visible_markdown_boundaries_and_longest_match() -> None:
    text = "数据库\n| 列 | SDK |\n[接口说明](https://example.test/SDK) ![SDK](https://example.test/a.png) SDKx"
    findings = scan_text(text, _pack())
    assert [(item["rule_id"], item["matched_text"], item["line"]) for item in findings] == [
        ("database", "数据库", 1),
        ("sdk", "SDK", 2),
    ]
    assert findings[0]["start_offset"] == 0
    assert findings[0]["end_offset"] == 3


def test_default_pack_is_empty_until_c1_business_calibration() -> None:
    assert DEFAULT_TERMINOLOGY_PACK.rules == ()
    assert scan_text("数据库、SDK、Redis", DEFAULT_TERMINOLOGY_PACK) == []
