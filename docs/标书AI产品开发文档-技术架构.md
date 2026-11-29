# 标书 AI 产品 · 开发文档（技术架构）

> 文档版本：V1.0  
> 编制日期：2026-08-06  
> 对应蓝图：`标书AI产品功能清单与页面结构.md`（V1.1）  
> 对应前端详设：`标书AI产品前端界面深化设计.md`（V1.0）  
> 原则：**简单、本机可跑、与现有招投标方案技术栈对齐、Docker Compose 一键部署**

---

## 1. 架构确认结论

### 1.1 产品形态

| 项 | 确认 |
|---|---|
| 形态 | 前后端分离的 Web 应用（桌面浏览器优先） |
| 部署 | Docker Compose（本地开发 / 单机交付同一套） |
| 范围（当前） | 登录 + 单本标书：解析 → 规划 → 目录 → AI 撰写 → 编辑 → 导出 |
| 明确不做（当前） | 计费扣费、多标查重/防串标、Redis/Celery、微服务拆分、向量库 |

### 1.2 与《招投标管理平台总体方案》对齐

本产品与已有方案共用同一套「最小完整」技术选型，降低心智与运维成本：

| 层级 | 选型（已确认） | 理由 |
|---|---|---|
| 前端 | React + TypeScript + Vite + Ant Design | 本机 Node 22 可用；管理端表单/表格友好；与现有方案一致 |
| 后端 | Python + FastAPI + Pydantic v2 | 本机有 `uv`；LLM/文档生态成熟；OpenAPI 自动生成 |
| ORM/迁移 | SQLAlchemy 2.x + Alembic | 与现有方案一致，后续可迁 PostgreSQL |
| 数据库 | **SQLite WAL**（MVP） | 本机已有 sqlite3；单机最少依赖；备份简单 |
| 任务 | `jobs` 表 + **单 Worker 进程** | 不引入 Redis/Celery；适配 MinerU 轮询与按章生成 |
| 文件 | 本地目录 / Docker Volume | 原件、MD、导出物不进 BLOB |
| 网关 | Nginx（Compose 内） | 静态前端 + `/api` 反代 |
| 部署 | Docker Compose | 本机已装 Docker 29 + Compose v5 |

> 说明：本产品**不必**在 MVP 复制招投标平台的 Parser Runner / MCP 全套；MinerU 为**外部 HTTP API**，LLM 为**外部兼容接口**。若日后与本地管线对接，再通过 API/MCP 集成（蓝图 S-10）。

### 1.3 本机环境盘点（选型依据）

| 环境 | 本机现状 | 开发约定 |
|---|---|---|
| Node | v22.22.2 / npm 10.9.7 | 前端用 npm（不强制 pnpm） |
| Python | 系统 3.9.6；有 `uv` | **本地开发用 uv 创建 3.12 虚拟环境**；镜像内 Python 3.12 |
| Docker | 29.6.1 + Compose v5.3.0 | 推荐日常用 Compose 跑全栈 |
| SQLite | 3.51.x | 满足 WAL 使用；镜像内锁定版本并健康检查 |
| 未强制依赖 | 无本机 PostgreSQL/Redis 刚需 | MVP 不装 |

---

## 2. 逻辑架构

```text
浏览器 (React SPA)
        │
        ▼
   Nginx :8080
     ├─ /        → frontend 静态资源
     └─ /api/*   → backend API :8000
                      │
          ┌───────────┼───────────┐
          ▼           ▼           ▼
     FastAPI       Worker      data volume
     (同步 API)   (异步任务)    ├─ sqlite/
          │           │         ├─ files/
          └───── DB jobs ───────┴─ exports/
                      │
          ┌───────────┼───────────┐
          ▼           ▼           ▼
     MinerU API   DeepSeek    Kimi / 其他
     (文档解析)   (OpenAI兼容) (OpenAI兼容)
```

### 2.1 进程职责

| 进程 | 职责 | 不负责 |
|---|---|---|
| **api** | 鉴权、CRUD、创建任务、读状态、文件上传下载、导出触发 | 长时间 MinerU 轮询、整本逐章生成循环 |
| **worker** | 消费 `jobs`：MinerU 提交/轮询、结构化抽取、WritingPlan、按章 LLM、导出组装 | 对外暴露 HTTP（可选内部健康端口） |
| **frontend** | UI；构建后由 Nginx 托管 | 直连第三方 Key（Key 仅存后端） |
| **nginx** | TLS 可后置；路由与静态缓存 | 业务逻辑 |

### 2.2 同步 vs 异步边界

