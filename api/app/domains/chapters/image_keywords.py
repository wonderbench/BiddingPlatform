"""Step4 插图关键词：LLM 提示词拼装与结果清洗。"""

from __future__ import annotations

from app.integrations.llm.base import ChatMessage
from app.integrations.llm.json_util import extract_json_object

KEYWORD_LIMIT = 16
KEYWORD_MAX_LEN = 16


def build_image_keywords_messages(
    *,
    node_title: str,
    path_titles: str,
    content_excerpt: str,
) -> list[ChatMessage]:
    excerpt = (content_excerpt or "").strip()
    if len(excerpt) > 3000:
        excerpt = excerpt[:3000] + "…"
    system = (
        "你是投标技术方案写作助手。根据章节标题与正文摘录，生成用于检索图库的中文关键词。"
        "只输出 JSON 对象：{\"keywords\":[\"词1\",\"词2\",...]}。"
        f"关键词 4～{KEYWORD_LIMIT} 个，每个 2～{KEYWORD_MAX_LEN} 字，偏仪器/设备/工艺/场景名词，"
        "不要句子、不要序号、不要 Markdown。"
    )
    user = (
        f"## 目录路径\n{path_titles or node_title}\n\n"
        f"## 当前节点标题\n{node_title}\n\n"
        f"## 正文摘录\n{excerpt or '（暂无正文）'}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def parse_image_keywords(text: str) -> list[str]:
    data = extract_json_object(text, kind="插图关键词")
    raw = data.get("keywords")
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        kw = str(item).strip().replace("\n", "")
        if len(kw) < 2 or len(kw) > KEYWORD_MAX_LEN:
            continue
        if kw in seen:
            continue
        seen.add(kw)
        out.append(kw)
        if len(out) >= KEYWORD_LIMIT:
            break
    return out
