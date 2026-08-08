"""导出选项解析。"""

from __future__ import annotations

from app.domains.export.options import options_from_payload, resolve_export_options
from app.domains.export.schemas import ExportOptions, ExportStartRequest


def test_resolve_forces_blind_when_profile_blind() -> None:
    opts = resolve_export_options(
        ExportStartRequest(
            blind_mode=False,
            options=ExportOptions(profile="blind", blind_mode=False, header_text="公司页眉"),
        )
    )
    assert opts.blind_mode is True
    assert opts.profile == "blind"
    assert opts.header_text is None


def test_options_from_payload_resolves_inconsistent_blind_flags() -> None:
    # Worker 侧：options 写了 profile=blind 但 blind_mode=false 时仍应按暗标处理
    opts = options_from_payload(
        {
            "blind_mode": False,
            "options": {
                "profile": "blind",
                "blind_mode": False,
                "font_cn": "黑体",
                "header_text": "应清除",
            },
        }
    )
    assert opts.blind_mode is True
    assert opts.profile == "blind"
    assert opts.font_cn == "宋体"
    assert opts.header_text is None


def test_options_from_payload_top_level_blind_mode() -> None:
    opts = options_from_payload({"blind_mode": True})
    assert opts.blind_mode is True
    assert opts.profile == "blind"