| 操作 | 模式 | 说明 |
|---|---|---|
| 登录、项目 CRUD、目录编辑、正文保存 | 同步 API | 秒级返回 |
| 上传后 MinerU 解析 | 异步 Job | `parse_mineru` |
| MD 导入后结构化抽取 | 异步或短同步 | 大 MD 走 Job：`parse_markdown` |
| 生成写作规划 | 异步 Job | `gen_plan` |
| 生成目录 | 异步 Job | `gen_outline` |
| 一键写全文 / 单章重写 | 异步 Job | `write_chapters` / `rewrite_chapter` |
| 导出 DOCX | 异步 Job | `export_docx` |

前端统一用「创建 Job → 轮询/SSE 状态」；MVP 用**轮询**即可（3s），SSE 可 P1。

---

## 3. 技术栈明细（锁定版本建议）

### 3.1 前端

| 项 | 选择 | 备注 |
|---|---|---|
| 语言 | TypeScript 5.x | |
| 框架 | React 18/19 | |
| 构建 | Vite 6.x | |
| UI | Ant Design 5.x | 与蓝图表单/表格匹配 |
| 路由 | React Router 6/7 | |
| 请求 | fetch 封装 + orval types-only | `contracts/openapi.json` → `web/src/api/generated/`；fetcher 仍用手写 `apiRequest` |
| 状态 | Zustand（轻）或 React Query + 少量 Context | **不要上 Redux** |
| 富文本 | TipTap（推荐）或 Quill | 章节正文 |
| Markdown | react-markdown + 编辑侧 textarea/CodeMirror | 招文 MD 预览 |
| 包管理 | **npm**（本机已有） | |

### 3.2 后端

| 项 | 选择 | 备注 |
|---|---|---|
| 语言 | Python **3.12**（uv / Docker） | 避免绑死系统 3.9 |
| Web | FastAPI | |
| 校验 | Pydantic v2 | |
| ORM | SQLAlchemy 2.x | |
| 迁移 | Alembic | |
| 鉴权 | JWT（access）+ 刷新策略可简 | 密码 bcrypt/argon2 |
| HTTP 客户端 | httpx | 调 MinerU / LLM |
| DOCX | python-docx | 导出保真基线 |
| 配置 | pydantic-settings + `.env` | |
| 包管理 | **uv** | `uv sync` / lock |

### 3.3 数据与文件

| 项 | 选择 |
|---|---|
| DB | SQLite，`PRAGMA journal_mode=WAL`；`foreign_keys=ON`；`busy_timeout` |
| FTS | 可选：项目名/章节 FTS5（P1）；P0 可用 `LIKE` |
| 文件根 | `/data/files/{project_id}/...` |
| 密钥 | 存 DB 加密字段或独立 secrets 文件；**不进前端、不进 Git** |

### 3.4 明确不引入（MVP）

- Redis / RabbitMQ / Celery  
- Kubernetes  
- PostgreSQL（预留迁移，非默认）  
- 向量数据库  
- 微前端 / monorepo 重工具（可用简单 npm workspaces，非必须）  
- 前端直连 MinerU/LLM  

---

## 4. 仓库与目录结构

建议独立仓库或目录：`bid-ai/`（名称可改）

```text
bid-ai/
├── README.md
├── docker-compose.yml
├── .env.example
├── deploy/
│   ├── nginx.conf
│   └── SUPPORTED_PLATFORMS.md
├── apps/
│   ├── web/                 # React + Vite
│   │   ├── package.json
│   │   ├── Dockerfile
│   │   └── src/
│   └── api/                 # FastAPI + Worker 同包不同入口
│       ├── pyproject.toml   # uv
│       ├── Dockerfile
│       ├── alembic/
│       └── app/
│           ├── main.py      # API 入口
│           ├── worker.py    # Worker 入口
│           ├── core/        # config, db, security
│           ├── models/
│           ├── schemas/
│           ├── api/         # routers
│           ├── services/    # 业务
│           ├── jobs/        # 任务定义与执行器
│           └── integrations/
│               ├── mineru.py
│               ├── llm/     # openai_compat.py, anthropic_compat.py
│               └── docx_export.py
└── data/                    # 本地挂载（gitignore）
    ├── sqlite/
    └── files/
```

**API 与 Worker 同镜像、不同 CMD**，减少构建复杂度：

```text
CMD api:    uvicorn app.main:app --host 0.0.0.0 --port 8000
CMD worker: python -m app.worker
```

---

## 5. 核心模块划分（后端）

