"""切片 B：Prompt registry / rendered hash / UsageLog 扩展最小测试。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.admin.logging import record_usage
from app.domains.admin.models import UsageLog
from app.domains.plan.context import outline_system_prompt
from app.integrations.llm.base import ChatMessage
from app.integrations.llm.prompts import (
    CURRENT,
    PromptVersionUnavailableError,
    get_prompt,
    list_prompt_keys,
    render_plan_generate,
)
from app.integrations.llm.prompts.base import compute_rendered_prompt_hash
from app.integrations.llm.prompts.outline import build_outline_system, render_outline_generate
from app.models import Base


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


def test_current_keys_resolve() -> None:
    assert CURRENT["plan.generate"] == "v6"
    assert CURRENT["outline.generate"] == "v2"
    assert CURRENT["outline.directions"] == "v2"
    assert CURRENT["outline.preview"] == "v2"
    assert CURRENT["outline.word_length"] == "v2"
    assert CURRENT["chapter.write"] == "v7"
    assert CURRENT["chapter.rewrite"] == "v6"
    assert CURRENT["chapter.write_assist"] == "v2"
    assert CURRENT["chapter.text_transform"] == "v3"
    assert CURRENT["chapter.image_keywords"] == "v2"
    assert CURRENT["knowledge.enrich"] == "v2"
    assert CURRENT["outline.ai_edit"] == "v2"
    assert CURRENT["parse.overview.extract"] == "v2"
    assert CURRENT["parse.score.extract"] == "v2"
    for key in list_prompt_keys():
        spec = get_prompt(key)
        assert spec.key == key
        assert spec.version == CURRENT[key]


def test_get_prompt_unknown_version_raises() -> None:
    with pytest.raises(PromptVersionUnavailableError) as exc:
        get_prompt("plan.generate", "v99")
    assert exc.value.prompt_key == "plan.generate"
    assert exc.value.prompt_version == "v99"
    with pytest.raises(PromptVersionUnavailableError):
        get_prompt("does.not.exist")


def test_rendered_hash_changes_when_message_changes() -> None:
    a = render_plan_generate(user_content="上下文 A", biz_type="道路工程")
    b = render_plan_generate(user_content="上下文 B", biz_type="道路工程")
    assert a.prompt_hash != b.prompt_hash
    assert len(a.prompt_hash) == 64
    # v6 默认压到 target_chars_max=2800 → ceil(2800×1.3)+256
    assert a.max_tokens == 3896
    assert a.temperature == 0.3
    assert a.version == "v6"
    # 任一字符变化即改变 hash
    messages_mut = list(a.messages)
    tweaked = (
        messages_mut[0],
        ChatMessage(role="user", content=messages_mut[1].content + "x"),
    )
    h2 = compute_rendered_prompt_hash(
        prompt_key=a.key,
        prompt_version=a.version,
        messages=tweaked,
        temperature=a.temperature,
        max_tokens=a.max_tokens,
    )
    assert h2 != a.prompt_hash


def test_outline_registry_v2_and_v1_helper() -> None:
    # v1 helper 仍可供回放；CURRENT 实发为 v2
    for mode in ("score", "tech_dir", "existing", "part", "other"):
        assert build_outline_system(mode, max_level=5) == outline_system_prompt(
            mode, max_level=5
        )
    rendered = render_outline_generate(
        catalog_basis="依据",
        directions="方向",
        plan_excerpt="规划",
        score_catalog="评分",
        hard_facts="事实",
        basis_mode="score",
        chapter_count=4,
        biz_type="市政工程",
    )
    assert rendered.key == "outline.generate"
    assert rendered.version == "v2"
    assert "node_key" in rendered.messages[0].content
    assert "市政基础设施" in rendered.messages[0].content


def test_record_usage_accepts_new_fields(db_session: Session) -> None:
    record_usage(
        db_session,
        user_id=None,
        username="tester",
        operation="gen_plan",
        status="succeeded",
        prompt_key="plan.generate",
        prompt_version="v4",
        rendered_prompt_hash="a" * 64,
        industry_profile="道路养护.v1",
        input_chars=1200,
        output_chars=800,
        requested_max_tokens=6000,
        finish_reason="stop",
        validation_status="not_required",
        context_truncated=False,
        reasoning_tokens=12,
    )
    db_session.commit()
    row = db_session.scalars(select(UsageLog).order_by(UsageLog.created_at.desc())).first()
    assert row is not None
    assert row.rendered_prompt_hash == "a" * 64
    assert row.industry_profile == "道路养护.v1"
    assert row.input_chars == 1200
    assert row.requested_max_tokens == 6000
    assert row.finish_reason == "stop"
    assert row.context_truncated is False
    assert row.reasoning_tokens == 12
