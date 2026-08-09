"""§12.1 行业概念矩阵（静态 Profile 检查用，不发起 LLM 调用）。

七类 × 概念组 + 监理检测三子型角色边界，覆盖「42 场景」精神而无需 42 次付费调用。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domains.projects.enums import EngineeringIndustry, SupervisionTestingSubtype


@dataclass(frozen=True)
class IndustryConceptCase:
    biz_type: str
    biz_subtype: str | None
    required_concept_groups: tuple[tuple[str, ...], ...]
    forbidden_concepts: tuple[str, ...]


# 每组内任一短语命中即可；组间全部命中才算通过（≥80% 组命中另在测试中断言）
# forbidden 取他行业「正向签名句」；不含本 Profile「不得套用…」否定句中的禁词复述
INDUSTRY_CONCEPT_CASES: tuple[IndustryConceptCase, ...] = (
    IndustryConceptCase(
        biz_type=EngineeringIndustry.ROAD_CONSTRUCTION.value,
        biz_subtype=None,
        required_concept_groups=(
            ("路基", "路面"),
            ("交通导改", "交通组织"),
            ("试验", "检验"),
            ("工序衔接", "分段实施"),
            ("交工", "交验", "分项"),
        ),
        forbidden_concepts=(
            "你是道路设施运营养护技术标专家",
            "你是房屋建筑工程技术标专家",
            "你是监理、检测或监测服务技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.ROAD_MAINTENANCE.value,
        biz_subtype=None,
        required_concept_groups=(
            ("巡查", "巡检"),
            ("病害",),
            ("保通", "交通保障"),
            ("应急",),
            ("工单", "台账"),
        ),
        forbidden_concepts=(
            "你是道路新建、改扩建与大中修技术标专家",
            "你是桥梁隧道工程技术标专家",
            "你是房屋建筑工程技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.MUNICIPAL_ENGINEERING.value,
        biz_subtype=None,
        required_concept_groups=(
            ("管线", "管网"),
            ("多专业",),
            ("开挖", "恢复"),
            ("交通导改", "环境"),
            ("分项验收", "竣工"),
        ),
        forbidden_concepts=(
            "你是道路设施运营养护技术标专家",
            "你是桥梁隧道工程技术标专家",
            "你是房屋建筑工程技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.BRIDGE_TUNNEL.value,
        biz_subtype=None,
        required_concept_groups=(
            ("桥梁", "隧道"),
            ("专项", "工法"),
            ("监控量测", "监测"),
            ("危大",),
            ("交工验收", "结构检测"),
        ),
        forbidden_concepts=(
            "你是道路设施运营养护技术标专家",
            "你是房屋建筑工程技术标专家",
            "你是市政基础设施技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.BUILDING_CONSTRUCTION.value,
        biz_subtype=None,
        required_concept_groups=(
            ("地基基础", "基础"),
            ("主体结构", "主体"),
            ("机电",),
            ("装饰装修", "装修"),
            ("隐蔽验收", "分部验收", "竣工验收"),
        ),
        forbidden_concepts=(
            "你是道路新建、改扩建与大中修技术标专家",
            "你是道路设施运营养护技术标专家",
            "你是桥梁隧道工程技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.SUPERVISION_TESTING.value,
        biz_subtype=None,
        required_concept_groups=(
            ("监理", "检测", "监测"),
            ("独立性",),
            ("记录可追溯", "异常闭环"),
            ("审查", "抽样", "布点"),
        ),
        forbidden_concepts=(
            "你是道路新建、改扩建与大中修技术标专家",
            "你是道路设施运营养护技术标专家",
            "你是房屋建筑工程技术标专家",
        ),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.OTHER.value,
        biz_subtype=None,
        required_concept_groups=(
            ("用户确认", "具体类别"),
            ("招文", "证据"),
            ("成果", "交付"),
            ("接口",),
            ("验收",),
        ),
        forbidden_concepts=(
            "你是道路新建、改扩建与大中修技术标专家",
            "你是道路设施运营养护技术标专家",
            "你是监理、检测或监测服务技术标专家",
        ),
    ),
)

# 监理检测子型：snippet 必含 / 禁含（跨子型正向污染）
SUBTYPE_CONCEPT_CASES: tuple[IndustryConceptCase, ...] = (
    IndustryConceptCase(
        biz_type=EngineeringIndustry.SUPERVISION_TESTING.value,
        biz_subtype=SupervisionTestingSubtype.SUPERVISION.value,
        required_concept_groups=(
            ("巡视旁站", "旁站"),
            ("报验", "审查"),
            ("不得替施工方", "不得替施工"),
        ),
        forbidden_concepts=("仪器检定校准", "测点布设", "阈值分级"),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.SUPERVISION_TESTING.value,
        biz_subtype=SupervisionTestingSubtype.TESTING.value,
        required_concept_groups=(
            ("取样",),
            ("仪器", "校准"),
            ("不得使用监理审批权", "监理审批"),
        ),
        forbidden_concepts=("巡视旁站", "测点布设", "阈值分级"),
    ),
    IndustryConceptCase(
        biz_type=EngineeringIndustry.SUPERVISION_TESTING.value,
        biz_subtype=SupervisionTestingSubtype.MONITORING.value,
        required_concept_groups=(
            ("测点", "布设"),
            ("预警",),
            ("不得把监测写成",),
        ),
        forbidden_concepts=("报验审批", "取样代表性", "仪器检定校准"),
    ),
)


def group_hit(text: str, group: tuple[str, ...]) -> bool:
    return any(token in text for token in group)


def concept_group_hit_ratio(text: str, groups: tuple[tuple[str, ...], ...]) -> float:
    if not groups:
        return 1.0
    hits = sum(1 for g in groups if group_hit(text, g))
    return hits / len(groups)
