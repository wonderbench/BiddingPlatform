"""编写方向结构校验（零 LLM）。"""

from __future__ import annotations

from app.domains.outline.direction_structure import direction_content_is_structured


def test_direction_content_structured_xiaoxiao_like() -> None:
    text = (
        "1. 项目概况与核心需求认知\n"
        "(1) 阐述对第一标段约 67.118km 养护范围的理解。\n"
        "(2) 分析合同期限与结算机制。\n"
        "2. 养护作业内容深度解析\n"
        "(1) 梳理路面坑洼填补工艺要点。\n"
        "(2) 明确井盖缺失 2 小时内补缺要求。\n"
        "3. 工程量清单关键工序响应\n"
        "(1) 针对道路工程分析铣刨工艺。\n"
        "(2) 针对排水工程阐述 HDPE 管更换。\n"
        "4. 资源配置与硬性指标响应\n"
        "(1) 响应人员年龄与社保要求。\n"
        "(2) 落实皮卡巡视车配备。\n"
    )
    assert direction_content_is_structured(text)


def test_direction_content_rejects_flat_paragraph() -> None:
    text = (
        "1. 项目指标：名称、编号、预算。2. 范围：道路桥梁排水。"
        "3. 硬约束：先申请后实施、2小时补缺。4. 养护逻辑：预防为主。"
    )
    assert not direction_content_is_structured(text)


def test_direction_content_rejects_theme_without_subpoints() -> None:
    text = "1. 概况\n2. 范围\n3. 约束\n4. 机制\n"
    assert not direction_content_is_structured(text)
