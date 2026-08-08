"""静态单价估算（内部计量，非计费）。单位：元 / 1M tokens。"""

from __future__ import annotations

# 默认按 DeepSeek 量级粗估；未知模型回落 default
_PRICE_CNY_PER_1M: dict[str, tuple[float, float]] = {
    # (prompt, completion)
    "deepseek-v4-flash": (0.15, 0.60),
    "deepseek-chat": (1.0, 2.0),
    "default": (1.0, 2.0),
}


def estimate_cost_cny(
    *,
    model: str | None,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    key = (model or "").strip().lower() or "default"
    prices = _PRICE_CNY_PER_1M.get(key) or _PRICE_CNY_PER_1M["default"]
    prompt_price, completion_price = prices
    return round(
        (max(0, prompt_tokens) / 1_000_000) * prompt_price
        + (max(0, completion_tokens) / 1_000_000) * completion_price,
        6,
    )


def tokens_per_sec(total_tokens: int, duration_ms: float | None) -> float | None:
    if not duration_ms or duration_ms <= 0:
        return None
    return round(total_tokens / (duration_ms / 1000.0), 2)
