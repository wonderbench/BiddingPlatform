"""方案名称 / 类型启发式：标签优先、工程先于服务（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.structure import extract_structure_from_markdown


def test_title_from_project_name_label_not_first_chapter() -> None:
    md = """# **第一章投标邀请函**

苏州市相城区政府采购 招标文件

项目名称：黄埭镇道路养护服务项目
采购编号：XZ2024-001

# 第二章投标人须知
"""
    ov = extract_structure_from_markdown(md, "wrong.md")["overview"]
    assert ov["title"] == "黄埭镇道路养护服务项目"
    assert "**" not in ov["title"]
    assert "第一章" not in ov["title"]


def test_title_from_purchase_content_label() -> None:
    md = """# 第一章投标邀请函

采购内容：相城区黄埭镇道路养护服务
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert "道路养护" in ov["title"]
    assert "第一章" not in ov["title"]


def test_biz_engineering_before_service_label() -> None:
    md = """# 招标文件

项目名称：黄埭镇道路养护服务项目
采购类别：服务类

本项目为道路养护工程，含路面维修与桥梁养护。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["biz_type"] == "道路养护"
    assert ov["detected_biz_type"] == "道路养护"
    assert ov["detected_biz_subtype"] is None
    assert isinstance(ov["biz_confidence"], float)
    assert ov["biz_evidence"]


def test_biz_ignores_bare_supervision_in_exclusion_clause() -> None:
    md = """# 招标文件

项目名称：黄埭镇道路养护服务项目

3、为本采购项目提供整体设计、规范编制或者项目管理、监理、检测等服务的投标人，不得再参加本采购项目的其他采购活动。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["biz_type"] == "道路养护"
    assert ov["detected_biz_type"] == "道路养护"


def test_biz_supervision_from_title() -> None:
    md = """# 招标文件

项目名称：某某市政工程监理服务
采购类别：服务类
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["biz_type"] == "监理检测"
    assert ov["detected_biz_type"] == "监理检测"
    assert ov["detected_biz_subtype"] in {"监理", "检测", "监测", "组合"}
    assert ov["biz_confidence"] >= 0.8


def test_biz_generic_engineering_label_not_auto_road() -> None:
    md = """# 招标文件

项目名称：某某采购项目
采购类别：工程
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "其他"
    assert ov["biz_type"] == "其他"


def test_chapter_only_falls_back_to_source_name() -> None:
    md = """# **第一章投标邀请函**

正文无项目名称字段。
"""
    ov = extract_structure_from_markdown(md, "黄埭道路养护招标.md")["overview"]
    assert "第一章" not in ov["title"]
    assert "黄埭道路养护招标" in ov["title"]
