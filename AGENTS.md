# BiddingPlatform Agent Engineering Constraints

## Scope

- This file applies only to `/Users/wuben/Applications/BiddingPlatform` and its descendants.
- It does not apply to the parent directory, sibling repositories, or any other project.
- A more deeply nested `AGENTS.md` may add narrower instructions for its own subtree. When instructions conflict, the more specific file takes precedence.
- Direct user instructions take precedence over this file.

## Purpose and Source

These project-local constraints adapt the four engineering principles from
[`multica-ai/andrej-karpathy-skills`](https://github.com/multica-ai/andrej-karpathy-skills),
pinned for reference at upstream commit `2c606141936f1eeef17fa3043a72095b4765b9c2`.

They intentionally favor correctness, clarity, and reviewable changes over speed for non-trivial work. Use proportionate judgment for obvious typo fixes and other safe one-line changes.

## 1. Think Before Coding

Do not silently assume, hide confusion, or ignore tradeoffs.

Before implementation:

- Inspect the relevant code, documentation, configuration, and tests first.
- State assumptions that materially affect architecture, behavior, data, security, or compatibility.
- If the request has multiple materially different interpretations, surface them instead of silently choosing one.
- Point out a simpler approach when it satisfies the same requirement.
- If missing information could cause costly or irreversible work, stop and ask a focused question.
- Do not claim to understand code or behavior that has not been inspected.

## 2. Simplicity First

Implement the minimum complete solution for the stated requirement. Add nothing speculative.

- Do not add features beyond the requested scope.
- Do not create abstractions for a single use unless they clearly reduce present complexity.
- Do not add configurability, extension points, dependencies, or infrastructure for hypothetical future needs.
- Do not add defensive handling for impossible states unless an external boundary or documented invariant requires it.
- Prefer a small, direct implementation over a framework-like design.
- If an implementation is substantially longer or more complex than necessary, simplify it before handoff.

Ask: "Would an experienced engineer consider this overengineered for the current requirement?" If yes, reduce it.

## 3. Surgical Changes

Touch only what is required by the task, and clean up only artifacts created by the current change.

When editing existing code:

- Do not refactor, reformat, rename, or rewrite adjacent code without a task-driven reason.
- Preserve existing architecture, conventions, comments, and style unless the request explicitly changes them.
- Do not delete unrelated dead code; report it separately if it matters.
- Preserve user changes and unrelated work already present in the worktree.
- Remove imports, variables, functions, files, and configuration made obsolete by the current change.
- Keep generated files, lockfiles, and dependency changes limited to what the implementation actually requires.

Every changed line should be traceable to the user's request or to verification required by that request.

## 4. Goal-Driven Execution

Turn implementation requests into observable success criteria, then iterate until those criteria are verified.

For non-trivial multi-step work, use a short execution plan in this form:

```text
1. [change] -> verify: [specific check]
2. [change] -> verify: [specific check]
3. [change] -> verify: [specific check]
```

Apply these patterns:

- For a bug fix, reproduce the failure with a focused test or reliable check, then make it pass.
- For validation logic, cover valid, invalid, and relevant boundary inputs.
- For a refactor, establish passing checks before the change and confirm the same behavior afterward.
- For a new feature, define user-visible acceptance criteria and test the critical path.
- For documentation or configuration changes, run the relevant linter, parser, build, or consistency check when available.

Before declaring completion:

- Review the final diff for unrelated changes and accidental complexity.
- Run the narrowest relevant tests first, followed by broader project checks when warranted.
- Report which checks passed, which were not run, and any remaining risk or limitation.
- Do not describe work as complete when required verification is failing or has not been performed.

## Working Standard

These constraints are succeeding when the project shows:

- fewer unnecessary lines and dependencies;
- small diffs with clear task-to-change traceability;
- assumptions and tradeoffs surfaced before implementation;
- tests or explicit checks tied to acceptance criteria;
- no drive-by refactors or unrelated cleanup;
- completion claims backed by current verification results.

## 5. Product Mission and Sources of Truth

This repository implements **标书 AI（路润集团智慧投标管理系统）**：面向投标团队的 Web 写标工作台。核心路径是：

**登录 → 单本标书解析 → 写作规划 → 目录 → AI 撰写/编辑 → DOCX 导出**。

它不是本地 Agent 编排工作台，也不是通用招采平台，更不是计费商城。

Read these files before making architecture, product, backend, contract, UI, or test decisions:

1. `docs/标书AI产品功能清单与页面结构.md` — 产品范围、分期、明确不做项；
2. `docs/标书AI产品开发文档-技术架构.md` — 技术栈、模块、数据、部署与里程碑；
3. `docs/标书AI产品前端界面深化设计.md` — 分页字段、状态与验收点；
4. `docs/写标中心二三四步开发技术方案.md` — Step2–4 生成/门禁/回退专项；
5. `docs/实施路线与缺口说明.md` — 实施顺序与「缺失且本期不纳入」清单；
6. `DESIGN.md` — 前端视觉与交互基线；
7. `BACKEND_CORE_RULES.en.md` — 栈无关后端工程基线。

When documents disagree, follow direct user instructions first, then this file, then the product feature list, then the architecture doc. Do not import requirements from sibling repositories (including BiddingManagementPlatform) unless the user explicitly asks.

## 6. Non-Negotiable MVP Boundaries

- P0 goal: **登录 + 单本标书闭环**（解析 → 规划 → 目录 → 撰写 → 导出）。
- 必须做账号登录（预置 username；自助注册关闭）；三角色 `admin`/`viewer`/`worker`；项目可见性走统一 `assert_project_access`。
- 招文解析：MinerU HTTP API；并支持用户上传已解析 Markdown / 手动补录。
- LLM：OpenAI / Anthropic 兼容接口；当前主接 DeepSeek、Kimi；支持切换型号。
- 密钥（LLM / MinerU）只存服务端且为**系统级**（admin 配置）；前端永不直连第三方 Key；worker 不可写 Key。
- 异步长任务走 DB `jobs` + 单 Worker；MVP 可用轮询，不强制 SSE。
- 正式导出：可编辑 DOCX；PDF/CA/签章递交/回执不在 MVP。
- **明确不做（当前）：**
  - 充值、套餐、字数余额与扣费闭环（`usage_logs` 仅内部计量）；
  - 多标查重、防串标、图片查重、文档属性查重；
  - Redis / Celery / 向量库 / 微服务 / Kubernetes；
  - 默认 PostgreSQL（可预留迁移，不作为 MVP 依赖）；
  - 移动端完整编辑；
  - MCP / 桌面 Agent 编排（可后置对接，不阻塞 P0）；
  - 独立 Parser Runner 沙箱（解析外置 MinerU）。
- 侧栏已露出的 P1 页面壳（图片库、企业信息、标书审核等）可以保留 Mock，但不得把其后端当作 P0 阻塞项。
- `audit` 域名留给 P1 **标书质检**；行为/用量日志落在 `admin` 域，勿混名。

Do not broaden these boundaries as an incidental part of an implementation task.

## 7. Architecture Baseline

Use the minimum complete architecture:

- frontend: React + TypeScript + Vite + Ant Design（现位于 `web/`）；
- backend: Python 3.12 + FastAPI + Pydantic v2 modular monolith；
- persistence: SQLite WAL + 本地文件目录（原件 / MD / 导出物不进 BLOB）；
- migrations: SQLAlchemy 2.x + Alembic；
- long-running work: `jobs` 表 + 一个可信 Worker 进程；
- integrations: MinerU HTTP、OpenAI/Anthropic 兼容 LLM、python-docx 导出；
- deployment: Docker Compose（Nginx + api + worker），本机可热更新开发。

Process and trust boundaries:

- 前端不直连 SQLite，不持有第三方 Key；
- 仅 API 与 Worker 访问数据库与正式文件目录；
- 身份来自服务端认证上下文，不信任请求体中的 `actor`/`user_id` 自称；
- 文件先入临时区，校验/哈希后再正式发布；
- 不引入消息中间件，除非有可测量的必要并经过评审。

Suggested backend domains for this product (create only when needed):

- `auth`
- `projects`
- `sources`
- `parse`
- `plan`
- `outline`
- `chapters`
- `knowledge`
- `settings_ai`
- `export`
- `jobs`
- `cost`（仅内部 `CostLedger` Token 计量日志；**不是**计费/套餐/余额；P0 可先最小写入，无用户侧账单页）
- `audit`（P1 质检，不进 P0 阻塞）

Cross-cutting config, auth, logging, exceptions, DB sessions, and external adapters live in the framework layer.

## 8. Backend Domain and Layering Rules

Within a domain, use the minimum necessary form of this consistent skeleton:

```text
api.py          # thin transport only
service.py      # use cases, state, permission, transaction orchestration
repository.py   # parameterized persistence access
models.py       # persistence entities
schemas.py      # request/response/input/output DTOs
enums.py        # documented discrete values
errors.py       # domain codes connected to the unified error system
```

Do not create empty layers merely to satisfy the skeleton.

Backend implementation must preserve these core rules from `BACKEND_CORE_RULES.en.md`:

- API handlers validate transport concerns, delegate once, and return the unified response. Business rules, SQL, external calls, and transaction orchestration do not belong in API handlers.
- Use one dedicated adapter for each external system (MinerU, LLM provider, DOCX export). Authentication, timeouts, bounded retries, protocol models, and call logging converge in that adapter; domains depend on its interface.
- Request DTOs, persistence entities, response views, and import/export models are separate. Never expose ORM entities directly.
- Stable master identifiers such as user, project, source-file, outline-node, chapter, and job IDs are created once and referenced explicitly.
- Workflow data uses main records, detail records, and append-only step/event records. Never represent a transition only by updating one status field.
- Enumerate status, type, source, and job-kind values. Define and test transition tables centrally.
- Keep derived progress/statistics separate from transactional source records.
- Store data according to its nature: SQLite for transactions and state; files for originals/Markdown/exports. Do not force large documents into relational columns.
- Use parameterized queries. Dynamic columns or sort fields require allowlists.
- Permissions have three independent layers: authentication, functional scope, and project/data scope. Narrow queries and re-check target ownership before writes, exports, and deletes.
- Anonymous endpoints, CORS/Origin changes, callbacks, and new external entry points are security-surface changes and require separate review.
- Every write has audit data and idempotency/duplicate-submit protection.
- Secrets come from environment/secret injection or encrypted DB fields, never source files or frontend bundles.
- Use one response envelope and one error-code system. Do not leak stack traces or swallow exceptions.
- Long, retryable parsing, generation, and export operations run as queryable Jobs, not blocking API requests.
- Attachments use two-phase temporary upload and formal promotion after the business transaction succeeds.
- External parse/LLM results remain provisional until the required user confirmation or save gate makes them formal.
- Templates, migrations, configuration inventories, Job inventories, and recovery procedures are deliverables equal to code.
- Comments are written in Chinese and explain business turning points. Avoid line-by-line translation, reviewer-facing comments, decorative banners, and ownerless TODOs.
- Use a consistent action verb set for common operations such as list, detail, create, update, archive, import, export, request, and delete. Do not invent synonyms per domain.
- Reuse an existing project convention before introducing an abstraction. Extract shared code only after a real repeated pattern exists.
- Avoid redundant guards on trusted internal calls, unreachable branches, and catch-and-rethrow blocks that add no semantics.
- **LLM 文本输出解析统一走 `api/app/integrations/llm/json_util.py`**（`extract_json_object` / `extract_json_array`）。禁止在域内复制 `_extract_json_object` 类实现（历史 4 处复制已收敛）；新增解析入口一律复用并带 `kind` 语义文案。
- Shared foundations such as response envelopes, base DTOs, middleware, auth, and global config change only in a dedicated reviewed slice.

## 9. State, Job, and File Integrity

- 写标步骤推进以服务端项目/方案状态为准；前端本地 Mock 门禁仅用于演示，联调后必须替换。
- 推荐步骤状态（可按专项方案细化）：解析确认 → 规划已保存 → 目录已保存 → 正文可导出。
- Job 类型最小集：`parse_mineru` | `parse_markdown` | `extract_structure` | `gen_plan` | `gen_outline` | `write_chapters` | `rewrite_chapter` | `export_docx`。
- Worker 以 **Job 认领租约**（lease）防止双消费者；支持有限重试；终端状态可查询。这与另一产品的 revision/G 门禁租约无关。
- 解析失败必须可走 MD 上传或手动补录，不得把用户堵死在唯一自动解析路径。
- 目录/正文保存应有明确脏检查与覆盖策略；需要回退时写历史或软策略，不静默丢数据。
- SQLite 连接启用 foreign keys、busy timeout、WAL；数据库放本机磁盘或 named volume，不放 NFS/SMB。
- 启动时应能发现「库有记录但文件缺失」类破损并让其可见。

## 10. Contract-First Frontend and API Work

The shared Pydantic / OpenAPI contract is the source for:

- committed OpenAPI snapshot（建议路径 `contracts/openapi.json`）；
- generated frontend TypeScript types：orval types-only 已建立（`web/` 下 `npm run gen:api` / `npm run check:api`，产物在 `web/src/api/generated/`；fetcher 仍用手写 `apiRequest`，不替换 client）；
- backend request/response validation；
- HTTP contract tests.

For every vertical slice:

1. define the user-visible acceptance scenario；
2. define DTOs, enums, errors, state transitions, and idempotency；
3. update OpenAPI and review the diff；
4. implement the backend use case and contract tests；
5. regenerate or update frontend types and replace mocks；
6. run the slice acceptance check.

Never maintain long-lived frontend mocks whose behavior permanently diverges from the API contract.

A contract change is incomplete unless DTOs, snapshots, callers, permission checks, error codes, and tests change together.

File uploads accept controlled multipart/streams, never arbitrary server paths. Mutating APIs should support idempotency keys where duplicate submit is harmful.

MCP tooling is **out of P0 scope**. If added later, it must call the same authenticated internal API and must not invent a second business vocabulary.

### Contract hygiene（防再犯）

- `web/src/api/generated/client/endpoints.ts` 是 orval 本地产物（orval 8 强制 target 且 client 不可关闭）：**禁止 import 它**；契约校验只以 `npm run check:api`（models diff）为准。
- **禁止用 `Omit`/`Pick` 手写重定义 generated 类型的状态字面量**（如 `Omit<ChapterPublicGenerated, 'status'> & { status: '...' }`）。generated 类型缺状态枚举时，先在 Pydantic 侧改 `StrEnum` 让 OpenAPI 产出 enum，再 `gen:api` 同步，而不是在 `api/client.ts` 复制一份字面量。
- 手写 `api/client.ts` 是唯一 fetcher；页面不得直接改用 endpoints.ts 或其他请求封装。

## 11. Frontend Design Rules

Read `DESIGN.md` before creating or changing a page.

- The product is a restrained, desktop-first B-side workbench, not a chat UI or a marketing site.
- Ant Design is the primary component system. Install and pin the stable package; do not depend on GitHub `master` or fork component source.
- Reuse official components before creating custom equivalents.
- Theme through `ConfigProvider` and Design Tokens (`web/src/styles/tokens.css`). Do not scatter unexplained colors, spacing, or radius.
- Use the Ant Design `App` context for message/modal/notification APIs.
- Default to light surfaces, 4px spacing increments, restrained borders, and clear status semantics.
- Do not add gradients-as-decoration, glass effects, neon glow, oversized KPI cards, or decorative animations.
- Keep copy dense and short; follow the no-subtitle / no-marketing-helper rules in `DESIGN.md`.
- Long-running work shows job progress and recovery actions, not fake instant success.
- Each page implements normal, loading, empty, and error states; writing steps also need gate/blocked and long-content states.
- Visually verify 1440px and 1280px widths, long Chinese text, long filenames, and mixed Chinese/English content.
- Visual baseline changes require a matching `DESIGN.md` and Token update.

### Style discipline（防再犯）

- **禁止向 `web/src/index.css` 追加页面/组件样式**（现状 4600+ 行、115 处 `!important` 已是存量债）。新样式就近放组件文件（`.module.css` 或按页 CSS 文件），并 `import`；确需全局覆盖 antd 时先评审。
- **禁止硬编码色值/尺寸**：一律 `var(--token)`；新色值先在 `web/src/styles/tokens.css` 登记（light 与 `[data-theme='dark']` 同步）再引用，值变更须同步 `DESIGN.md`。
- `!important` 仅限覆盖 antd 组件样式，且必须带中文注释说明原因；禁止 `position: fixed; z-index: 10000` 类魔法层叠值。
- 参考稿样式（如「对齐小晓」）先提炼为 Token/CSS 规则再落地，不得整段抄色值。

### Component size and reuse（防再犯）

- 单组件文件建议 **≤ 500 行**；超过必须拆分子组件、自定义 hooks 或纯函数模块（参考 `OutlineAiEditModal` 拆分先例）。
- **存量巨型文件不得继续扩大**：`WritingEntryPage.tsx`（1800+ 行）、`WritingOutlinePage.tsx`（1100+ 行）等只允许瘦身；新增逻辑走新文件。
- 页面间公共逻辑（如 `waitJobTerminal`、树遍历 `findOutlineNode`）一律收敛到 `api/client.ts` / `utils/*` 共享实现，**禁止在页面复制**（历史 `waitJob`×4、`findOutlineNode`×2 已收敛）。
- 新增导出必须被引用；发现无引用导出、整文件死代码（如 `data/mock.ts` 数据数组、`data/userProfile.ts` 类）立即删除。

## 12. Small-Step Delivery and Acceptance Gates

Historical sibling-project stages (T0–T10 / G1–G4) **do not apply** here.

**Milestone source of truth:** `docs/实施路线与缺口说明.md` §3.  
`docs/标书AI产品开发文档-技术架构.md` §11 的 M0–M7 编号与内容划分不一致时，**以实施路线为准**（架构文 §11 仅作早期草稿参考，实施前应回写对齐）。

```text
M0 骨架 → M1 鉴权/项目 → M2 AI 设置 → M3 解析 → M4 规划/目录 → M5 撰写 → M6 导出 → M7 P0 收尾
```

Implement vertical slices, not horizontal bulk layers. A normal slice includes the domain rule, persistence, API contract, frontend caller, targeted tests, and the docs needed for one demonstrable behavior.

Before coding a non-trivial slice, write:

```text
1. [change] -> verify: [narrow behavior/contract check]
2. [change] -> verify: [integration check]
3. [change] -> verify: [user-visible check]
```

A milestone is complete only when:

- the user-visible main path works；
- defined negative and boundary behaviors pass；
- contract and callers show no intentional drift；
- required migrations, config, Jobs, errors, and audit are documented；
- narrow tests and milestone acceptance pass；
- no unexplained skipped tests or manual DB edits remain；
- the final diff is limited to the milestone.

## 13. Test Discipline

Use the minimum sufficient risk-based tests:

- backend unit tests for authz, state transitions, idempotency, and job handling；
- real SQLite/file integration tests for upload, parse result persistence, and export artifacts；
- HTTP contract tests for each exposed use case；
- frontend interaction tests for critical project flows, not Ant Design internals；
- one shortest useful end-to-end path for each milestone（真实招文 PDF + MD 兜底各至少一条）。

Rules:

- define acceptance before implementation；
- add one minimal reproduction test for a defect；
- prefer table-driven cases over copied near-duplicates；
- do not test framework guarantees or unreachable states；
- coverage numbers help find gaps but never replace business acceptance；
- retries do not make a failure resolved；
- authz, job state-machine, secret handling, and formal-export tests cannot be skipped.
- **付费外部 API 节流（DeepSeek / MinerU）：** `apikey/` 下的密钥仅用于确有必要的真机联调或验收；禁止在单元/契约测试、反复试错、批量脚本或无关探索中频繁实调，以免消耗额度。默认用 mock / fake / 已落盘样例替代真实调用。确需调用 DeepSeek 时**优先使用 `deepseek-v4-flash`**，非用户明确要求不得改用更贵型号（如 `deepseek-v4-pro`）。

### Verification discipline（防再犯）

- **前端类型检查必须用 `npx tsc -p tsconfig.app.json --noEmit`（或 `npx tsc -b --noEmit`），禁止只用裸 `npx tsc --noEmit`。** 本仓库根 `tsconfig.json` 是 solution-style（`files: []` + references），裸 `tsc --noEmit` 只加载空根配置、**不编译任何源文件**，会产生假绿灯（历史上曾因此漏检误删的组件函数，靠 `vite build` 也查不出函数体内的未定义标识符）。
- 改动提交前至少跑：后端 `pytest`、前端 `tsc -p tsconfig.app.json --noEmit`、`vite build`、`npm run check:api`；说明验证手段与结果，不得以「tsc 通过」指代空检查。

## 14. Blocking and Repeated-Test-Failure Protocol

Do not respond to repeated failure by continuously adding tests and local patches.

First occurrence:

- preserve input, environment, logs, seed, and request ID；
- create a minimal stable reproduction；
- classify the failure as requirement, contract, data/sample, environment, implementation, test design, dependency, or performance.

Second occurrence of the same failure:

- stop adding tests and patches；
- re-check state transitions, transaction boundaries, contract examples, sample validity, and the most recent diff；
- document at least two adjustment options and their impact.

Before a third fix attempt:

- record the evidenced root cause；
- choose to change design, narrow the milestone, replace/isolate a dependency, revert the change, or obtain a representative sample；
- update contract, acceptance, and tests before implementation resumes.

If the same blocker remains after three consecutive turns/cycles, stop expanding the change, mark the milestone blocked, and ask for the required human decision. Never pass a milestone by adding global retries, weakening assertions, deleting failing cases, or skipping a supported platform.

A flaky non-critical test may be temporarily quarantined only with an explicit reason, responsible record, failure evidence, and exit condition. Critical tests are never quarantined.
