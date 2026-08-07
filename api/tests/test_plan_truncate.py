"""规划篇幅：默认不截断；仅异常超长安全兜底（零 LLM）。"""

from app.domains.plan.truncate import PLAN_SAFETY_LIMIT, truncate_plan_markdown


def test_truncate_under_limit_unchanged() -> None:
    text = "一、总体\n\n短文"
    out, truncated = truncate_plan_markdown(text)
    assert out == text
    assert truncated is False


def test_typical_plan_length_not_truncated() -> None:
    """原 8000 硬上限附近的稿不应再被砍。"""
    body = "# 方案\n\n" + ("甲" * 9000)
    out, truncated = truncate_plan_markdown(body)
    assert truncated is False
    assert out == body.strip()
    assert len(out) > 8000


def test_safety_truncate_at_paragraph_boundary() -> None:
    body = "一、总述\n\n" + ("甲" * 100) + "\n\n二、安排\n\n" + ("乙" * 9000)
    out, truncated = truncate_plan_markdown(body, limit=800)
    assert truncated is True
    assert "安全截断" in out
    assert len(out) <= 800 + 40
    assert PLAN_SAFETY_LIMIT == 50_000
    assert "一、总述" in out
