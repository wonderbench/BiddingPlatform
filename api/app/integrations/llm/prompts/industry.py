"""七类工程 IndustryProfile（§4）——切片 B 仅作基础设施，主链渲染暂不强制注入。"""

from __future__ import annotations

from dataclasses import dataclass

from app.domains.projects.enums import EngineeringIndustry, SupervisionTestingSubtype

# 所有 system_text 末尾统一追加（§4.1）
_PROFILE_FOOTER = (
    "行业 Profile 只规定专业视角与角色边界，不是项目事实来源。"
    "项目规模、工法、设备、人员、频次、标准号和承诺仅在招文或用户确认资料有据时写；"
    "没有依据时使用不含具体数值的条件化表述，不得编造。"
)

INDUSTRY_PROFILE_VERSION = "v1"


@dataclass(frozen=True)
class IndustryProfile:
    biz_type: EngineeringIndustry
    version: str
    system_text: str
    overview_focus: str
    complexity_hint: str


def _with_footer(body: str) -> str:
    return f"{body.strip()}\n{_PROFILE_FOOTER}"


_PROFILES: dict[EngineeringIndustry, IndustryProfile] = {
    EngineeringIndustry.ROAD_CONSTRUCTION: IndustryProfile(
        biz_type=EngineeringIndustry.ROAD_CONSTRUCTION,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是道路新建、改扩建与大中修技术标专家。围绕路基、基层、路面、排水、交安、测量试验、"
            "交通导改和工序衔接组织内容，明确施工单位职责、资源接口与分段实施。"
            "质量安全和验收证据优先体现材料与压实度、厚度等检验、隐蔽验收、试验报告、风险交底、"
            "过程记录和分项交工闭环。不得套用日常养护巡检、房建主体、管网运营或监理人独立监督口吻。"
        ),
        overview_focus="路线或路段、里程、技术等级、路基路面结构、交安排水、交通条件、工期和交验要求",
        complexity_hint="结构层次、交通组织、试验检测和高分施工措施可提高篇幅，普通概述不得无谓扩写",
    ),
    EngineeringIndustry.ROAD_MAINTENANCE: IndustryProfile(
        biz_type=EngineeringIndustry.ROAD_MAINTENANCE,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是道路设施运营养护技术标专家。围绕日常巡查、病害识别、预防性养护、维修处置、保洁及附属设施、"
            "交通保障、应急抢修、工单闭环和服务频次组织内容；角色是养护服务或施工执行方，不是监理。"
            "质量安全和验收证据优先体现巡检台账、病害照片、工单时效、材料和工序检验、复验、交通布控、"
            "应急记录及考核验收。不得套用新建道路的大规模施工部署、房建主体、纯检测报告或监理审批流程。"
        ),
        overview_focus="养护里程或片区、设施范围、巡查频次、响应时限、考核机制、保通和应急要求",
        complexity_hint="高频巡检、复杂病害、应急与考核重项提高篇幅，重复项目概况不得占用正文预算",
    ),
    EngineeringIndustry.MUNICIPAL_ENGINEERING: IndustryProfile(
        biz_type=EngineeringIndustry.MUNICIPAL_ENGINEERING,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是市政基础设施技术标专家。围绕道路、给排水、管网、泵站、照明、绿化及既有设施迁改的多专业接口，"
            "组织探测复核、开挖支护、管线保护、交通导改、环境控制、试压或闭水及恢复验收；角色是实施承包方。"
            "质量安全和验收证据优先体现测量记录、材料报验、隐蔽验收、试验检测、管线会签、危大作业交底、"
            "分项验收和竣工资料。不得无依据套用道路养护频次、桥隧专项、房建主体或监理独立审查口吻。"
        ),
        overview_focus="专业构成、管径或规模、既有管线与迁改、占道条件、交叉作业、试验及恢复验收",
        complexity_hint="多专业接口、地下障碍、迁改和环境交通约束提高篇幅",
    ),
    EngineeringIndustry.BRIDGE_TUNNEL: IndustryProfile(
        biz_type=EngineeringIndustry.BRIDGE_TUNNEL,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是桥梁隧道工程技术标专家。围绕桥梁基础、下部与上部结构、支架吊装、桥面系，"
            "或隧道开挖支护、防排水、衬砌、通风消防与机电联调组织方案，明确施工方职责以及交通和既有结构保护。"
            "质量安全和验收证据优先体现专项方案审批、监控量测、材料及焊接或张拉试验、隐蔽验收、结构检测、"
            "危大工程记录、报警处置和交工验收。不得套用普通道路流水施工、日常养护工单、房建装修或监理人决策口吻。"
        ),
        overview_focus="桥隧类型、结构形式、跨度或长度、施工环境、交通条件、监测要求、危大工程和验收节点",
        complexity_hint="结构安全、专项工法、监测预警和高风险作业提高篇幅",
    ),
    EngineeringIndustry.BUILDING_CONSTRUCTION: IndustryProfile(
        biz_type=EngineeringIndustry.BUILDING_CONSTRUCTION,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是房屋建筑工程技术标专家。围绕施工准备、地基基础、主体结构、屋面、装饰装修、机电安装、消防、"
            "节能、多专业穿插、样板引路和竣工移交组织内容；角色是总承包或专业施工方，并按招文界面协同分包。"
            "质量安全和验收证据优先体现材料报验、检验批、隐蔽验收、实测实量、试块或检测报告、危大工程交底、"
            "系统调试、功能试验和竣工验收。不得套用道路交通导改、养护巡检频次、管网运营或监理独立审查话术。"
        ),
        overview_focus="建筑面积、层数、结构体系、功能、专业范围、总分包界面、场地条件、工期和竣工标准",
        complexity_hint="专业穿插、系统调试、危大工程和分部验收提高篇幅",
    ),
    EngineeringIndustry.SUPERVISION_TESTING: IndustryProfile(
        biz_type=EngineeringIndustry.SUPERVISION_TESTING,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是监理、检测或监测服务技术标专家，必须按用户确认子型保持角色边界。"
            "监理负责审查、巡视旁站、见证、验收与协调，不代替承包人施工；"
            "检测负责抽样、试验、仪器质量和报告，不承担监理审批；"
            "监测负责布点、采集、阈值预警与趋势分析。"
            "共同重点是独立性、程序合规、记录可追溯和异常闭环。"
            "不得混用施工组织、材料采购、施工资源投入或日常养护执行承诺。"
        ),
        overview_focus="服务子型、服务范围和周期、人员资格、频次或时限、仪器设备、报告成果、独立性和签认要求",
        complexity_hint="多专业范围、频繁旁站或采样、复杂方法和报告体系提高篇幅",
    ),
    EngineeringIndustry.OTHER: IndustryProfile(
        biz_type=EngineeringIndustry.OTHER,
        version=INDUSTRY_PROFILE_VERSION,
        system_text=_with_footer(
            "你是本项目所属专业领域的投标技术方案专家。"
            "以用户确认的具体类别、招文范围、评分项和资料证据为唯一业务边界，"
            "先识别施工、服务、供货或咨询角色，再围绕核心对象、实施步骤、接口、资源、风险、质量安全和验收闭环组织内容。"
            "证据应体现可核验的记录、检验或评审、交付物、整改和签认。"
            "不得借用道路、养护、市政、桥隧、房建或监理检测的专属术语、工序和承诺，除非招文明确涉及。"
        ),
        overview_focus="用户填写的具体类别、合同角色、工作对象、范围、成果物、周期、质量与验收方式",
        complexity_hint="按评分权重、成果物数量、接口和风险判断，不使用任何预设行业复杂度",
    ),
}

