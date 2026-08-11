"""评分 HTML 表规则拆行 + 四分类（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.score_table import (
    extract_prose_score_items,
    parse_score_tables,
    tech_titles_from_rows,
)
from tests.fixtures.parse_snippets import SCORE_TABLE_MD


def test_sample_score_table_classifies_10_24_66() -> None:
    result = parse_score_tables(SCORE_TABLE_MD)
    check = result["sum_check"]
    assert result["accepted"] is True
    assert check["quote"] == 10
    assert check["business"] == 24
    assert check["tech"] == 66
    assert check["ok"] is True
    tech = tech_titles_from_rows(result["rows"])
    assert len(tech) == 7
    assert "监理服务总体方案" in tech
    assert "人员配置方案" not in tech


def test_score_table_merges_continuation_row() -> None:
    """MinerU 跨页拆表：前列空、细则续写 → 并入上一条 detail。"""
    md = """
## 评分细则

<table>
<tr><td>评分因素</td><td>分值</td><td>评分细则</td></tr>
<tr><td>项目组成员</td><td>10</td><td>团队中有高级职称人员，（除项目</td></tr>
<tr><td></td><td></td><td>负责人外），每提供1人得2分。</td></tr>
<tr><td>项目成果</td><td>8</td><td>成果形式十分准确到位、内容非常全面且具有很强可操</td></tr>
<tr><td></td><td></td><td>作性，得8分；未提供不得分。</td></tr>
</table>
"""
    result = parse_score_tables(md)
    by_name = {r["name"]: r for r in result["rows"]}
    assert "项目组成员" in by_name
    detail = by_name["项目组成员"]["detail"]
    assert "除项目" in detail and "负责人外" in detail
    assert by_name["项目组成员"]["points"] == 10
    assert "可操作" in by_name["项目成果"]["detail"]
    assert len(result["rows"]) == 2


def test_score_table_accepts_max_min_columns() -> None:
    """「最大值/最小值」表头应被认作评分表。"""
    md = """
## 详细评审

<table>
<tr><td>评审项目</td><td>最大值</td><td>最小值</td></tr>
<tr><td>检测实施方案</td><td>24.00</td><td>0</td></tr>
<tr><td>质量保证措施</td><td>18.00</td><td>0</td></tr>
<tr><td>类似业绩</td><td>10.00</td><td>0</td></tr>
<tr><td>报价得分</td><td>10.00</td><td>0</td></tr>
<tr><td>人员配置</td><td>20.00</td><td>0</td></tr>
<tr><td>进度控制</td><td>18.00</td><td>0</td></tr>
</table>
"""
    result = parse_score_tables(md)
    assert result["table_count"] >= 1
    assert result["row_count"] >= 5
    assert result["accepted"] or result["accepted_partial"]
    names = {r["name"] for r in result["rows"]}
    assert "检测实施方案" in names
    by_name = {r["name"]: r for r in result["rows"]}
    assert by_name["检测实施方案"]["points"] == 24.0


def test_three_col_score_detail_not_treated_as_max_min() -> None:
    """经典「因素|分值|细则」不得因细则含数字被改成评分区间。"""
    md = """
## 评分标准

<table>
<tr><td>评分因素</td><td>分值</td><td>评分细则</td></tr>
<tr><td>技术方案</td><td>20</td><td>优得20分；良得10分；一般得5分</td></tr>
<tr><td>进度计划</td><td>15</td><td>完整得15分；基本完整得10分</td></tr>
<tr><td>报价得分</td><td>10</td><td>按公式计分</td></tr>
<tr><td>类似业绩</td><td>20</td><td>每项5分，最高20分</td></tr>
<tr><td>质量控制</td><td>20</td><td>措施完善得20分</td></tr>
<tr><td>安全控制</td><td>15</td><td>措施完善得15分</td></tr>
</table>
"""
    result = parse_score_tables(md)
    by_name = {r["name"]: r for r in result["rows"]}
    assert by_name["技术方案"]["points"] == 20
    assert "评分区间" not in (by_name["技术方案"]["detail"] or "")
    assert "优得20分" in by_name["技术方案"]["detail"]
    assert by_name["进度计划"]["points"] == 15
    assert "完整得15分" in by_name["进度计划"]["detail"]


def test_prose_score_items_from_factor_list() -> None:
    text = """
## 评分标准

