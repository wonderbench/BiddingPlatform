"""章节地图：切章与角色标注（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.chapter_map import build_chapter_map, chapters_by_role, join_role_text


def test_chapter_map_labels_score_and_procurement() -> None:
    md = """
# 第一章 招标公告

某公路工程招标。

# 第二章 招标范围

服务内容：路面检测与评定。

# 1.1 项目概况

根据《招标投标法》……不得弄虚作假。

# 第三章 评标办法

<table><tr><td>评分因素</td><td>分值</td></tr><tr><td>方案</td><td>60</td></tr></table>
"""
    chapters = build_chapter_map(md)
    roles = {c["title"]: c["role"] for c in chapters}
    assert roles.get("第一章 招标公告") == "announcement"
    assert roles.get("第二章 招标范围") == "procurement"
    assert roles.get("1.1 项目概况") == "notice"
    assert roles.get("第三章 评标办法") == "score"
    score_text = join_role_text(chapters, "score")
    assert "评分因素" in score_text
    assert chapters_by_role(chapters, "procurement")
