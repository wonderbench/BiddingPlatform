"""项目步骤与相关枚举。"""

from enum import StrEnum


class ProjectStep(StrEnum):
    DRAFT = "draft"
    EXTRACT = "extract"
    PLAN = "plan"
    OUTLINE = "outline"
    WRITE = "write"
    EXPORT = "export"


class EngineeringIndustry(StrEnum):
    """工程类别（中文值写入 DB / OpenAPI，与前端展示一致）。"""

    ROAD_CONSTRUCTION = "道路工程"
    ROAD_MAINTENANCE = "道路养护"
    MUNICIPAL_ENGINEERING = "市政工程"
    BRIDGE_TUNNEL = "桥梁隧道"
    BUILDING_CONSTRUCTION = "房建工程"
    SUPERVISION_TESTING = "监理检测"
    OTHER = "其他"


class FactStatus(StrEnum):
    """全局事实表状态：仅 confirmed 可注入 Prompt。"""

    EXTRACTED = "extracted"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CONFLICT = "conflict"


class FactScope(StrEnum):
    PROJECT = "project"
    LOT = "lot"


class SupervisionTestingSubtype(StrEnum):
    """监理检测子型；仅 biz_type=监理检测 时使用。"""

    SUPERVISION = "监理"
    TESTING = "检测"
    MONITORING = "监测"
    COMBINED = "组合"


# 历史泛词：不得自动迁为道路工程，须用户确认
_LEGACY_UNCONFIRMED_BIZ: frozenset[str] = frozenset({"工程"})
_LEGAL_INDUSTRY_VALUES: frozenset[str] = frozenset(i.value for i in EngineeringIndustry)


def industry_needs_confirmation(biz_type: str | None) -> bool:
    """读取侧：非法或历史待确认值视为未确认，不进入 Profile。"""
    raw = (biz_type or "").strip()
    if not raw:
        return True
    if raw in _LEGACY_UNCONFIRMED_BIZ:
        return True
    return raw not in _LEGAL_INDUSTRY_VALUES


_STEP_RANK: dict[str, int] = {
    ProjectStep.DRAFT.value: 0,
    ProjectStep.EXTRACT.value: 1,
    ProjectStep.PLAN.value: 2,
    ProjectStep.OUTLINE.value: 3,
    ProjectStep.WRITE.value: 4,
    ProjectStep.EXPORT.value: 5,
}


def advance_project_step(current: str | None, target: ProjectStep | str) -> str:
    """仅允许步骤前进或持平，禁止确认动作把项目打回更早阶段。"""
    target_value = target.value if isinstance(target, ProjectStep) else target
    cur_rank = _STEP_RANK.get(current or "", -1)
    tgt_rank = _STEP_RANK.get(target_value, -1)
    if tgt_rank < 0:
        return current or target_value
    if tgt_rank > cur_rank:
        return target_value
    return current or target_value


def regress_project_step(current: str | None, target: ProjectStep | str) -> str:
    """仅允许步骤回退；非法或非严格回退目标返回 current。"""
    target_value = target.value if isinstance(target, ProjectStep) else target
    cur_rank = _STEP_RANK.get(current or "", -1)
    tgt_rank = _STEP_RANK.get(target_value, -1)
    if tgt_rank < 0 or cur_rank < 0:
        return current or target_value
    if tgt_rank < cur_rank:
        return target_value
    return current or target_value


def step_rank(step: str | None) -> int:
    return _STEP_RANK.get(step or "", -1)