# 审核 LLM 化交接说明

> 分支：`feature/audit-llm` → 合入 `master`  
> 提交：`5b82247`  
> 日期：2026-08-07  
> 依据：`docs/标书审核独立质检开发技术方案.md` Phase B/C 最小切片

---

## 1. 做了什么

| 能力 | 说明 |
|---|---|
| 框架抽取 Job | 上传招文后入队 `audit_extract_framework`；LLM 生成检查框架 JSON；失败回退启发式 |
| 文本抽取 | `audit/text_extract.py`：txt/md/docx；doc/pdf 写短 stub |
| G1 确认门 | `POST …/framework/confirm`；未确认不可上传投标稿 / 不可开检 |
| 框架编辑 | `PUT …/framework` 可改不确认 |
| 内容质检 Job | `audit_content_qc`；LLM 对照框架出 findings；失败回退关键词扫描 |
| 报告 DOCX | 质检成功写 `report_docx_path`；`GET …/report/docx` 鉴权下载 |
| 前端 | 轮询抽取/质检 Job；确认框架按钮；报告下载 |

迁移：`m12_audit_llm`（`framework_confirmed_at` / `framework_source` / 文本与报告路径 / job id 字段）。

状态机（无新 enum）：

```text
draft → parsing(抽取Job) → ready_check(未确认)
      → confirm → ready_check(已确认)
      → 上传投标 → ready_check
      → check Job → checking → done(+DOCX)
```

---

## 2. 没做什么

| 项 | 状态 |
|---|---|
| 签章多模态质检 | 仍占位/低优先级提示 |
| 完整报告筛选页 / finding 状态 PATCH | 未做（沿用列表+弹窗） |
| 写标「去审核」深链 | 未做 |
| 招文 MinerU 进审核流水线 | 未做（docx 本地抽字；pdf/doc stub） |
| 真机 DeepSeek 审核联调 | 测试全部 mock；需 admin 配系统 Key + worker 后手工验 |

---

## 3. 验证

```bash
cd api && uv run alembic upgrade head
cd api && uv run pytest -q          # 40 passed（含 mock LLM 审核流）
cd web && npm run build             # 通过
```

运行：必须同时起 **api + worker**；系统级 LLM Key 由 admin 配置（建议 `deepseek-v4-flash`）。

---

## 4. 接手注意

1. LLM 不可用时自动启发式，演示不堵死，但内测质量依赖 Key。  
2. 确认门强制：旧前端若跳过 confirm 会 409。  
3. DOCX 仅服务端生成路径，下载走鉴权，无公开静态挂载。  

---

## 5. 建议下一刀

1. 写标 ↔ 审核深链  
2. 审核招文走 MinerU 全文（提升框架质量）  
3. orval / token 流式撰写  

---

## 6. 修订

| 版本 | 说明 |
|---|---|
| V1.0 | 审核 LLM 化最小切片交接 |