| 模块 | 对应蓝图 | 职责 |
|---|---|---|
| `auth` | S-01 | 注册/登录/JWT |
| `projects` | 写标项目 | 项目 CRUD、步骤状态 |
| `sources` | P-01/P-01a | 原件/MD 上传、MinerU job |
| `parse` | P-02~P-14 | 结构化结果读写、质量报告、手动补录 |
| `plan` | L-01/L-02 | WritingPlan |
| `outline` | T-* | 目录树 |
| `chapters` | W-13/W-14/E-* | 章节内容、生成状态 |
| `knowledge` | A-01 | 知识库文件与引用 |
| `settings_ai` | L-03~L-07 | Provider/MinerU/默认模型 |
| `export` | E-09 | DOCX 导出 |
| `jobs` | 横切 | 任务表、租约、重试 |
| `cost` | L-08 | Token 计量日志（不对用户扣费） |

---

## 6. 数据模型（MVP 表）

> 字段级可在实现时用 Alembic 细化为迁移；此处为架构确认。

| 表 | 关键字段 |
|---|---|
| `users` | id, phone, password_hash, nickname, created_at |
| `ai_providers` | id, user_id, name, protocol, base_url, api_key_enc, enabled |
| `ai_models` | id, provider_id, model_id, display_name, enabled |
| `user_ai_defaults` | user_id, plan_model, write_model, rewrite_model |
| `mineru_settings` | user_id, token_enc, model_version |
| `projects` | id, user_id, title, biz_type, appellation, current_step, parse_status, knowledge_ids_json, … |
| `source_files` | id, project_id, kind(original/md/attach), path, size, sha256 |
| `parse_jobs` / 通用 `jobs` | 见下 |
| `parse_results` | project_id, overview_json, scores_json, veto_json, quality_json, markdown_path |
| `writing_plans` | project_id, constraints_json, tasks_json, confirmed, model_ref |
| `outline_nodes` | id, project_id, parent_id, title, level, target_words, score_refs_json, sort |
| `chapters` | id, project_id, outline_node_id, content_html/md, status, model_used, version |
| `knowledge_items` | id, user_id?, title, path, status, scope, keywords, summary, parsed_md_path, content_hash, size |
| `knowledge_fts` | FTS5(item_id, title, keywords, body) tokenize=trigram |
| `exports` | id, project_id, path, template, status |
| `cost_ledger` | id, project_id, provider, model, tokens_in/out, kind, created_at |
| `jobs` | id, type, payload_json, status, attempts, lease_owner, lease_until, error, result_json |

### 6.1 Job 类型枚举

`parse_mineru` | `parse_markdown` | `extract_structure` | `gen_plan` | `gen_outline` | `write_chapters` | `rewrite_chapter` | `export_docx` | `enrich_knowledge` | `parse_knowledge`

Worker 单循环：`CLAIM` 到期任务 → 执行 → `SUCCEEDED/FAILED`；支持有限重试。

---

## 7. 外部集成设计

### 7.1 MinerU

| 项 | 约定 |
|---|---|
| 文档 | https://mineru.net/apiManage/docs |
| 选用 | **精准解析 API**（Token） |
| 模式 | 异步：创建任务 → 轮询 → 取 Markdown（及 JSON） |
| 限制 | ≤200MB、≤200 页；超限 UI 引导改上传 MD |
| 失败 | 写入 job.error；前端走 MD/手动补录 |

文件需先落到本服务可访问地址或走 MinerU 批量上传 URL 流程（实现时按官方「file-urls/batch」选型）。**不要**在浏览器持有 MinerU Token。

### 7.2 LLM（OpenAI / Anthropic 兼容）

```text
integrations/llm/
  base.py          # 统一 chat(messages, model, ...)
  openai_compat.py # DeepSeek / Kimi / 自定义
  anthropic_compat.py # Anthropic Messages（x-api-key，SSE content_block_delta）
  gateway.py       # 按 provider.protocol 分派，业务域不分支
```

| 约定 | 说明 |
|---|---|
| 默认 | DeepSeek（正文）、Kimi（规划/长上下文）可配置 |
| 切换 | 项目级默认 + 单次 Job 覆盖 |
| 密钥 | 仅服务端；测试连接 API 走后端 |
| 计量 | 每次调用写 `cost_ledger` |

### 7.3 导出

- `python-docx` 生成：标题样式、正文、表格、图片、静态目录页  
- 保真验收见蓝图 §8.2；不在 MVP 追求 Word 域目录自动更新  

---

## 8. API 约定（前端对接视角）

### 8.1 风格

