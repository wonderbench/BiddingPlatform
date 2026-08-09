#!/usr/bin/env python3
"""可选真模型基线脚本（切片 F Layer 3）——不进默认 pytest / CI。

用法：
  cd api
  RUN_LIVE=1 uv run python -m evals.prompt_governance.run_live_baseline

环境：
  - RUN_LIVE=1：显式开启（缺省仅打印说明并 exit 0）
  - 系统级 LLM Key 已在管理端配置，或本地开发环境可解析到兼容客户端
  - 优先 deepseek-v4-flash；禁止在默认 pytest 中调用

本脚本保持最小：不批量耗额度。未设置 RUN_LIVE 时安全退出。
"""

from __future__ import annotations

import os
import sys


def main() -> int:
    if os.environ.get("RUN_LIVE", "").strip() not in {"1", "true", "TRUE", "yes", "YES"}:
        print(
            "run_live_baseline: skipped. "
            "Set RUN_LIVE=1 to enable optional live baseline "
            "(prefers deepseek-v4-flash; not part of default CI)."
        )
        return 0

    # 真机基线入口：后续可按 fixture 抽样调用；此处仅声明意图，避免误耗额度。
    print(
        "run_live_baseline: RUN_LIVE=1 detected. "
        "Live sampling is intentionally stubbed in Slice F; "
        "wire a small deepseek-v4-flash fixture set when calibrating budgets."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
