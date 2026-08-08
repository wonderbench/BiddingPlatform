"""项目步骤与相关枚举。"""

from enum import StrEnum


class ProjectStep(StrEnum):
    DRAFT = "draft"
    EXTRACT = "extract"
    PLAN = "plan"
    OUTLINE = "outline"
    WRITE = "write"
    EXPORT = "export"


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