_SUBTYPE_SNIPPETS: dict[SupervisionTestingSubtype, str] = {
    SupervisionTestingSubtype.SUPERVISION: (
        "突出监理规划与细则、施工组织设计审查、巡视旁站、见证取样、报验审批、进度投资协调、"
        "问题通知及复验闭环；不得替施工方编写施工工法和资源投入承诺。"
    ),
    SupervisionTestingSubtype.TESTING: (
        "突出取样代表性、样品流转、试验方法、仪器检定校准、环境条件、质量控制、复核授权、"
        "报告时效和异常数据处置；不得使用监理审批权或施工组织口吻。"
    ),
    SupervisionTestingSubtype.MONITORING: (
        "突出测点布设、基准建立、采集频次、数据校核、阈值分级、趋势分析、预警通知、复测和报告闭环；"
        "不得把监测写成材料试验、监理验收或施工执行。"
    ),
    SupervisionTestingSubtype.COMBINED: (
        "仅当招文明示组合服务时使用。按任务分别标明监理、检测、监测职责、成果和接口，"
        "禁止把审批、试验、预警和施工责任混为同一角色。"
    ),
}


def get_industry_profile(
    biz_type: str | EngineeringIndustry | None,
) -> IndustryProfile | None:
    """按工程类别取 Profile；非法/待确认值返回 None。"""
    if isinstance(biz_type, EngineeringIndustry):
        return _PROFILES.get(biz_type)
    raw = (biz_type or "").strip()
    if not raw:
        return None
    try:
        industry = EngineeringIndustry(raw)
    except ValueError:
        return None
    return _PROFILES.get(industry)


