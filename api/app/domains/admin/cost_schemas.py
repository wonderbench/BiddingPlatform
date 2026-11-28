"""成本基线 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class ModelPriceItem(BaseModel):
    model: str
    input_per_1m_cny: float | None = None
    output_per_1m_cny: float | None = None
    priced: bool
    # 已有用量但无单价的模型会出现在列表中，便于补价
    total_tokens: int = 0


class ModelPriceUpsertRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=128)
    input_per_1m_cny: float = Field(..., ge=0, le=1_000_000)
    output_per_1m_cny: float = Field(..., ge=0, le=1_000_000)


class ProjectBudgetRequest(BaseModel):
    # None 表示关闭预算提醒
    budget_cny: float | None = Field(default=None, gt=0, le=100_000_000)


class ProjectBudgetData(BaseModel):
    project_id: str
    budget_cny: float | None


class CostBreakdownItem(BaseModel):
    key: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    calls: int
    # None = 未定价
    est_cost_cny: float | None
    cost_status: str


class ProjectCostItem(BaseModel):
    project_id: str
    title: str | None
    owner_username: str | None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    calls: int
    est_cost_cny: float | None
    cost_status: str
    unpriced_tokens: int
    top_operation: str | None
    reached_export: bool
    budget_cny: float | None
    over_budget: bool
    by_operation: list[CostBreakdownItem]
    by_model: list[CostBreakdownItem]


class CostBaseline(BaseModel):
    median_cny: float | None
    p90_cny: float | None
    project_count: int
    excluded_unpriced_count: int


class CostReportData(BaseModel):
    from_ts: datetime | None
    to_ts: datetime | None
    baseline: CostBaseline
    projects: list[ProjectCostItem]
    unpriced_models: list[str]
