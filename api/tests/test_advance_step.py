from app.domains.projects.enums import ProjectStep, advance_project_step


def test_advance_project_step_never_regresses() -> None:
    assert advance_project_step(ProjectStep.WRITE.value, ProjectStep.PLAN) == ProjectStep.WRITE.value
    assert advance_project_step(ProjectStep.PLAN.value, ProjectStep.OUTLINE) == ProjectStep.OUTLINE.value
    assert advance_project_step(ProjectStep.EXPORT.value, ProjectStep.EXPORT) == ProjectStep.EXPORT.value
