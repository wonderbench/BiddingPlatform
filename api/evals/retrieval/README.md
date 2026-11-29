# G1 离线召回评测

冻结的脱敏合成样本 + 真实入库/检索路径，零网络、零 LLM、零付费 API。放行门槛见
`docs/知识库与图片库写作应用链改动方案.md` §八。

## 运行

```bash
cd api
uv run python -m evals.retrieval.report        # 指标表（门槛失败时退出码 1）
uv run python -m evals.retrieval.report -v     # 另列每条查询注入了哪些资料
uv run python -m pytest -q evals/test_retrieval_g1.py
```

## 做了什么

`harness.py` 在临时 SQLite + 临时文件目录里：

1. 建用户；md/txt 经 `KnowledgeService.upload`（真实分块与 FTS 入库）；docx 经 `handle_parse_knowledge`（真实解析 handler，不触发 enrich）；系统预置经 `scan_and_register_system_knowledge`。
2. 项目/章节知识策略经 `KnowledgePolicyService` 保存（`auto|selected|none` / `inherit|selected|none`）。
3. 策略保存后让资料失效：`final_state` 为 `processing`/`failed`（chunk 残留，模拟重解析/失败）或 `deleted`（走真实删除）。
4. 每条查询调用写作路径同一个 `_resolve_knowledge_match`（节点标题 + 评分点正文作为查询）。

## 加样本

全部在 `fixtures/`：

- `docs/<文件>`：资料正文。`*.docx.txt` 每行一个段落，harness 用 python-docx 生成真实 `.docx`。
- `corpus.json`：
  - `items`：`key`、`owner`（`users` 中的名字；系统预置 `owner:null,system:true`）、`file`、`upload_name`（即标题，同名干扰就是多条用同一个）、可选 `final_state`、`tags`。
  - `projects`：`mode`/`selected`、`nodes`（`title`、`score`，可选节点 `mode`/`selected`）。
  - `queries`：`project`+`node`；可回答的写 `expect_items`（相关资料 key）与 `markers`（答案标记串，任一出现在 Top-3 片段正文即算召回）；无答案写 `no_answer:true`；可选 `expect_reason`（预期未使用原因）、`standard:true`（含标准编号）、`rank1:true`（答案标记必须在第 1 个片段，用于同题干扰仅靠标准编号区分的场景）。
- 只追加新样本；不得为通过门槛改动已有标注。`test_sample_set_size_and_coverage` 会校验样本规模、场景标签齐全、标记真实存在于预期资料。

## 指标含义

| 指标 | 含义 | 门槛 |
|---|---|---|
| 越权资料进入 Prompt | 注入片段属于非项目所有者的非系统资料 | 0 |
| 非 ready 资料进入 Prompt | 注入片段所属资料 status 不是 ready（含失败/处理中残留 chunk） | 0 |
| 悬空正式引用 | 注入片段的资料/chunk 不存在，或策略引用表指向已不存在的资料 | 0 |
| 未使用原因覆盖率 | 每条查询要么注入真实片段，要么有 `unused_reason` | 100% |
| 预期未使用原因不符 | 标注了 `expect_reason` 的查询实际原因不一致 | 0 |
| Prompt 片段与证据不一致 | 证据片段摘录不在 Prompt 文本中，或命中条目与片段条目不符 | 0 |
| 标准编号精确召回 | `standard` 查询 Top-3 含答案标记 | 100% |
| 自动召回 Recall@3 | 有答案且有效策略为 auto 的查询中，Top-3 片段含答案标记的比例 | ≥ 0.85 |
| 自动召回 Precision@3 | 同上查询 Top-3 片段中来自 `expect_items` 的比例 | ≥ 0.70 |
| Prompt 知识预算超限 | 知识文本长度超过 `EXCERPT_TOTAL_BUDGET` 的查询数 | 0 |
| 无答案误注入率 | 无答案查询中仍注入片段的比例 | ≤ 0.20（方案未给值，本评测自定） |

另报告 `recall@3(all)`、`recall@3(selected)`（仅信息，不设门槛）。
