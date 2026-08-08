# Gate E 验收记录（管理与个人页）

> 日期：2026-08-08 · 对照报告 §720–727 / §8.2 / §9

## Gate D 复核（实施前）

**结论：MOSTLY CLOSED**（不重开）。残留：eval 未进默认 `pytest`、plan 双源 prompt、真双 Session 并发、UsageLog 指标待本 Gate 接入、硬指标/编造率未测。

## 范围落地

| 项 | 状态 | 说明 |
|---|---|---|
| 账号恢复 | 有 | 重置口令、`token_version` 撤销会话、最后 admin 保护 |
| Job 运维 | 有 | `GET /admin/jobs` 列表/详情、queue_age、lease、取消/重试；Worker 心跳文件可读 |
| 调用可观测 | 有 | UsageLog 增 TTFT/duration/est_cost/prompt_key|version/retries；章节写入打点；用量列展示 |
| 系统健康面 | 有 | 观察面板展示 heartbeat + storage-integrity missing_count |
| 个人中心 | 有 | 工作摘要、最近登录、AI 提示条真实控制 `AiTipBanner`、改密换新令牌 |
| 质检整改 | 有 | `PATCH .../findings/{id}` open/resolved/ignored + review_note；报告弹窗可操作 |
| 企业组织主数据 | 未纳入 | 仍为每用户 JSON 原型；本期刻意后置 |
| 规则模板/签章多模态 | 未纳入 | 签章单独立项；规则编辑后置 |

## 迁移

`m29_gate_e_admin`：`users.token_version/last_login_at`、`usage_logs` 指标列、`audit_findings` 复核字段。

## 命令

```bash
cd api && uv run alembic upgrade head && uv run pytest -q
cd web && npx tsc -p tsconfig.app.json --noEmit && npm run check:api && npm run build
```

## 未纳入（刻意）

企业 workspace 主体与记录级资质表、审计 before/after 全覆盖、规则模板编辑器、签章多模态、余额/套餐。
