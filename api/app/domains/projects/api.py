"""项目 HTTP 接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.knowledge.policy import KnowledgePolicyService
from app.domains.knowledge.schemas import ProjectKnowledgePolicy
from app.domains.projects.facts_service import ProjectFactService
from app.domains.projects.schemas import (
    ProjectCreateRequest,
    ProjectFactListPublic,
    ProjectFactPatchRequest,
    ProjectFactPublic,
    ProjectFactResolveRequest,
    ProjectPublic,
    ProjectRollbackResponse,
    ProjectSnapshotListPublic,
    ProjectSnapshotRestoreRequest,
    ProjectSnapshotRestoreResponse,
    ProjectUpdateRequest,
    WritingManifestPublic,
)
from app.domains.projects.service import ProjectService
from app.domains.projects.rollback import ProjectRollbackService
from app.domains.projects.snapshots import ProjectSnapshotService
from app.domains.projects.schemas import ProjectRollbackRequest
from app.domains.jobs.enums import JobType
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobListPublic, JobPublic
from app.domains.jobs.service import JobService
from app.domains.outline.constants import OUTLINE_MUTATING_JOB_TYPES
from app.domains.projects.access import assert_project_access
from app.domains.auth.integration_tokens import IntegrationTokenService
from app.domains.auth.schemas import (
    IntegrationTokenCreatePublic,
    IntegrationTokenCreateRequest,
    IntegrationTokenPublic,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ApiResponse[list[ProjectPublic]])
def list_projects(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = ProjectService(db).list_projects(user)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("", response_model=ApiResponse[ProjectPublic])
def create_project(
    payload: ProjectCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).create_project(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}", response_model=ApiResponse[ProjectPublic])
def get_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).get_project(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/writing-manifest", response_model=ApiResponse[WritingManifestPublic])
def get_writing_manifest(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).get_writing_manifest(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/integration-tokens", response_model=ApiResponse[list[IntegrationTokenPublic]])
def list_integration_tokens(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = IntegrationTokenService(db).list(user, project_id)
    return success(data=[item.model_dump(mode="json") for item in data])


@router.post("/{project_id}/integration-tokens", response_model=ApiResponse[IntegrationTokenCreatePublic])
def create_integration_token(
    project_id: str,
    payload: IntegrationTokenCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = IntegrationTokenService(db).create(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{project_id}/integration-tokens/{token_id}", response_model=ApiResponse[None])
def revoke_integration_token(
    project_id: str,
    token_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    IntegrationTokenService(db).revoke(user, project_id, token_id)
    return success(data=None)


@router.patch("/{project_id}", response_model=ApiResponse[ProjectPublic])
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectService(db).update_project(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{project_id}", response_model=ApiResponse[None])
def delete_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    ProjectService(db).delete_project(user, project_id)
    return success(data=None)


@router.post("/{project_id}/rollback", response_model=ApiResponse[ProjectRollbackResponse])
def rollback_project(
    project_id: str,
    payload: ProjectRollbackRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectRollbackService(db).rollback(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get(
    "/{project_id}/revision-snapshots",
    response_model=ApiResponse[ProjectSnapshotListPublic],
)
def list_revision_snapshots(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectSnapshotService(db).list_snapshots(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/revision-snapshots/{snapshot_id}/restore",
    response_model=ApiResponse[ProjectSnapshotRestoreResponse],
)
def restore_revision_snapshot(
    project_id: str,
    snapshot_id: str,
    payload: ProjectSnapshotRestoreRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    confirm = payload.confirm_unknown_lot if payload else False
    data = ProjectSnapshotService(db).restore(
        user, project_id, snapshot_id, confirm_unknown_lot=confirm
    )
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/jobs", response_model=ApiResponse[JobListPublic])
def list_project_jobs(
    project_id: str,
    active: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """列出项目 Job；默认仅进行中（pending/running），供刷新恢复。"""
    assert_project_access(db, user, project_id, write=False)
    types = [
        JobType.PARSE_MINERU.value,
        JobType.PARSE_MARKDOWN.value,
        JobType.EXTRACT_STRUCTURE.value,
        JobType.GEN_PLAN.value,
        *OUTLINE_MUTATING_JOB_TYPES,
        JobType.WRITE_CHAPTERS.value,
        JobType.REWRITE_CHAPTER.value,
    ]
    rows = JobRepository(db).list_active_for_project(project_id, types) if active else []
    # 属主或同项目只读：过滤非本人 Job 仍可见状态（viewer/admin 可看）
    items = [JobService.to_public(j).model_dump(mode="json") for j in rows]
    return success(data={"items": items})


@router.get("/{project_id}/jobs/{job_id}", response_model=ApiResponse[JobPublic])
def get_project_job(
    project_id: str,
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = JobService(db).get_project_job(user, project_id, job_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/knowledge-policy", response_model=ApiResponse[ProjectKnowledgePolicy])
def get_project_knowledge_policy(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgePolicyService(db).get_project_policy(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/knowledge-policy", response_model=ApiResponse[ProjectKnowledgePolicy])
def put_project_knowledge_policy(
    project_id: str,
    payload: ProjectKnowledgePolicy,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgePolicyService(db).put_project_policy(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/facts", response_model=ApiResponse[ProjectFactListPublic])
def list_project_facts(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectFactService(db).list_facts(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/facts/{fact_id}", response_model=ApiResponse[ProjectFactPublic])
def patch_project_fact(
    project_id: str,
    fact_id: str,
    payload: ProjectFactPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectFactService(db).patch_fact(user, project_id, fact_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/facts/{fact_id}/resolve", response_model=ApiResponse[ProjectFactPublic])
def resolve_project_fact(
    project_id: str,
    fact_id: str,
    payload: ProjectFactResolveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ProjectFactService(db).resolve_fact(user, project_id, fact_id, payload)
    return success(data=data.model_dump(mode="json"))