- 前缀：`/api/v1`  
- 鉴权：`Authorization: Bearer <token>`  
- 错误：`{ "code": "...", "message": "人话" }`  
- OpenAPI：`/api/docs`（开发环境开启）

### 8.2 路由分组（MVP）

| 分组 | 示例 |
|---|---|
| Auth | `POST /auth/register` `POST /auth/login` `GET /auth/me` |
| Projects | `GET/POST /projects` `GET/PATCH/DELETE /projects/{id}` |
| Sources | `POST /projects/{id}/sources` `POST /projects/{id}/parse` |
| Parse | `GET/PATCH /projects/{id}/parse-result` |
| Plan | `POST /projects/{id}/plan/generate` `GET/PATCH /projects/{id}/plan` |
| Outline | `POST /projects/{id}/outline/generate` `GET/PUT /projects/{id}/outline` |
| Chapters | `GET /projects/{id}/chapters` `PATCH .../{cid}` `POST .../write` `POST .../{cid}/rewrite` |
| Jobs | `GET /jobs/{id}` |
| Knowledge | `GET/POST /knowledge` |
| Settings | `CRUD /settings/providers` `POST .../test` `GET/PUT /settings/mineru` `GET/PUT /settings/defaults` |
| Export | `POST /projects/{id}/export` `GET /exports/{id}/download` |

异步接口统一返回：`{ "job_id": "..." }`。

---

## 9. Docker 部署

### 9.1 服务拓扑

```yaml
# docker-compose.yml（结构示意）
services:
  nginx:
    image: nginx:1.27-alpine
    ports: ["8080:80"]
    depends_on: [web, api]
    volumes: [./deploy/nginx.conf:/etc/nginx/conf.d/default.conf:ro]

  web:
    build: ./apps/web
    # 构建产物被 nginx 使用；或 web 仅作 build 阶段
    # 推荐：多阶段构建，nginx 镜像含静态文件，可合并 web+nginx
    # 简单起见可：web 用 nginx 镜像 COPY dist

  api:
    build: ./apps/api
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000
    env_file: .env
    volumes:
      - bid_data:/data
    expose: ["8000"]

  worker:
    build: ./apps/api
    command: python -m app.worker
    env_file: .env
    volumes:
      - bid_data:/data
    depends_on: [api]

volumes:
  bid_data:
```

**更简单的合并方案（推荐 MVP）：**

- `web` 多阶段：`node` build → `nginx` 镜像内含前端静态 + 反代配置  
- `api` + `worker` 共用后端镜像  
- 对外只暴露 **8080**

### 9.2 关键环境变量（`.env.example`）

```bash
APP_ENV=dev
SECRET_KEY=change-me
SQLITE_PATH=/data/sqlite/bid.db
FILES_ROOT=/data/files
CORS_ORIGINS=http://localhost:8080,http://localhost:5173

# 可选：全局兜底（优先用户在设置页配置）
# MINERU_TOKEN=
# DEFAULT_LLM_BASE_URL=
# DEFAULT_LLM_API_KEY=
```

用户级 MinerU Token / LLM Key **优先存数据库**（设置页），环境变量仅作部署兜底。

### 9.3 本地开发两种方式

**方式 A（推荐联调）**

```bash
docker compose up --build
# 浏览器 http://localhost:8080
```

**方式 B（热更新）**

```bash
# 终端1：API
cd apps/api && uv sync && uv run uvicorn app.main:app --reload --port 8000

# 终端2：Worker
cd apps/api && uv run python -m app.worker

# 终端3：Web
cd apps/web && npm install && npm run dev   # http://localhost:5173，代理 /api → 8000
```

Vite 代理示例：

```ts
// vite.config.ts
server: {
  proxy: { '/api': 'http://127.0.0.1:8000' }
}
```

### 9.4 数据持久化

| 路径 | 内容 |
|---|---|
| `/data/sqlite/bid.db` | 主库（含 WAL/SHM） |
| `/data/files/` | 上传与中间件 |
| `/data/exports/` | 导出物 |

备份：停止写入或用 SQLite Online Backup → 打包 `files/` → 换机恢复。  
**Compose 负责环境复现，不负责自动迁数据。**

### 9.5 健康检查

- `GET /api/v1/health` → db 可连接、目录可写、sqlite 版本  
- Worker：心跳更新 `worker_heartbeats` 表或文件（可选）  

---

## 10. 安全基线

| 项 | 要求 |
|---|---|
| 密钥 | LLM/MinerU Token 仅服务端；日志脱敏 |
| 上传 | 类型白名单、大小限制、随机存储名 |
| 鉴权 | 项目级归属校验（user_id） |
| CORS | 显式源列表 |
| 容器 | 不挂 Docker Socket；不挂宿主机 `$HOME` |
| 合规文案 | 前端固定「AI 生成，请人工审核」 |

