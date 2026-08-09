# Gate D 验收记录（AI 质量与性能）

> 日期：2026-08-08 · 对照报告 §708–718 / §7.6–7.7

## 范围落地

| 项 | 状态 | 说明 |
|---|---|---|
| Prompt registry | 有 | `integrations/llm/prompts`：`plan/outline/chapter.write/rewrite` + version/hash |
| 全评分骨架 | 有 | plan/outline/directions：`score_limit` 抬至全量，细则截断 |
| 提示注入围栏 | 有 | `fence_untrusted`；招文摘录 / 规划 / 知识库入 fence |
| httpx 连接复用 | 有 | `http_pool.get_http_client`；非流式 429/5xx 有限重试 |
| Job 级上下文 | 有 | `write_chapters` 一次 resolve + parse/plan 上下文 |
| 有界并发 | 部分 | `WRITE_PARALLELISM=2` 批处理；SQLite 同 Session 下 LLM 仍串行（避免写冲突） |
| 指标 | 有 | TTFT/duration/tokens_per_sec/est_cost_cny/prompt_key 写入 Job result |
| 评分覆盖率 | 有 | `compute_score_coverage` → outline/write Job result |
| eval set | 有 | `api/evals/test_gate_d_quality.py`（registry/fence/coverage/cost）；切片 F 扩展 `api/evals/prompt_governance/`（renderer / DTO 回放 / 行业概念矩阵；真模型脚本需 `RUN_LIVE=1`） |

## 命令

```bash
cd api && uv run pytest -q
cd api && uv run pytest -q evals/prompt_governance
# 可选真模型基线（不进 CI）：
# RUN_LIVE=1 uv run python -m evals.prompt_governance.run_live_baseline
```

## 合入后回归（已修）

| 项 | 说明 |
|---|---|
| `test_openai_compat_stream` | 须 mock `openai_compat.get_http_client`（非 `http_pool` 模块属性） |
| `test_gen_outline_job_persists_score_refs` | `scores_json` 入库为字符串，覆盖率计算前需 `json.loads` |

## 未纳入（刻意）

在线 Prompt 编辑后台、Prometheus、真并发双 Session 写库、全量 Playwright、真模型 CI 评测。

> 2026-08-08 复核：**MOSTLY CLOSED**。UsageLog 级 TTFT/成本/prompt version 已在 Gate E 接入；其余残留仍有效。