检测实施方案：24.00分
质量保证措施：18分
进度计划（10分）
"""
    rows = extract_prose_score_items(text)
    names = {r["name"]: r["points"] for r in rows}
    assert names.get("检测实施方案") == 24.0
    assert names.get("质量保证措施") == 18.0
    assert names.get("进度计划") == 10.0


def test_prose_merge_keeps_table_review_standards() -> None:
    """分值构成 + 表内评审标准合并后细则应保留原文。"""
    from app.domains.parse.score_table import merge_prose_with_table_details

    prose = [
        {
            "name": "检测实施方案",
            "points": 24.0,
            "detail": "检测实施方案：24.0分",
            "category": "tech",
            "source": "prose",
        },
        {
            "name": "其他因素-业绩",
            "points": 24.0,
            "detail": "其他因素-业绩：24.0分",
            "category": "business",
            "source": "prose",
        },
    ]
    table_rows = [
        {
            "name": "检测工作的程序与方法",
            "points": 10.0,
            "detail": "根据检测工作的程序、内容、方法等方面进行评分。",
            "section": "检测实施方案",
            "category": "tech",
            "source": "table",
        },
        {
            "name": "检测工作服务的目标及保证措施",
            "points": 9.0,
            "detail": "根据检测工作服务的目标、保证措施等方面进行评分。",
            "section": "检测实施方案",
            "category": "tech",
            "source": "table",
        },
        {
            "name": "企业业绩",
            "points": 24.0,
            "detail": "投标人满足资格条件，得基本分20分；每增加1个业绩加4分。",
            "section": "其他因素-业绩",
            "category": "business",
            "source": "table",
        },
    ]
    merged = merge_prose_with_table_details(prose, table_rows)
    names = {r["name"]: r for r in merged}
    assert "检测工作的程序与方法" in names
    assert "根据检测工作的程序" in names["检测工作的程序与方法"]["detail"]
    assert "企业业绩" in names
    assert "基本分20分" in names["企业业绩"]["detail"]
    assert "：24.0分" not in names["企业业绩"]["detail"]


def test_section_backfill_ocr_zero_child_points() -> None:
    """大类 24、子项 10/9/OCR丢分 → 回补 5。"""
    from app.domains.parse.score_table import merge_prose_with_table_details

    prose = [
        {
            "name": "检测实施方案",
            "points": 24.0,
            "detail": "检测实施方案：24分",
            "category": "tech",
            "source": "prose",
        }
    ]
    table_rows = [
        {
            "name": "检测工作的程序与方法",
            "points": 10.0,
            "detail": "根据检测工作的程序、内容、方法等方面进行综合评分。",
            "section": "检测实施方案",
            "category": "tech",
            "source": "table",
        },
        {
            "name": "检测工作服务的目标及保证措施",
            "points": 9.0,
            "detail": "根据检测工作服务的目标、保证措施等方面进行综合评分。",
            "section": "检测实施方案",
            "category": "tech",
            "source": "table",
        },
        {
            "name": "对本项目重点和难点的分析",
            "points": None,  # OCR「000」纠偏后丢失
            "detail": "根据对本项目重点和难点的分析深度进行综合评分。",
            "section": "检测实施方案",
            "category": "tech",
            "source": "table",
        },
    ]
    merged = merge_prose_with_table_details(prose, table_rows)
    by_name = {r["name"]: r for r in merged}
    assert by_name["对本项目重点和难点的分析"]["points"] == 5.0
    assert sum(float(r["points"]) for r in merged) == 24.0


def test_polish_attaches_quote_formula_and_stitches_detail() -> None:
    """评标价挂接（1）（2）公式；半截细则仅在证据区有续写时拼接。"""
    from app.domains.parse.score_table import polish_score_rows_from_markdown

    md = """
评标价确定：
（1）投标人的评标价低于评标价平均值的，且报价在评标价平均值的80%—100%之间的，评标价得分为满分；
（2）投标人的评标价低于评标价平均值的80%，评标价得分=A×投标人的评标价/（评标价平均值×80%）；

| 项目负责人 | 投标人拟委任的项目负责人具有相关专业高 级工程师职称的，加2分。 |
| 履约信誉 | 信用分计算。 |
依据苏交规〔2019〕3号文有关规定执行。
"""
    rows = [
        {
            "name": "评标价",
            "points": 10.0,
            "detail": "评标价：10分",
            "category": "quote",
            "source": "prose",
        },
        {
            "name": "项目负责人",
            "points": 27.0,
            "detail": "投标人拟委任的项目负责人具有相关专业高",
            "category": "business",
            "source": "table",
            "section": "主要人员",
        },
        {
            "name": "履约信誉",
            "points": 6.0,
            "detail": "信用等级按公式计分。",
            "category": "business",
            "source": "table",
        },
    ]
    polished = polish_score_rows_from_markdown(md, rows)
    by_name = {r["name"]: r for r in polished}
    assert "评标价平均值" in by_name["评标价"]["detail"]
    assert "（1）" in by_name["评标价"]["detail"] or "(1)" in by_name["评标价"]["detail"]
    assert "级工程师" in by_name["项目负责人"]["detail"]
    assert "加2分" in by_name["项目负责人"]["detail"]
    assert "苏交规" in by_name["履约信誉"]["detail"]


def test_prose_score_from_crammed_cell_and_ocr_max() -> None:
    """宿迁类：分值构成挤在单元格；最大值 2400 纠成 24。"""
    from app.domains.parse.score_table import prose_items_look_complete

    md = """
## 评标办法前附表

<table>
<tr><td>检测实施方案:24.00分 主要人员：27.00分 其他因素-技术能力:9.00分</td>
<td>第一个信封评分分值构成： 其他因素-业绩:24.00分 其他因素-履约信誉:6.00分</td></tr>
<tr><td>第二个信封评分分值构成： 评标价：10.00分</td><td></td></tr>
</table>

<table>
<tr><td>序号</td><td>评审因素</td><td>评审标准</td><td>最大值</td><td>最小值</td></tr>
<tr><td>1</td><td>企业业绩</td><td>基本分20分</td><td>2400</td><td>2000</td></tr>
<tr><td>2</td><td>评标价</td><td></td><td>10.00</td><td>0.00</td></tr>
</table>
"""
    prose = extract_prose_score_items(md)
    assert prose_items_look_complete(prose)
    names = {r["name"]: r["points"] for r in prose}
    assert names.get("检测实施方案") == 24.0
    assert names.get("主要人员") == 27.0
    assert names.get("评标价") == 10.0

    table = parse_score_tables(md)
    by_name = {r["name"]: r for r in table["rows"]}
    assert by_name["企业业绩"]["points"] == 24.0
