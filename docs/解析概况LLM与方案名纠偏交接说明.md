# 解析概况 LLM / 方案名纠偏 / 模型档接线 — 交接说明

分支：`feature/extract-overview-title-p0`（已合入主线时以 git 为准）  
对照背景：小晓侧工程概况 LLM 整理 + 正确方案名；本侧旧启发式堆封面、章标题误作方案名、模型三档未接线。

## 做了什么

### P0-2 方案名称 / 类型（零成本正则）

- `structure.py`：`项目名称：` / `采购内容：` 标签优先；章级标题（如「第一章…」）不再当方案名；剥 `**`。
- `biz_type` 写入 `overview`：工程关键词优先于「采购类别：服务类」；正文排斥条款里的裸「监理」不误判。
- 前端 `WritingEntryPage`：工程优先于服务；优先采用 API 返回的 `overview.biz_type`。

### P0-1 概况 LLM（quality 档）

- 新模块 `overview_extract.py`：quality 调用 LLM 整理「工程概况」Markdown；失败保留启发式，不堵流程。
- light 跳过（`overview_extract=skipped_light`），与 `score_extract` 同模式。
- `handlers`：MinerU / Markdown / 重抽结构均走 `_enrich_after_heuristic`（概况 → 评分或保留评分）。

### 模型三档接线

- UI 标准 / 旗舰 / 专家仍展示；请求带 `model_tier`。
- 后端 `PARSE_MODEL_TIER_MODEL_IDS`：**三档暂均映射 `deepseek-v4-flash`**（后续可改映射，不必改 UI）。
- Job payload 含 `model_tier` + `model_ref`；评分 / 概况 LLM 共用该 ref。

### P0-3 存量重抽

- `POST .../parse-result/re-extract` 可带 `ParseReExtractRequest`（默认 light）。
- light 回填：更新标题 / toc / boq；**若概况已是 LLM（`summary_source=llm`）则保留**，避免脚本误覆盖。
- 脚本 `scripts/re_extract_structure_backfill.py`：全库 light 批处理。
- 样例项目 `3a7d7671` 已实测：title=`2026年黄埭镇道路养护服务`，biz=`工程`，toc=16，boq≈25k，概况 `summary_source=llm`；项目表 title/biz 已同步。

### 契约与测试

- OpenAPI + orval：`model_tier`、`ParseReExtractRequest`。
- 单测：`test_structure_title_biz.py`、`test_overview_extract.py`（mock）、`test_re_extract_structure` 概况保留。

## 没做什么 / 边界

| 项 | 说明 |
|----|------|
| 三档真实分模型 | 未接不同价位型号；仅 flash，后续改 `PARSE_MODEL_TIER_MODEL_IDS` |
| 评分单窗口 80k | 未改；截断问题仍在，属下一刀 |
| 概况 LLM 多窗/分段 | 单窗约 50k + 锚点；非小晓级全量精读 |
| light 批处理跑概况 LLM | 故意不跑；quality 需显式请求（控费） |
| 前端「重抽」按钮默认 | 仍默认 light；未加 quality 二次确认 UI |
| 评分多窗 / 清单结构化表格 | 未做 |
| 自动改 `projects.title` 于每次解析 | 仅样例库手工同步；正式路径仍以确认/保存写回为准 |

## 运维注意

- **Worker 无热更新**：改 handlers 后须重启 `python -m app.worker`。
- 真机概况 LLM 会消耗 flash 额度；单测一律 mock。
- light 全库脚本可重复跑；有 LLM 概况的项目不会被抹掉。

## 建议验收

1. 打开 `3a7d7671` 提取页：方案名正确、类型工程、目录约 16 条、有清单、概况为结构化「工程概况」而非封面堆叠。
2. 新项目 quality + 任选模型档：Job payload 含 `model_tier`/`model_ref`，概况与评分走 flash。
3. 「重抽目录/清单」后评分仍在；若已有 LLM 概况则概况仍在。

## 验证记录（本机）

```text
uv run pytest tests/test_structure_title_biz.py tests/test_overview_extract.py \
  tests/test_re_extract_structure.py tests/test_score_window.py tests/test_openapi_snapshot.py -q
# 14 passed
```
