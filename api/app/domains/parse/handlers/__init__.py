"""解析 Job 处理器包：对外保持 ``app.domains.parse.handlers`` 的原有名称。

模块划分：
- sidecar：LLM 抽取并行度与旁路会话
- postprocess：结构后处理、阶段检查点与结果发布
- enrich：启发式抽取后的 LLM 增强编排
- jobs：parse_markdown / extract_structure / parse_mineru 处理器
"""

from __future__ import annotations

from app.domains.parse.handlers import (
    enrich as _enrich,
    jobs as _jobs,
    postprocess as _postprocess,
    sidecar as _sidecar,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入；
# 被 monkeypatch 的依赖名须在实际查找它的子模块上打补丁
for _mod in (_sidecar, _postprocess, _enrich, _jobs):
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)
