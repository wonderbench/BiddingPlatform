"""打印 G1 召回评测报告：uv run python -m evals.retrieval.report [-v]（任一门槛失败时退出码 1）。"""

from __future__ import annotations

import argparse
import sys

from evals.retrieval.harness import run_eval
from evals.retrieval.metrics import compute, render_table


def main() -> int:
    # Windows 控制台默认 cp1252/GBK，表格含中文时 print 会 UnicodeEncodeError
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="G1 离线召回评测报告")
    parser.add_argument("-v", "--verbose", action="store_true", help="逐查询列出注入的片段")
    args = parser.parse_args()

    run = run_eval()
    checks, info = compute(run)
    print(render_table(checks, info))
    if args.verbose:
        print()
        for r in run.results:
            frags = ", ".join(f"{f.item_key}" for f in r.fragments) or f"(未注入:{r.unused_reason})"
            print(f"{r.qid} [{r.effective_mode}] {r.project}/{r.node} -> {frags}")
    return 0 if all(c.passed for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
