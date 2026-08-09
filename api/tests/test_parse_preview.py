"""parse_preview 拼装（不实调 LLM / 不写库）。"""

from __future__ import annotations

from app.domains.parse.preview import build_parse_preview, classify_boq_module, classify_dark_module


def test_boq_absent_when_empty() -> None:
    m = classify_boq_module({"boq": "", "boq_items": []})
    assert m["status"] == "absent"
    assert "源文件" in (m.get("note") or "")


def test_dark_absent_by_default() -> None:
    m = classify_dark_module({"overview": {}})
    assert m["status"] == "absent"


def test_preview_progressive_overview_then_scores() -> None:
    structure = {
        "overview": {
            "summary": "# 项目概况\n\n建设地点乌鲁木齐。" + ("内容" * 20),
            "summary_source": "llm",
            "facts": {"location": "乌鲁木齐市", "duration": "12个月"},
            "tech_dir": [],
        },
        "scores": [],
        "veto": [],
        "boq_items": [],
        "quality": {"overview_extract": "llm"},
    }
    p1 = build_parse_preview(structure, stage="overview")
    assert p1["kind"] == "parse_preview"
    assert p1["modules"]["overview"]["status"] == "done"
    assert p1["modules"]["boq"]["status"] == "absent"
    assert p1["modules"]["dark"]["status"] == "absent"
    assert "overview_summary" in p1

    structure["scores"] = [
        {"name": "监理服务总体方案", "points": 20},
        {"name": "进度控制", "points": 10},
    ]
    structure["quality"]["score_extract"] = "llm"
    structure["overview"]["tech_dir"] = ["监理服务总体方案", "进度控制"]
    structure["quality"]["tech_dir_extract"] = "from_scores"
    p2 = build_parse_preview(structure, stage="scores")
    assert p2["modules"]["scores"]["status"] == "done"
    assert p2["modules"]["scores"]["count"] == 2
    assert p2["modules"]["tech_dir"]["status"] == "done"
    assert len(p2["scores"]) == 2


def test_preview_running_flag() -> None:
    structure = {
        "overview": {"summary": "", "tech_dir": []},
        "scores": [],
        "quality": {},
        "boq_items": [],
    }
    p = build_parse_preview(structure, stage="scores", running="scores")
    assert p["modules"]["scores"]["status"] == "running"
