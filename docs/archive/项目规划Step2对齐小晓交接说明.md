# Step2 项目规划对齐小晓 — 交接说明

分支：`feature/plan-step2-align`（合入 master 后见 merge commit）  
日期：2026-08-07  
对照：小晓「生成项目规划」左右分栏 + 流式写稿；`docs/写标中心二三四步开发技术方案.md` §6

## 做了什么

### 刀 A · 布局
- `WritingPlanPage`：左栏只读 Step1（评分项 / 工程概况 / 工程量清单，可折叠）；右栏「项目规划」编辑区
- 底栏：回退｜生成/保存（或生成中文案）｜下一步

### 刀 C · 字数口径
- `plan/truncate.py`：约 **8000** 字，段落边界截断 + 收束句
- 生成结束与保存均走截断；`PlanPublic.truncated` / `generating` 来自 `meta_json`
- UI：`字数/8000`，截断时标「已截断」

### 刀 B · 流式落库 + 预览
- `handle_gen_plan` 改用 `chat_stream`，按阈值增量写入 `writing_plans.content_md`
- 前端生成中每 ~0.9s `getPlan` 刷新正文；底栏「项目规划生成中，请勿离开…」
- **非**浏览器直连 LLM SSE；与写章相同：Worker 流式 → DB → 前端轮询（最小可实现）

## 没做什么

- ~~进入页无稿自动开流~~ → 见 `docs/规划流式可见性与Step2收尾交接说明.md`
- ~~下一步前「目录风格/层级」配置 Dialog~~ → 同上
- OpenAPI / orval 全量重生（前端用交叉类型扩展 `PlanPublic`）
- `深化设计` §12「章节任务表」形态（与小晓长文规划不一致，刻意不跟）
- 真·token 级前端 SSE 管道（Job SSE + DB 轮询预览）

## 运维

Worker **无热更**，合入后需重启 `python -m app.worker` 才能吃到 `chat_stream` handlers。

## 验证

```bash
cd api && uv run pytest tests/test_plan_truncate.py tests/test_plan_outline.py -q
```

手测：黄埭项目进 `/plan` → 生成规划 → 左栏可展开评分/概况/清单，右栏逐步出字，完成后可保存并下一步。
