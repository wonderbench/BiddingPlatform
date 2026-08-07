"""规划篇幅截断（零 LLM）。"""

from app.domains.plan.truncate import PLAN_CHAR_LIMIT, truncate_plan_markdown


def test_truncate_under_limit_unchanged() -> None:
    text = "一、总体\n\n短文"
    out, truncated = truncate_plan_markdown(text)
    assert out == text
    assert truncated is False


def test_truncate_at_paragraph_boundary() -> None:
    body = "一、总述\n\n" + ("甲" * 100) + "\n\n二、安排\n\n" + ("乙" * 9000)
    out, truncated = truncate_plan_markdown(body, limit=800)
    assert truncated is True
    assert "篇幅已达上限" in out
    assert len(out) <= 800 + 20  # 收束句可能略超硬切后补回，以含收束为准
    assert PLAN_CHAR_LIMIT == 8000
    # 应尽量保留前面完整小节
    assert "一、总述" in out
