# BiddingPlatform · 标书 AI

路润集团智慧投标管理系统（标书 AI）——面向投标团队的 AI 写标工作台。

## 当前阶段

- **前端**：`web/` 已完成主要页面与交互壳（Mock 数据）
- **后端**：M0 骨架（`api/`：健康检查、SQLite WAL、Worker 心跳桩）
- **产品范围**：见 `docs/标书AI产品功能清单与页面结构.md`

## 文档入口

| 文档 | 说明 |
|---|---|
| `docs/实施路线与缺口说明.md` | 实施步骤与「本期不纳入」缺口 |
| `docs/标书AI产品功能清单与页面结构.md` | 功能蓝图与分期 |
| `docs/标书AI产品开发文档-技术架构.md` | 技术栈与部署 |
| `docs/标书AI产品前端界面深化设计.md` | 分页详设 |
| `DESIGN.md` | 设计基线 |
| `AGENTS.md` | Agent / 开发工程约束 |
| `BACKEND_CORE_RULES.en.md` | 后端通用基线 |

## 前端本地运行

```bash
cd web
npm install
npm run dev
```

浏览器打开 Vite 提示的本地地址（默认 `http://localhost:5173`）。开发时 Vite 将 `/api` 代理到 `http://127.0.0.1:8000`。

## 后端本地运行（M0）

```bash
cp .env.example .env
cd api
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

健康检查：`curl -s http://127.0.0.1:8000/api/v1/health`

Worker 桩：`uv run python -m app.worker`

Docker：`docker compose up --build api worker`（数据目录 `./data`）

## 技术栈（已确认）

- 前端：React + TypeScript + Vite + Ant Design
- 后端（规划）：Python 3.12 + FastAPI + SQLAlchemy + Alembic + SQLite WAL
- 异步：DB Job + 单 Worker
- 外部：MinerU、OpenAI/Anthropic 兼容 LLM（DeepSeek / Kimi）
- 部署：Docker Compose

## 仓库

https://gitee.com/wu-ben-c-language/bidding-platform
