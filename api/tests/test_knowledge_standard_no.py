"""标准编号抽取与两侧同形归一化。"""

import pytest

from app.domains.knowledge.matching import _extract_standard_nos, _normalize_for_standard


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("按 GB 50204-2015 验收", ["GB50204-2015"]),
        ("按 GB50204-2015 验收", ["GB50204-2015"]),
        ("按 ＧＢ 50204—2015 验收", ["GB50204-2015"]),
        ("gb/t 50326-2017", ["GB/T50326-2017"]),
        ("GB／T　50326－2017", ["GB/T50326-2017"]),
        ("依据 JTG F80/1-2017 公路工程", ["JTGF80/1-2017"]),
        ("JTG F80/2-2017", ["JTGF80/2-2017"]),
        ("CJJ 1-2008 与 GB 50204-2015", ["CJJ1-2008", "GB50204-2015"]),
        ("无标准编号的章节", []),
    ],
)
def test_extract_standard_nos_normalizes_identity(text: str, expected: list[str]) -> None:
    assert _extract_standard_nos(text) == expected


@pytest.mark.parametrize(
    "chunk_text",
    ["执行 GB 50204-2015 规定", "执行 GB50204-2015 规定", "执行 ＧＢ　50204—2015 规定", "执行 gb 50204-2015"],
)
def test_chunk_side_normalization_matches_query_side(chunk_text: str) -> None:
    std = _extract_standard_nos("GB 50204-2015")[0]
    assert std in _normalize_for_standard(chunk_text)
