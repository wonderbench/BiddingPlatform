"""成本基线 HTTP 接口：读 admin/viewer，写 admin。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.admin.cost_schemas import (
    CostReportData,
    ModelPriceItem,
    ModelPriceUpsertRequest,
    ProjectBudgetData,
    ProjectBudgetRequest,
)
from app.domains.admin.cost_service import CostService
from app.domains.auth.deps import require_roles
from app.domains.auth.models import User

router = APIRouter(prefix="/admin/cost", tags=["admin-cost"])

_admin_or_viewer = require_roles("admin", "viewer")
_admin_only = require_roles("admin")


@router.get("/report", response_model=ApiResponse[CostReportData])
def cost_report(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
) -> dict:
    return success(data=CostService(db).report(from_ts=from_, to_ts=to).model_dump(mode="json"))


@router.get("/prices", response_model=ApiResponse[list[ModelPriceItem]])
def list_prices(
    _user: User = Depends(_admin_or_viewer),
    db: Session = Depends(get_db),
) -> dict:
    items = CostService(db).list_prices()
    return success(data=[i.model_dump(mode="json") for i in items])


@router.put("/prices", response_model=ApiResponse[list[ModelPriceItem]])
def upsert_price(
    payload: ModelPriceUpsertRequest,
    _user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    svc = CostService(db)
    svc.upsert_price(payload)
    return success(data=[i.model_dump(mode="json") for i in svc.list_prices()])


@router.delete("/prices", response_model=ApiResponse[list[ModelPriceItem]])
def delete_price(
    model: str = Query(..., min_length=1, max_length=128),
    _user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    svc = CostService(db)
    svc.delete_price(model)
    return success(data=[i.model_dump(mode="json") for i in svc.list_prices()])


@router.put("/budgets/{project_id}", response_model=ApiResponse[ProjectBudgetData])
def set_budget(
    project_id: str,
    payload: ProjectBudgetRequest,
    _user: User = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict:
    data = CostService(db).set_budget(project_id, payload.budget_cny)
    return success(data=data.model_dump(mode="json"))
