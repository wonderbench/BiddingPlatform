# Gate C 验收记录（P0 可部署与最短闭环）

> 日期：2026-08-08 · 对照 `docs/阶段性深度审查与后续开发实施报告-2026-08-08.md` Gate C

## 1. 部署基线

| 项 | 状态 | 说明 |
|---|---|---|
| dev Compose | 有 | `docker-compose.yml`（api + worker，`./data`） |
| prod Compose | 有 | `docker-compose.prod.yml`：api / worker / web(nginx 多阶段构建)、`bid_data` volume、healthcheck、restart |
| SSE | 有 | `deploy/nginx.conf`：`proxy_buffering off`、读超时 660s |
| 上传上限 | 对齐 | Nginx `client_max_body_size 200m` 与后端 `MAX_UPLOAD_BYTES` 一致 |
| 迁移 | 有 | 生产启动 `alembic upgrade head` + `SCHEMA_REVISION_CHECK` |
| 健康检查 | 有 | `/api/v1/health`（sqlite / files / schema_ok / disk_free_mb）；镜像含 `curl` |

生产启动示例：

```bash
cp .env.example .env.prod
# 填写 SECRET_KEY、CREDENTIAL_ENCRYPTION_KEY
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

## 2. 备份 / 恢复

| 脚本 | 用途 |
|---|---|
| `scripts/backup.sh` | SQLite Online Backup + `files.tgz` + MANIFEST |
| `scripts/restore.sh <stamp>` | 覆盖恢复（慎用） |
| `scripts/restore_drill.sh` | **不覆盖生产**：备份→沙箱恢复→校验 alembic 与抽样路径 |

演练命令：`bash scripts/restore_drill.sh`

## 3. 存储完整性

- 启动时非阻断扫描：`log_storage_integrity`
- 管理端：`GET /api/v1/admin/storage-integrity`（admin/viewer）
- 自动化：`api/tests/test_gate_c.py::test_storage_integrity_reports_missing_source`

## 4. 最短真实验收

| # | 路径 | 证据 |
|---|---|---|
| 1 | MD 兜底闭环 | `api/tests/test_gate_c.py::test_md_to_docx_smoke_chain`（假 LLM，真实导出） |
| 2 | 真实原件 MinerU | 开发机一次性：`uv run python scripts/mineru_live_smoke.py`（CI 不跑） |
| 3 | 故障路径 | Gate B 单测覆盖取消/租约/部分失败；刷新恢复见前端 `jobSession`；备份见 restore_drill |
| 4 | DOCX 人工检查 | 导出后用 Word 打开，核对：目录 / 分页 / 表格 / 图片 / 中文字体 / 可编辑（本轮自动化仅断言非空 docx） |

## 5. 前端关键单测

```bash
cd web && npm test
```

覆盖：`isJobTerminalStatus`（含 `cancelled`）、`jobOutcomeLabel`（`succeeded_with_errors`）。

## 6. Gate B 复核摘要

判定：**CLOSED**（含本轮目录/规划生成中互斥）。

## 7. 残留与后续

| 残留 | 处理 |
|---|---|
| MD smoke 跳过完整 Job 链 | Gate C 以导出闭环为主；完整 UI E2E 后置 |
| MinerU 仅解析到 MD | `mineru_live_smoke.py` 一次性；全闭环人工验收 |
| Word 人工 checklist | 导出后人工核对（自动化仅非空 docx） |
| restore_drill | 2026-08-08 已本地通过（`alembic=m28`，抽样路径 0 missing） |
