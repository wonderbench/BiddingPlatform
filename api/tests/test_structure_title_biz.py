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


def test_biz_inspection_service_not_road_from_purchaser_highway() -> None:
    """第三方监督检查：归监理检测/检测；采购人「公路事业发展中心」不得判道路工程。"""
    md = """# 竞争性磋商文件

项目名称：2026年江苏省普通国省道基础设施安全第三方监督检查项目
项目编号：JSJT20260199FW

采购人：江苏省交通运输厅公路事业发展中心

1.4 采购需求：本项目为监督检查服务，对全省开展两轮安全监督检查。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "监理检测"
    assert ov["detected_biz_subtype"] == "检测"
    assert ov["biz_type"] == "监理检测"
    assert ov["biz_confidence"] >= 0.82


def test_biz_road_still_from_real_road_object() -> None:
    md = """# 招标文件

项目名称：某市新建道路工程
采购人：某市公路事业发展中心

建设内容：公路路基、路面及交通安全设施施工。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_road_not_bridge_when_body_mentions_bridge() -> None:
    """道路主标题 + 正文顺带桥梁，不得抢成桥隧。"""
    md = """# 招标文件

项目名称：某市新建道路工程

建设内容：道路路基路面施工，沿线含若干中小桥梁接续。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_bridge_from_daqiao_in_title() -> None:
    md = """# 招标文件

项目名称：某某长江大桥加固工程

建设内容：主桥加固与附属设施维修。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "桥梁隧道"


def test_biz_road_not_municipal_from_bare_drainage() -> None:
    """道路标正文顺带「排水」不得判市政。"""
    md = """# 招标文件

项目名称：某市新建道路工程

建设内容：道路工程，含雨水排水与人行道铺装。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_guoshengdao_is_road() -> None:
    md = """# 招标文件

项目名称：某市国省道改建工程

建设内容：国省道路基路面拓宽改造。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_road_not_building_from_bare_jianzhu() -> None:
    """道路标造价用语「建筑安装费」不得判房建。"""
    md = """# 招标文件

项目名称：某市新建道路工程

建设内容：道路施工。工程建筑安装费按实结算。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_title_monitoring_service_not_bridge() -> None:
    md = """# 招标文件

项目名称：某桥桥梁健康监测服务项目

建设内容：对桥梁结构实施健康监测服务。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "监理检测"
    assert ov["detected_biz_subtype"] == "监测"


def test_biz_title_testing_service_not_road() -> None:
    md = """# 招标文件

项目名称：公路工程试验检测服务项目

建设内容：对公路工程材料与实体进行试验检测。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "监理检测"
    assert ov["detected_biz_subtype"] == "检测"


def test_biz_road_greening_not_municipal_from_bare_lvhua() -> None:
    """道路绿化提升：裸「绿化」不抢市政。"""
    md = """# 招标文件

项目名称：某市道路绿化提升工程

建设内容：道路沿线绿化提升与补植。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "道路工程"


def test_biz_municipal_from_strong_keywords() -> None:
    md = """# 招标文件

项目名称：某市市政给排水管网改造工程

建设内容：污水管网与综合管廊施工。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "市政工程"


def test_biz_building_from_strong_keywords() -> None:
    md = """# 招标文件

项目名称：某校教学楼建筑工程

建设内容：房屋建筑主体结构施工。
"""
    ov = extract_structure_from_markdown(md)["overview"]
    assert ov["detected_biz_type"] == "房建工程"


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