---

## 11. 开发阶段与里程碑（工程向）

> **实施编号以 `docs/实施路线与缺口说明.md` §3 为准**（M0 骨架 → M1 鉴权/项目 → M2 AI 设置 → M3 解析 → M4 规划/目录 → M5 撰写 → M6 导出 → M7 收尾）。下表保留能力簇对照，勿与实施路线的 M 编号混用。

| 能力簇 | 交付 | 对应页面批次 | 实施路线编号 |
|---|---|---|---|
| 骨架 | Compose 跑通；健康检查；前端可代理 | B1 壳 | M0 |
| 鉴权与项目 | 登录注册；项目 CRUD；列表接真 API | B1–B2 | M1 |
| AI 设置 | Provider/MinerU 配置与测试连接 | B3 | M2 |
| 解析 | 上传原件/MD、Job、解析页失败态 | B4–B5 | M3 |
| 规划目录 | Plan/Outline 生成与编辑 | B6–B7 | M4 |
| 撰写 | 按章写/重写、编辑器保存 | B8 | M5 |
| 导出 | DOCX 下载 + 保真抽样 | B9 | M6 |
| 知识库与收尾 | 上传与引用；个人中心、教程、备份说明 | B10–B11 | M7 |

P1（质检/商务/章节锁）不进本架构 MVP 阻塞项，但表结构预留 `chapters.lock_by` 字段更省事。

---

## 12. 质量与验收（工程）

| 类型 | 要求 |
|---|---|
| 后端 | pytest：鉴权、项目归属、job 状态机 |
| 前端 | 关键页手测清单（见前端详设验收点） |
| 集成 | 用 1 份真实招文 PDF + 1 份 MD 走通全链路 |
| 导出 | 蓝图 §8.2 抽样目检 |
| 解析 | 蓝图 §3.2.1 指标作门禁（可先人工统计） |

---

## 13. 决策记录（ADR 摘要）

| ID | 决策 | 状态 |
|---|---|---|
| ADR-B01 | 与招投标方案对齐：React/Vite/Ant + FastAPI + SQLite + Compose | 接受 |
| ADR-B02 | 异步用 DB Job + 单 Worker，不引入 Redis | 接受 |
| ADR-B03 | MinerU/LLM 均为外部 HTTP，Key 只存服务端 | 接受 |
| ADR-B04 | API 与 Worker 同镜像不同进程 | 接受 |
| ADR-B05 | MVP 数据库 SQLite；多人高并发再评估 PostgreSQL | 接受 |
| ADR-B06 | 本地 Python 用 uv 固定 3.12，不依赖系统 3.9 | 接受 |
| ADR-B07 | 前端包管理用 npm（本机已有） | 接受 |

---

## 14. 风险与对策

| 风险 | 对策 |
|---|---|
| 系统 Python 3.9 过旧 | Docker/uv 统一 3.12 |
| MinerU 超时/超页 | 产品侧 MD 兜底已设计；Job 可重试 |
| LLM 长文失败 | 按章生成；失败章可单章重试 |
| SQLite 写并发 | 短事务 + busy_timeout；API/Worker 同机可控 |
| DOCX 保真不足 | 先保标题/字体/表格基线；复杂域目录放 P1 |
| Key 泄露 | 加密存储 + 不进仓库 + 日志脱敏 |

---

## 15. 文档关系

| 文档 | 作用 |
|---|---|
| `标书AI产品功能清单与页面结构.md` | 做什么、分期、范围边界 |
| `标书AI产品前端界面深化设计.md` | 页面怎么排、字段与状态 |
| **本文** | 用什么技术、怎么部署、模块与数据怎么切 |
| `招投标管理平台总体方案.md` | 同源技术选型参考；本产品为其能力层时可对接 |

---

## 16. 下一步建议（落地）

1. 初始化 `bid-ai` 仓库目录与 `docker-compose.yml` 空壳  
2. 打通 `health` + 登录 + 空首页  
3. 再按 M1→M5 垂直切开「解析到导出」主路径  

如需，我可以在下一轮直接**生成仓库骨架与 Compose/Dockerfile 初稿**（仍保持本文件选型不变）。

---

## 17. 修订记录

| 版本 | 日期 | 说明 |
|---|---|---|
| V1.0 | 2026-08-06 | 首版：架构确认、技术栈锁定、模块/数据/Compose/里程碑 |
