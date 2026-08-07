# 规划流式可见性与 Step2 收尾 — 交接说明

分支：`feature/plan-stream-ux`（合入 master 后见 merge）  
日期：2026-08-07  
前置：`docs/项目规划Step2对齐小晓交接说明.md`（左右栏 + 流式落库初版）

## 问题根因（勘查结论）

1. **占位过晚**：`WritingPlan` 仅在 Worker 认领后才写入 → 排队阶段 `getPlan` 404/空，界面像死等。  
2. **落库过稀**：流式提交阈值约 400 字 / 1s → 首字出现过晚。  
3. **前端反馈弱**：固定 900ms 轮询且仅在有 `content_md` 时更新；无「排队中 / 输出中」态。

## 做了什么

### 流式可见性
- `PlanService.generate`：创建 Job **前** upsert 占位行，`meta.generating=true`，清空旧稿。  
- `handle_gen_plan`：首包立刻落库；其后约 **64 字 / 0.35s**；`meta` 用 merge，保留目录偏好。  
- `WritingPlanPage`：约 **400ms** 轮询 `getPlan`；Job 终态优先 `waitJobTerminalViaSse`，失败回退 `pollJobUntilDone`（与写章同构）。  
- 底栏 / 标题区展示 **排队中 / 输出中**；空稿生成时有占位提示。

### 进页自动开流
- 加载后若无规划正文且未在生成 → **自动触发一次** `generatePlan`。  
- 刷新时若仍 `generating` → 只跟预览到结束，**不重复建 Job**。

### 下一步前目录配置 Dialog（最小）
- 「下一步」先弹 Modal：风格（通用/简洁/专业）+ 层级 3–7。  
- `savePlan` 写入 `meta_json.catalog_style` / `catalog_level`，再 `confirmPlan` → outline。  
- 目录 Job prompt 读取上述偏好并拼入 user 提示（轻量消费，非独立配置 API）。

## 没做什么

- 浏览器直连 LLM **token SSE**（仍为 Worker→DB→轮询/Job SSE，与写章一致）。  
- 深化设计 §12「章节任务表」形态。  
- OpenAPI / orval 全量重生（前端交叉类型扩展 `PlanPublic` / `savePlan`）。  
- 目录风格码表后台可配、拆解/承诺等扩展档。  
- 为自动开流 / Dialog 新增专用 E2E（沿用现有 plan/outline 单测）。

## 运维

Worker **无热更**，合入后必须重启：

```bash
# 停旧 Worker 后
cd api && SQLITE_PATH="../data/sqlite/bid.db" FILES_ROOT="../data/files" \
  SECRET_KEY="dev-only-change-me-bidding-platform-32b" uv run python -m app.worker
```

API 若未开 `--reload`，需重启以加载 `PlanSaveRequest` 新字段。

## 验证

```bash
cd api && uv run pytest tests/test_plan_truncate.py tests/test_plan_outline.py tests/test_catalog_basis_context.py -q
```

手测：进 `/bids/:id/plan` → 空稿应自动开流并很快出现「排队中」再「输出中」与正文增量；完成后点下一步 → 配置 Dialog → 进目录。
