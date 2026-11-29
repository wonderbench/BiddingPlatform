# BiddingPlatform · 标书 AI

路润集团智慧投标管理系统（标书 AI）——面向投标团队的 AI 写标工作台。

**P0 主路径：** 登录 → 单本标书解析 → 写作规划 → 目录 → AI 撰写/编辑 → DOCX 导出。

## 当前状态

- 后端：`api/` 已实现鉴权、项目、AI 设置、解析、规划、目录、撰写、导出、知识库与 Job Worker
- 前端：`web/` 已对接上述主路径；图片库/企业信息/标书审核默认从导航隐藏（`VITE_ENABLE_P1_NAV=true` 可打开）
- **必读：** [`docs/实施路线与缺口说明.md`](docs/实施路线与缺口说明.md) 与 [`docs/双审查合并结论-统一行动方案-2026-08-29.md`](docs/双审查合并结论-统一行动方案-2026-08-29.md)

空库创建首个管理员：

```bash
cd api
uv run python -m app.cli bootstrap-admin --username admin --password-stdin
```

## 本地运行

```bash
cp .env.example .env

# API
cd api
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Worker（另开终端；解析/生成/导出 Job 必需）
uv run python -m app.worker

# 前端
cd web
npm install
npm run dev
```

浏览器打开 Vite 地址（默认 `http://localhost:5173`）。开发时 `/api` 代理到 `http://127.0.0.1:8000`。

Windows 本地开发请把 `FILES_ROOT` 设在较短的目录（如 `C:id-files`），路径过深会触发发布文件失败（提示「文件保存路径过长」）。

健康检查：`curl -s http://127.0.0.1:8000/api/v1/health`

Docker：`docker compose up --build api worker`（数据目录 `./data`）

生产示例：

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
# 备份 / 恢复演练（生产数据在命名卷 bid_data，必须加 --compose；默认读取仓库根 .env.prod）
bash scripts/backup.sh --compose
bash scripts/restore_drill.sh --compose
# 恢复（停 api/worker → 写卷 → 重新 up；旧数据保留为 *.pre-restore-<时间戳>）
bash scripts/restore.sh <stamp> --compose
```

备份产物在 `data/backups/<stamp>/`（`bid.db`、`files.tgz`、带 sha256 与 alembic 版本的 `MANIFEST.txt`）。
找不到数据库、校验失败等任何异常都会以非 0 退出，并删除未完成的备份目录。宿主机需要 Python 3。
裸跑或 `docker-compose.yml`（`./data` 绑定挂载）时不加 `--compose`。

定时备份（Linux cron 示例）：每日备份并只保留最新 14 份，每月做一次恢复演练。
`--keep N` 仅清理 14 位数字时间戳目录，不动 `_drill_*` 与其他目录；不加则全部保留。

```cron
0 2 * * *  cd /path/to/BiddingPlatform && bash scripts/backup.sh --compose --keep 14 >>/var/log/bid-backup.log 2>&1
30 3 1 * * cd /path/to/BiddingPlatform && bash scripts/restore_drill.sh --compose >>/var/log/bid-drill.log 2>&1
```

## CI

`.github/workflows/ci.yml`，在 push master 与 PR 时运行：

| Job | 内容 |
|---|---|
| `api` | `uv sync --frozen` → 空库 `alembic upgrade head` 且只有一个 head → pytest → 本地模式备份/演练/恢复 |
| `web` | `npm ci` → oxlint → `tsc -b && vite build` → vitest → `check:api`（契约漂移） |
| `deps-audit` | `pip-audit`（锁定的运行时依赖）+ `npm audit --omit=dev --audit-level=high`；不在分支保护必选项内 |
| `prod-compose` | 生产 Compose 构建并等待 healthy → nginx 健康检查 → bootstrap-admin 并登录 → compose 模式备份/演练/恢复 |

## 文档入口

| 文档 | 说明 |
|---|---|
| [`docs/实施路线与缺口说明.md`](docs/实施路线与缺口说明.md) | **现行实施顺序与「本期不纳入」** |
| [`docs/双审查合并结论-统一行动方案-2026-08-29.md`](docs/双审查合并结论-统一行动方案-2026-08-29.md) | 2026-08-29 收口/减负统一方案 |
| [`docs/README.md`](docs/README.md) | 文档索引 |
| `docs/标书AI产品功能清单与页面结构.md` | 功能蓝图与分期 |
| `docs/标书AI产品开发文档-技术架构.md` | 技术栈与部署 |
| `docs/标书AI产品前端界面深化设计.md` | 分页详设 |
| `DESIGN.md` | 设计基线 |
| `AGENTS.md` | Agent / 开发工程约束 |
| `BACKEND_CORE_RULES.en.md` | 后端通用基线 |

过程性交接与 Gate 验收见 [`docs/archive/`](docs/archive/README.md)。

## 技术栈

- 前端：React + TypeScript + Vite + Ant Design
- 后端：Python 3.12 + FastAPI + SQLAlchemy + Alembic + SQLite WAL
- 异步：DB Job + 单 Worker
- 外部：MinerU（部分）、OpenAI 兼容 LLM（DeepSeek / Kimi）、python-docx
- 部署：Docker Compose

MCP Server 为可选依赖：`uv sync --extra mcp`。

## 仓库

https://gitee.com/wu-ben-c-language/bidding-platform
