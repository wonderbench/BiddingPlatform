# BiddingPlatform · 标书 AI

路润集团智慧投标管理系统（标书 AI）——面向投标团队的 AI 写标工作台。

**P0 主路径：** 登录 → 单本标书解析 → 写作规划 → 目录 → AI 撰写/编辑 → DOCX 导出。

## 当前状态（P0 / M0–M7）

- 后端：`api/` 已实现鉴权、项目、AI 设置、解析、规划、目录、撰写、导出、知识库与 Job Worker
- 前端：`web/` 已对接上述主路径；侧栏部分 P1 页面仍为壳
- **交接说明（必读）：** [`docs/P0实施交接说明.md`](docs/P0实施交接说明.md)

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

健康检查：`curl -s http://127.0.0.1:8000/api/v1/health`

Docker：`docker compose up --build api worker`（数据目录 `./data`）

生产示例：

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
# 备份 / 恢复演练
bash scripts/backup.sh
bash scripts/restore_drill.sh
```

Gate C 验收清单见 [`docs/GateC验收记录.md`](docs/GateC验收记录.md)。

最短演示路径与已知缺口见交接说明 §5–§6。

## 文档入口

| 文档 | 说明 |
|---|---|
| [`docs/P0实施交接说明.md`](docs/P0实施交接说明.md) | **P0 交接：已做/未做、运行、演示、风险** |
| `docs/实施路线与缺口说明.md` | 实施步骤与「本期不纳入」缺口 |
| `docs/标书AI产品功能清单与页面结构.md` | 功能蓝图与分期 |
| `docs/标书AI产品开发文档-技术架构.md` | 技术栈与部署 |
| `docs/标书AI产品前端界面深化设计.md` | 分页详设 |
| `DESIGN.md` | 设计基线 |
| `AGENTS.md` | Agent / 开发工程约束 |
| `BACKEND_CORE_RULES.en.md` | 后端通用基线 |

## 技术栈

- 前端：React + TypeScript + Vite + Ant Design
- 后端：Python 3.12 + FastAPI + SQLAlchemy + Alembic + SQLite WAL
- 异步：DB Job + 单 Worker
- 外部：MinerU（部分）、OpenAI 兼容 LLM（DeepSeek / Kimi）、python-docx
- 部署：Docker Compose

## 仓库

https://gitee.com/wu-ben-c-language/bidding-platform
