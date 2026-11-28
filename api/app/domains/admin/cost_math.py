"""成本计算纯函数：单价换算、分位数、按项目聚合。无 IO，便于单测。"""

from __future__ import annotations

from dataclasses import dataclass, field

# model(规范化) -> (input 元/1M, output 元/1M)
PriceTable = dict[str, tuple[float, float]]


def normalize_model(model: str | None) -> str:
    return (model or "").strip().lower()


def row_cost(
    prices: PriceTable, model: str | None, prompt_tokens: int, completion_tokens: int
) -> float | None:
    """单行成本；模型未定价返回 None（绝不猜价）。"""
    key = normalize_model(model)
    price = prices.get(key) if key else None
    if price is None:
        return None
    return (max(0, prompt_tokens) * price[0] + max(0, completion_tokens) * price[1]) / 1_000_000


def percentile(values: list[float], q: float) -> float | None:
    """线性插值分位数（q 取 0..1），空列表返回 None。"""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


@dataclass
class Bucket:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    cost_cny: float = 0.0
    unpriced_tokens: int = 0

    def add(self, prompt: int, completion: int, calls: int, cost: float | None) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.calls += calls
        if cost is None:
            self.unpriced_tokens += prompt + completion
        else:
            self.cost_cny += cost

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def cost_status(self) -> str:
        """priced 全部定价 / partial 部分未定价 / unpriced 全部未定价。"""
        if self.unpriced_tokens == 0:
            return "priced"
        return "unpriced" if self.unpriced_tokens >= self.total_tokens else "partial"

    @property
    def display_cost(self) -> float | None:
        """未定价返回 None，前端显示「未定价」。"""
        return None if self.cost_status == "unpriced" else round(self.cost_cny, 6)


@dataclass
class ProjectCost(Bucket):
    by_operation: dict[str, Bucket] = field(default_factory=dict)
    by_model: dict[str, Bucket] = field(default_factory=dict)


def aggregate_projects(
    rows: list[tuple[str, str, str | None, int, int, int]], prices: PriceTable
) -> dict[str, ProjectCost]:
    """rows: (project_id, operation, model, prompt, completion, calls)。"""
    out: dict[str, ProjectCost] = {}
    for project_id, operation, model, prompt, completion, calls in rows:
        cost = row_cost(prices, model, prompt, completion)
        proj = out.setdefault(project_id, ProjectCost())
        proj.add(prompt, completion, calls, cost)
        proj.by_operation.setdefault(operation, Bucket()).add(prompt, completion, calls, cost)
        proj.by_model.setdefault(normalize_model(model) or "(未知)", Bucket()).add(
            prompt, completion, calls, cost
        )
    return out


def baseline(costs: list[ProjectCost]) -> tuple[float | None, float | None, int, int]:
    """(中位数, P90, 计入项目数, 因未完全定价而剔除数)；仅完全定价的项目计入。"""
    full = [c.cost_cny for c in costs if c.cost_status == "priced"]
    return percentile(full, 0.5), percentile(full, 0.9), len(full), len(costs) - len(full)
