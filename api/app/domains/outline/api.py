"""方案目录 HTTP。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user, reject_integration_confirmation
from app.domains.auth.models import User
from app.domains.outline.schemas import (
    OutlineAiDiffRequest,
    OutlineAiExpandRequest,
    OutlineAiOptimizeRequest,
    OutlineConfirmRequest,
    OutlineConfirmResponse,
    OutlineDirectionApplyPreviewRequest,
    OutlineDirectionApplyPreviewResponse,
    OutlineDirectionListPublic,
    OutlineDirectionPreviewRequest,
    OutlineDirectionPublic,
    OutlineDirectionRegenerateRequest,
    OutlineDirectionUpdateRequest,
    OutlineGenerateRequest,
    OutlineGenerateResponse,
    OutlinePipelineRequest,
    OutlineReplaceRequest,
    OutlineTreePublic,
)
from app.domains.outline.service import OutlineService
from app.domains.knowledge.policy import KnowledgePolicyService
from app.domains.knowledge.schemas import OutlineNodeKnowledgePolicy

router = APIRouter(prefix="/projects", tags=["outline"])


@router.post("/{project_id}/outline/generate", response_model=ApiResponse[OutlineGenerateResponse])
def generate_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline", response_model=ApiResponse[OutlineTreePublic])
def get_outline(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).get_outline(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline", response_model=ApiResponse[OutlineTreePublic])
def put_outline(
    project_id: str,
    payload: OutlineReplaceRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    reject_integration_confirmation(user, payload.confirmed)
    data = OutlineService(db).replace_outline(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/confirm", response_model=ApiResponse[OutlineConfirmResponse])
def confirm_outline(
    project_id: str,
    payload: OutlineConfirmRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).confirm_outline(user, project_id, payload or OutlineConfirmRequest())
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline/directions", response_model=ApiResponse[OutlineDirectionListPublic])
def list_outline_directions(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).list_directions(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline/directions/{direction_id}", response_model=ApiResponse[OutlineDirectionPublic])
def update_outline_direction(
    project_id: str,
    direction_id: str,
    payload: OutlineDirectionUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).update_direction(user, project_id, direction_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{project_id}/outline/directions/{direction_id}", response_model=ApiResponse[OutlineDirectionListPublic])
def delete_outline_direction(
    project_id: str,
    direction_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).delete_direction(user, project_id, direction_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/directions/{direction_id}/regenerate", response_model=ApiResponse[OutlineGenerateResponse])
def regenerate_outline_direction(
    project_id: str,
    direction_id: str,
    payload: OutlineDirectionRegenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).regenerate_direction(user, project_id, direction_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/directions/{direction_id}/preview", response_model=ApiResponse[OutlineGenerateResponse])
def preview_outline_direction_chapter(
    project_id: str,
    direction_id: str,
    payload: OutlineDirectionPreviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).preview_direction_chapter(user, project_id, direction_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/directions/{direction_id}/apply-preview", response_model=ApiResponse[OutlineDirectionApplyPreviewResponse])
def apply_outline_direction_preview(
    project_id: str,
    direction_id: str,
    payload: OutlineDirectionApplyPreviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).apply_direction_preview(user, project_id, direction_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/pipeline", response_model=ApiResponse[OutlineGenerateResponse])
def generate_outline_pipeline(
    project_id: str,
    payload: OutlinePipelineRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate_pipeline(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/directions/generate", response_model=ApiResponse[OutlineGenerateResponse])
def generate_outline_directions(
    project_id: str,
    payload: OutlineGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).generate_directions(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/ai/expand", response_model=ApiResponse[OutlineGenerateResponse])
def outline_ai_expand(
    project_id: str,
    payload: OutlineAiExpandRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).ai_expand(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/ai/optimize", response_model=ApiResponse[OutlineGenerateResponse])
def outline_ai_optimize(
    project_id: str,
    payload: OutlineAiOptimizeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).ai_optimize(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/outline/ai/diff", response_model=ApiResponse[OutlineGenerateResponse])
def outline_ai_diff(
    project_id: str,
    payload: OutlineAiDiffRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = OutlineService(db).ai_diff(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/outline/nodes/{node_id}/knowledge-policy", response_model=ApiResponse[OutlineNodeKnowledgePolicy])
def get_outline_node_knowledge_policy(
    project_id: str,
    node_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgePolicyService(db).get_node_policy(user, project_id, node_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/outline/nodes/{node_id}/knowledge-policy", response_model=ApiResponse[OutlineNodeKnowledgePolicy])
def put_outline_node_knowledge_policy(
    project_id: str,
    node_id: str,
    payload: OutlineNodeKnowledgePolicy,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = KnowledgePolicyService(db).put_node_policy(user, project_id, node_id, payload)
    return success(data=data.model_dump(mode="json"))
