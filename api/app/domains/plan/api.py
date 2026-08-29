"""写作规划 HTTP。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user, reject_integration_confirmation
from app.domains.auth.models import User
from app.domains.plan.schemas import (
    PlanConfirmRequest,
    PlanGenerateRequest,
    PlanGenerateResponse,
    PlanPublic,
    PlanSaveRequest,
)
from app.domains.plan.service import PlanService

router = APIRouter(prefix="/projects", tags=["plan"])


@router.post("/{project_id}/plan/generate", response_model=ApiResponse[PlanGenerateResponse])
def generate_plan(
    project_id: str,
    payload: PlanGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = PlanService(db).generate(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/plan", response_model=ApiResponse[PlanPublic])
def get_plan(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = PlanService(db).get_plan(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.put("/{project_id}/plan", response_model=ApiResponse[PlanPublic])
def put_plan(
    project_id: str,
    payload: PlanSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    reject_integration_confirmation(user, payload.confirmed)
    data = PlanService(db).save_plan(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/plan", response_model=ApiResponse[PlanPublic])
def patch_plan(
    project_id: str,
    payload: PlanSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    reject_integration_confirmation(user, payload.confirmed)
    data = PlanService(db).save_plan(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/plan/confirm", response_model=ApiResponse[PlanPublic])
def confirm_plan(
    project_id: str,
    payload: PlanConfirmRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = PlanService(db).confirm_plan(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))
