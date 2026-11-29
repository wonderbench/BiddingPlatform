"""评分 HTML 表包：规则拆行 + 四分类 + 分值合计验真。

优先消费 MinerU 保留的 <table>，避免 LLM 整表重抄。
分类：quote / business / tech / other（目录只取 tech）。

认表策略（通用性）：
1. 关键词别名：因素列 + 分值列（含最大值/满分/权重等）
2. 结构信号：多行末列含数字、首列短标题样因素名
3. accepted / accepted_partial：满分验真失败时仍保留可用行

模块划分：
- common：常量、分类与表头/分值共用小工具
- tables：HTML 表规则拆行与技术分类标题
- prose：正文散列评分项抽取、润色与合并
"""

from __future__ import annotations

from app.domains.parse.score_table import (
    common as _common,
    prose as _prose,
    tables as _tables,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入
for _mod in (_common, _tables, _prose):
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)
