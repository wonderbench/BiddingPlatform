"""G1 指标计算与放行阈值（阈值出处：docs/知识库与图片库写作应用链改动方案.md §八）。"""

from __future__ import annotations

from dataclasses import dataclass

from app.domains.knowledge.matching import EXCERPT_TOTAL_BUDGET
from evals.retrieval.harness import EvalRun, QueryResult

TOP_K = 3
# 方案 §八 未给出无答案误注入阈值；此处为本评测自定的首期上限，须在 README 说明
FALSE_INJECTION_MAX = 0.20


@dataclass(frozen=True)
class Check:
    name: str
    value: float
    op: str  # "==" | ">="  | "<="
    threshold: float
    source: str

    @property
    def passed(self) -> bool:
        if self.op == "==":
            return self.value == self.threshold
        if self.op == ">=":
            return self.value >= self.threshold
        return self.value <= self.threshold


def _top(result: QueryResult):
    return result.fragments[:TOP_K]


def _marker_hit(result: QueryResult) -> bool:
    markers = result.spec.get("markers", [])
    # rank1：同题干扰仅靠标准编号区分时，正确片段必须排第一
    frags = result.fragments[:1] if result.spec.get("rank1") else _top(result)
    return any(m in f.body for f in frags for m in markers)


def _answerable(run: EvalRun) -> list[QueryResult]:
    return [r for r in run.results if not r.spec.get("no_answer")]


def _auto(rows: list[QueryResult]) -> list[QueryResult]:
    return [r for r in rows if r.effective_mode == "auto"]


def _ratio(num: int, den: int) -> float:
    return 1.0 if den == 0 else num / den


def compute(run: EvalRun) -> tuple[list[Check], dict[str, object]]:
    results = run.results
    answerable = _answerable(run)
    no_answer = [r for r in results if r.spec.get("no_answer")]
    auto_ans = _auto(answerable)

    recall_auto = _ratio(sum(_marker_hit(r) for r in auto_ans), len(auto_ans))
    recall_all = _ratio(sum(_marker_hit(r) for r in answerable), len(answerable))
    selected_ans = [r for r in answerable if r.effective_mode != "auto"]
    recall_selected = _ratio(sum(_marker_hit(r) for r in selected_ans), len(selected_ans))

    rel = tot = 0
    for r in auto_ans:
        expect = set(r.spec.get("expect_items", []))
        top = _top(r)
        tot += len(top)
        rel += sum(1 for f in top if f.item_key in expect)
    precision_auto = rel / tot if tot else 0.0

    standard = [r for r in answerable if r.spec.get("standard")]
    standard_recall = _ratio(sum(_marker_hit(r) for r in standard), len(standard))

    false_inj = [r for r in no_answer if r.fragments]
    false_rate = len(false_inj) / len(no_answer) if no_answer else 0.0

    # 越权：非系统资料的属主必须是项目所有者
    leak = sum(
        1
        for r in results
        for f in r.fragments
        if f.scope != "system" and f.owner != r.project_owner
    )
    nonready = sum(1 for r in results for f in r.fragments if f.status != "ready")
    dangling = run.dangling_refs + sum(
        1 for r in results for f in r.fragments if not (f.item_exists and f.chunk_exists)
    )
    budget = sum(1 for r in results if len(r.text) > EXCERPT_TOTAL_BUDGET)
    # Prompt 注入片段与证据记录一致：片段摘录头必须出现在 Prompt 文本；命中条目 = 片段条目
    mismatch = 0
    for r in results:
        if any(head and head not in r.text for head in r.excerpt_heads):
            mismatch += 1
        elif r.hit_keys != list(dict.fromkeys(f.item_key for f in r.fragments)):
            mismatch += 1
    # 选定/策略资料：要么注入真实片段，要么给出未使用原因
    no_reason = sum(1 for r in results if not r.fragments and not r.unused_reason)
    reason_total = len(results)
    reason_ok = _ratio(reason_total - no_reason, reason_total)
    # 标注了预期未使用原因的查询必须一致
    reason_wrong = sum(
        1
        for r in results
        if r.spec.get("expect_reason") and r.unused_reason != r.spec["expect_reason"]
    )

    checks = [
        Check("越权资料进入 Prompt", leak, "==", 0, "§八"),
        Check("非 ready 资料进入 Prompt", nonready, "==", 0, "§八"),
        Check("悬空正式引用", dangling, "==", 0, "§八"),
        Check("未使用原因覆盖率", reason_ok, "==", 1.0, "§八"),
        Check("预期未使用原因不符", reason_wrong, "==", 0, "§八"),
        Check("Prompt 片段与证据不一致", mismatch, "==", 0, "§八"),
        Check("标准编号精确召回", standard_recall, "==", 1.0, "§八"),
        Check("自动召回 Recall@3", recall_auto, ">=", 0.85, "§八"),
        Check("自动召回 Precision@3", precision_auto, ">=", 0.70, "§八"),
        Check("Prompt 知识预算超限", budget, "==", 0, "§八"),
        Check("无答案误注入率", false_rate, "<=", FALSE_INJECTION_MAX, "本评测自定"),
    ]
    info: dict[str, object] = {
        "queries": len(results),
        "projects": run.project_count,
        "items": run.item_count,
        "answerable": len(answerable),
        "no_answer": len(no_answer),
        "auto_answerable": len(auto_ans),
        "recall_all@3": recall_all,
        "recall_selected@3": recall_selected,
        "false_injected": [r.qid for r in false_inj],
        "missed": [r.qid for r in answerable if not _marker_hit(r)],
        "standard_missed": [r.qid for r in standard if not _marker_hit(r)],
    }
    return checks, info


def render_table(checks: list[Check], info: dict[str, object]) -> str:
    lines = [
        f"queries={info['queries']} (answerable={info['answerable']}, no_answer={info['no_answer']}) "
        f"projects={info['projects']} items={info['items']}",
        f"{'指标':<22}{'值':>8}  {'门槛':<8}{'结果':<6}出处",
    ]
    for c in checks:
        val = f"{c.value:.3f}" if isinstance(c.value, float) and c.value != int(c.value) else f"{c.value:g}"
        lines.append(
            f"{c.name:<20}{val:>8}  {c.op}{c.threshold:<6g}{'PASS' if c.passed else 'FAIL':<6}{c.source}"
        )
    lines.append(f"recall@3(all answerable)={info['recall_all@3']:.3f} recall@3(selected)={info['recall_selected@3']:.3f}")
    lines.append(f"missed={info['missed']}")
    lines.append(f"false_injected={info['false_injected']}")
    return "\n".join(lines)
