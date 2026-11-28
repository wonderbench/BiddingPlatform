"""成本基线服务：读 usage_logs + 单价表，生成项目成本报表。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.admin.cost_math import (
    Bucket,
    PriceTable,
    ProjectCost,
    aggregate_projects,
    baseline,
    normalize_model,
)
from app.domains.admin.cost_models import LlmModelPrice, ProjectCostBudget
from app.domains.admin.cost_schemas import (
    CostBaseline,
    CostBreakdownItem,
    CostReportData,
    ModelPriceItem,
    ModelPriceUpsertRequest,
    ProjectBudgetData,
    ProjectCostItem,
)
from app.domains.admin.models import UsageLog
from app.domains.auth.models import User
from app.domains.export.enums import ExportStatus
from app.domains.export.models import Export
from app.domains.projects.models import Project


def _breakdown(buckets: dict[str, Bucket]) -> list[CostBreakdownItem]:
    items = [
        CostBreakdownItem(
            key=k,
            prompt_tokens=b.prompt_tokens,
            completion_tokens=b.completion_tokens,
            total_tokens=b.total_tokens,
            calls=b.calls,
            est_cost_cny=b.display_cost,
            cost_status=b.cost_status,
        )
        for k, b in buckets.items()
    ]
    return sorted(items, key=lambda i: i.total_tokens, reverse=True)


class CostService:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- 单价 ----
    def price_table(self) -> PriceTable:
        rows = self._db.scalars(select(LlmModelPrice)).all()
        return {r.model: (r.input_per_1m_cny, r.output_per_1m_cny) for r in rows}

    def _seen_models(self) -> dict[str, int]:
        stmt = (
            select(UsageLog.model, func.coalesce(func.sum(UsageLog.total_tokens), 0))
            .where(UsageLog.model.is_not(None))
            .group_by(UsageLog.model)
        )
        seen: dict[str, int] = {}
        for model, tokens in self._db.execute(stmt).all():
            key = normalize_model(model)
            if key:
                seen[key] = seen.get(key, 0) + int(tokens or 0)
        return seen

    def list_prices(self) -> list[ModelPriceItem]:
        prices = self.price_table()
        seen = self._seen_models()
        items = [
            ModelPriceItem(
                model=m,
                input_per_1m_cny=p[0],
                output_per_1m_cny=p[1],
                priced=True,
                total_tokens=seen.get(m, 0),
            )
            for m, p in prices.items()
        ]
        items += [
            ModelPriceItem(model=m, priced=False, total_tokens=t)
            for m, t in seen.items()
            if m not in prices
        ]
        return sorted(items, key=lambda i: (i.priced, i.model))

    def upsert_price(self, payload: ModelPriceUpsertRequest) -> None:
        key = normalize_model(payload.model)
        if not key:
            raise AppError(message="模型标识不能为空", code=40020, http_status=400)
        row = self._db.get(LlmModelPrice, key)
        if row is None:
            self._db.add(
                LlmModelPrice(
                    model=key,
                    input_per_1m_cny=payload.input_per_1m_cny,
                    output_per_1m_cny=payload.output_per_1m_cny,
                )
            )
        else:
            row.input_per_1m_cny = payload.input_per_1m_cny
            row.output_per_1m_cny = payload.output_per_1m_cny
        self._db.commit()

    def delete_price(self, model: str) -> None:
        row = self._db.get(LlmModelPrice, normalize_model(model))
        if row is not None:
            self._db.delete(row)
            self._db.commit()

    # ---- 预算 ----
    def set_budget(self, project_id: str, budget_cny: float | None) -> ProjectBudgetData:
        if self._db.get(Project, project_id) is None:
            raise AppError(message="项目不存在", code=40400, http_status=404)
        row = self._db.get(ProjectCostBudget, project_id)
        if budget_cny is None:
            if row is not None:
                self._db.delete(row)
        elif row is None:
            self._db.add(ProjectCostBudget(project_id=project_id, budget_cny=budget_cny))
        else:
            row.budget_cny = budget_cny
        self._db.commit()
        return ProjectBudgetData(project_id=project_id, budget_cny=budget_cny)

    # ---- 报表 ----
    def _usage_rows(
        self,
        *,
        from_ts: datetime | None,
        to_ts: datetime | None,
        project_ids: set[str] | None = None,
    ) -> list[tuple[str, str, str | None, int, int, int]]:
        stmt = (
            select(
                UsageLog.project_id,
                UsageLog.operation,
                UsageLog.model,
                func.coalesce(func.sum(UsageLog.prompt_tokens), 0),
                func.coalesce(func.sum(UsageLog.completion_tokens), 0),
                func.count(UsageLog.id),
            )
            .where(UsageLog.project_id.is_not(None))
            .group_by(UsageLog.project_id, UsageLog.operation, UsageLog.model)
        )
        if from_ts is not None:
            stmt = stmt.where(UsageLog.created_at >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(UsageLog.created_at <= to_ts)
        if project_ids is not None:
            stmt = stmt.where(UsageLog.project_id.in_(project_ids))
        return [
            (str(pid), op, model, int(p or 0), int(c or 0), int(n or 0))
            for pid, op, model, p, c, n in self._db.execute(stmt).all()
        ]

    def _export_cohort(self, from_ts: datetime | None, to_ts: datetime | None) -> set[str]:
        """首次导出成功落在区间内的项目。"""
        first = func.min(Export.created_at)
        stmt = (
            select(Export.project_id)
            .where(Export.status == ExportStatus.SUCCEEDED.value)
            .group_by(Export.project_id)
        )
        if from_ts is not None:
            stmt = stmt.having(first >= from_ts)
        if to_ts is not None:
            stmt = stmt.having(first <= to_ts)
        return {str(r) for r in self._db.scalars(stmt).all()}

    def report(self, *, from_ts: datetime | None, to_ts: datetime | None) -> CostReportData:
        prices = self.price_table()
        in_range = aggregate_projects(self._usage_rows(from_ts=from_ts, to_ts=to_ts), prices)

        # 基线：区间内首次导出的项目，成本取其全周期用量（出一份标书的完整花费）
        cohort = self._export_cohort(from_ts, to_ts)
        cohort_costs = aggregate_projects(
            self._usage_rows(from_ts=None, to_ts=None, project_ids=cohort), prices
        )
        median, p90, counted, excluded = baseline(list(cohort_costs.values()))

        exported = {
            str(r)
            for r in self._db.scalars(
                select(Export.project_id)
                .where(Export.status == ExportStatus.SUCCEEDED.value)
                .distinct()
            ).all()
        }
        ids = list(in_range)
        meta = {
            p.id: (p.title, uname)
            for p, uname in self._db.execute(
                select(Project, User.username)
                .join(User, User.id == Project.user_id, isouter=True)
                .where(Project.id.in_(ids))
            ).all()
        } if ids else {}
        budgets = {
            b.project_id: b.budget_cny
            for b in self._db.scalars(
                select(ProjectCostBudget).where(ProjectCostBudget.project_id.in_(ids))
            ).all()
        } if ids else {}

        projects = [
            self._project_item(pid, cost, meta.get(pid), budgets.get(pid), pid in exported)
            for pid, cost in in_range.items()
        ]
        projects.sort(key=lambda p: (p.est_cost_cny is None, -(p.est_cost_cny or 0)))

        unpriced = sorted(m for m in self._seen_models() if m not in prices)
        return CostReportData(
            from_ts=from_ts,
            to_ts=to_ts,
            baseline=CostBaseline(
                median_cny=None if median is None else round(median, 6),
                p90_cny=None if p90 is None else round(p90, 6),
                project_count=counted,
                excluded_unpriced_count=excluded,
            ),
            projects=projects,
            unpriced_models=unpriced,
        )

    @staticmethod
    def _project_item(
        pid: str,
        cost: ProjectCost,
        meta: tuple[str, str | None] | None,
        budget: float | None,
        reached_export: bool,
    ) -> ProjectCostItem:
        top = max(cost.by_operation.items(), key=lambda kv: kv[1].total_tokens)[0] if cost.by_operation else None
        shown = cost.display_cost
        return ProjectCostItem(
            project_id=pid,
            title=meta[0] if meta else None,
            owner_username=meta[1] if meta else None,
            prompt_tokens=cost.prompt_tokens,
            completion_tokens=cost.completion_tokens,
            total_tokens=cost.total_tokens,
            calls=cost.calls,
            est_cost_cny=shown,
            cost_status=cost.cost_status,
            unpriced_tokens=cost.unpriced_tokens,
            top_operation=top,
            reached_export=reached_export,
            budget_cny=budget,
            over_budget=budget is not None and shown is not None and shown > budget,
            by_operation=_breakdown(cost.by_operation),
            by_model=_breakdown(cost.by_model),
        )
