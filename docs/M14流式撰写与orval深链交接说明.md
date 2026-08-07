# M14 流式撰写与 orval / 质检深链交接说明

> 分支：`feature/m14-orval-stream-audit-link`  
> 切片：B（orval）`ab3c28a` → A（流式）`1971eb5` → C（深链，本切片）  
> 日期：2026-08-07

---

## 1. 已完成

### Slice B — orval types-only
- `contracts/openapi.json` 注入 Public DTO（`app.core.openapi_dto`）
- `web`：`npm run gen:api` / `npm run check:api`；产物 `web/src/api/generated/`
- fetcher 仍用手写 `apiRequest` / `apiMultipart`，不替换 orval client

### Slice A — Worker 流式落库 + 写标页增量轮询
- 章节生成 Job：流式过程按 **≥500 字或 ≥1s** 增量 `commit` `content_md`（状态保持 `generating`）
- 写标页对进行中章节约 **1.5s** 轮询列表，展示增量正文
- 失败时保留已流式写入的局部正文

### Slice C — 写标 ↔ 质检深链
- 迁移 `m14_audit_source_link`（head：`m13b_knowledge_refs`）
  - `audit_projects.source_project_id` → `projects.id`（ON DELETE SET NULL）
  - `audit_findings.chapter_title`
- `POST /audit/projects/from-writing/{project_id}`
  - viewer → **40313**；worker 仅本人写标项目（`assert_project_access(..., write=False)`）
  - 招文：**文本引用** `tender_text_path = ParseResult.markdown_path`（不复制文件）
  - 投标：组装目录+章节为 `audit/{user}/{audit_id}/bid_from_writing.md`，同时写入 `bid_path` / `bid_text_path`
  - 默认 `check_types=["content"]`，状态 `parsing`，入队 `audit_extract_framework`
- 导出页「发起质检」→ 创建后跳转 `/audit?id={auditId}`
- 质检页：深链自动选中；有 `source_project_id` 时显示「来源标书 / 回到写标」；finding 可选展示 `chapter_title`

---

## 2. 未做 / 明确不做

| 项 | 状态 |
|---|---|
| orval 生成完整 HTTP client | **不做**（仅 types） |
| 质检侧实时 SSE 推送 finding | **未做**（Job + 轮询） |
| 签章多模态质检 | **占位** |
| 删除质检时复制招文 MD | **不做**（引用路径；删除质检不 unlink 写标 MD） |
| WritingWritePage 粘性区「去质检」入口 | **未做**（导出页足够） |

---

## 3. 契约与类型生成

```bash
cd api && uv run python scripts/export_openapi.py
cd web && npm run gen:api
cd api && uv run pytest tests/test_openapi_snapshot.py -q
cd web && npm run check:api
```

手写 `web/src/api/client.ts` 在生成类型之上做 UI 收窄（如 audit `status` 联合类型）。新增 Public 字段后务必重跑上述流程。

---

## 4. 运维要点

### 流式撰写
- Worker 必须在跑，否则章节 Job 不消费、前端只能看到排队态
- 增量落库：`STREAM_COMMIT_MIN_CHARS=500`、`STREAM_COMMIT_MIN_SEC=1`
- 前端轮询间隔约 1.5s；终态仍走 `pollJobUntilDone`

### 深链质检
- 升库：`cd api && uv run alembic upgrade head`（含 `m14_audit_source_link`）
- 前置：写标项目已有磁盘上的 `markdown_path`，且至少一章非空 `content_md`
- 招文路径是**引用**：写标侧改 MD / 删文件会影响已关联质检的读标文本
- 删除质检项目时**不会**删除被引用的写标 Markdown

---

## 5. 验证

```bash
cd api && uv run pytest tests/test_audit*.py tests/test_openapi_snapshot.py -q
cd api && uv run pytest -q --tb=line
cd web && npm run build && npm run check:api
```

---

## 6. 修订记录

| 日期 | 说明 |
|---|---|
| 2026-08-07 | M14 B+A+C 交接初稿 |
