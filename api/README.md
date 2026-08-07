# 标书 AI 后端（API + Worker）

Python 3.12 · FastAPI · SQLAlchemy · SQLite WAL · 单 Worker 进程（M0 为心跳桩）。

## 本地运行

```bash
cd api
cp ../.env.example ../.env   # 或在本目录配置环境变量
uv sync
uv sync --extra dev          # 含 pytest

# 首次或 schema 变更后初始化数据库
uv run alembic upgrade head

# API
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Worker（桩：仅心跳日志）
uv run python -m app.worker
```

健康检查：`curl -s http://127.0.0.1:8000/api/v1/health`

## OpenAPI 快照

契约快照位于仓库根目录 `contracts/openapi.json`。路由或请求体变更后请重新导出并提交：

```bash
cd api
uv run python scripts/export_openapi.py
uv run pytest tests/test_openapi_snapshot.py -q
```

## Docker Compose（仓库根目录）

```bash
docker compose up --build api worker
```

数据目录挂载为 `./data`，容器内 `SQLITE_PATH=/data/sqlite/bid.db`、`FILES_ROOT=/data/files`。