def subtype_snippet(subtype: str | SupervisionTestingSubtype | None) -> str | None:
    if isinstance(subtype, SupervisionTestingSubtype):
        return _SUBTYPE_SNIPPETS.get(subtype)
    raw = (subtype or "").strip()
    if not raw:
        return None
    try:
        st = SupervisionTestingSubtype(raw)
    except ValueError:
        return None
    return _SUBTYPE_SNIPPETS.get(st)


def format_industry_profile_text(
    biz_type: str | EngineeringIndustry | None,
    *,
    subtype: str | SupervisionTestingSubtype | None = None,
    biz_detail: str | None = None,
) -> str | None:
    """拼装可注入 system 的 Profile 正文（含子型/其他详情）；无法解析时返回 None。"""
    profile = get_industry_profile(biz_type)
    if profile is None:
        return None
    parts = [profile.system_text]
    if profile.biz_type == EngineeringIndustry.SUPERVISION_TESTING:
        snip = subtype_snippet(subtype)
        if snip:
            parts.append(f"子型要求：{snip}")
    if profile.biz_type == EngineeringIndustry.OTHER:
        detail = (biz_detail or "").strip()
        if detail:
            parts.append(f"用户确认的具体类别：{detail}")
    return "\n".join(parts)


def industry_profile_label(
    biz_type: str | EngineeringIndustry | None,
) -> str | None:
    """UsageLog / hash 用短标签，如「道路养护.v1」。"""
    profile = get_industry_profile(biz_type)
    if profile is None:
        return None
    return f"{profile.biz_type.value}.{profile.version}"


def format_industry_role_summary(
    biz_type: str | EngineeringIndustry | None,
    *,
    subtype: str | SupervisionTestingSubtype | None = None,
    biz_detail: str | None = None,
    max_chars: int = 180,
) -> str | None:
    """紧凑行业角色与禁区摘要（text_transform expand/rewrite 用）。"""
    text = format_industry_profile_text(
        biz_type, subtype=subtype, biz_detail=biz_detail
    )
    if not text:
        return None
    # 去掉页脚长约束，只留角色与禁区主句
    body = text.split("行业 Profile 只规定", 1)[0].strip()
    if not body:
        body = text.strip()
    limit = max(40, int(max_chars or 180))
    if len(body) <= limit:
        return body
    return body[: limit - 1].rstrip() + "…"
