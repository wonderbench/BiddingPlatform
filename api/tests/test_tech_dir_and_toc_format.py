"""技术标目录模板要求 / 已有目录清洗（零 LLM）。"""

from __future__ import annotations

from app.domains.parse.structure import extract_structure_from_markdown
from app.domains.parse.toc_format import format_existing_toc_heuristic


def test_tech_dir_heuristic_extracts_required_chapters() -> None:
    md = """# 第一章邀请函

正文。

# 第二章投标人须知

技术标应包括以下内容：

1、总体服务方案
2、质量与安全保证措施
3、人员与设备配置
4、应急预案

## 13.4 资格审查材料

1、营业执照
2、授权委托书

# 第六章评分标准
"""
    result = extract_structure_from_markdown(md)
    ov = result["overview"]
    # 招文总目录仍是章级 TOC
    assert "第一章邀请函" in ov["toc"]
    tech = ov["tech_dir"]
    assert "总体服务方案" in tech
    assert "质量与安全保证措施" in tech
    assert "人员与设备配置" in tech
    # 资格材料噪声应过滤
    assert not any("营业执照" in t for t in tech)
    assert not any("授权委托" in t for t in tech)


def test_tech_dir_empty_when_no_requirement_block() -> None:
    md = """**总目录**

第一章投标邀请函\t3
第二章投标人须知\t8

# 第一章投标邀请函

1、总预算金额。
"""
    result = extract_structure_from_markdown(md)
    assert result["overview"]["toc"]
    assert result["overview"]["tech_dir"] == []


def test_format_existing_toc_heuristic_strips_pages() -> None:
    pasted = """第一章 工程概况及编制依据\t1
  第一节 工程概况\t2
第二章 总体施工部署\t5

杂讯行太长了""" + ("x" * 200) + """

第三章 质量保证措施
"""
    toc = format_existing_toc_heuristic(pasted)
    assert any("工程概况及编制依据" in t for t in toc)
    assert any("总体施工部署" in t for t in toc)
    assert any("质量保证措施" in t for t in toc)
    assert all(len(t.strip()) <= 120 for t in toc)
