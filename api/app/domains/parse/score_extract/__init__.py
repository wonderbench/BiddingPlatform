"""从招文 Markdown 用 LLM 抽取评分项 / 否决项（可选增强）。

高质量档：先定位「评分/评标」章节，再按块分段喂模型并合并去重。
失败不阻断解析主路径。测试默认 mock openai_compat.chat，禁止实调付费接口。

模块划分：
- region：评分区定位、证据包、分块与评分项合并
- llm_chunks：单块 LLM 调用与成败落账
- enrich：表规则优先 + 多块 LLM 补全的结构增强入口
"""

from __future__ import annotations

from app.domains.parse.score_extract import (
    enrich as _enrich,
    llm_chunks as _llm_chunks,
    region as _region,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入；
# 被 monkeypatch 的依赖名（resolve_llm_for_user / record_usage 等）须在实际查找它的子模块上打补丁
for _mod in (_region, _llm_chunks, _enrich):
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)
