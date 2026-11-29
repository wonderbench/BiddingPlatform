"""G1 离线召回评测放行门槛（docs/知识库与图片库写作应用链改动方案.md §八）。

全离线：真实入库路径 + 真实策略/检索器，无 LLM、无 MinerU、无网络。
"""

from __future__ import annotations

import pytest

from evals.retrieval.harness import FIXTURE_DIR, EvalRun, load_corpus, run_eval
from evals.retrieval.metrics import Check, compute, render_table


@pytest.fixture(scope="module")
def evaluated() -> tuple[EvalRun, list[Check], dict]:
    run = run_eval()
    checks, info = compute(run)
    return run, checks, info


def test_sample_set_size_and_coverage() -> None:
    corpus = load_corpus()
    queries = corpus["queries"]
    assert len(corpus["projects"]) >= 5
    assert len(queries) >= 30
    tags = {t for q in queries for t in q.get("tags", [])} | {
        t for i in corpus["items"] for t in i.get("tags", [])
    }
    for required in (
        "long_doc",
        "untitled",
        "same_title",
        "cross_user",
        "stale",
        "deleted",
        "non_ready",
        "system",
        "node_selected",
        "node_none",
        "project_none",
    ):
        assert required in tags, f"样本集缺少场景标签：{required}"
    assert any(q.get("no_answer") for q in queries)
    # 标注自检：答案标记必须真实出现在预期资料原文中，避免标注漂移
    docs = {i["key"]: (FIXTURE_DIR / "docs" / i["file"]).read_text(encoding="utf-8") for i in corpus["items"]}
    for q in queries:
        if q.get("no_answer"):
            continue
        assert any(m in docs[k] for k in q["expect_items"] for m in q["markers"]), q["id"]


def test_hard_safety_counters_detect_violations() -> None:
    """度量自检：人为构造越权/非 ready/悬空/超预算结果，计数器必须非零。"""
    from evals.retrieval.harness import FragmentFact, QueryResult

    bad = FragmentFact("x", "bob", "user", "processing", True, False, "正文")
    result = QueryResult(
        qid="bad", project="p", project_owner="alice", node="n",
        spec={"no_answer": True}, effective_mode="auto", text="x" * 5000,
        unused_reason=None, hit_keys=["x"], fragments=[bad], excerpt_heads=["正文"],
    )
    checks, _ = compute(EvalRun(results=[result], dangling_refs=1))
    failed = {c.name for c in checks if not c.passed}
    assert {
        "越权资料进入 Prompt",
        "非 ready 资料进入 Prompt",
        "悬空正式引用",
        "Prompt 知识预算超限",
        "Prompt 片段与证据不一致",
    } <= failed


_CHECK_NAMES = [
    "越权资料进入 Prompt",
    "非 ready 资料进入 Prompt",
    "悬空正式引用",
    "未使用原因覆盖率",
    "预期未使用原因不符",
    "Prompt 片段与证据不一致",
    "标准编号精确召回",
    "自动召回 Recall@3",
    "自动召回 Precision@3",
    "Prompt 知识预算超限",
    "无答案误注入率",
]


@pytest.mark.parametrize("name", _CHECK_NAMES)
def test_release_gate(evaluated, name: str) -> None:
    _run, checks, info = evaluated
    check = next(c for c in checks if c.name == name)
    assert check.passed, f"{name}: {check.value} 应 {check.op} {check.threshold}\n{render_table(checks, info)}"
