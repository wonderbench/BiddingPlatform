"""章节撰写上下文：写作规划切片、一级方向、评分项与写作元信息提示段。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.domains.outline.chapter_titles import score_item_for_tech_body
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import resolve_scores_by_refs
from app.domains.plan.models import WritingPlan


PLAN_SLICE_LIMIT = 1200
SCORE_SECTION_LIMIT = 2500
KNOWLEDGE_CONTEXT_LIMIT = 2400
REWRITE_PRIOR_LIMIT = 6000
# 工程上下文 + 一级方向合入 plan 围栏前的总预算
ENG_PLAN_PREFIX_LIMIT = 4200


def _resolve_appellation(project, biz_role: str | None) -> str:
    raw = (getattr(project, "appellation", None) or "").strip() if project else ""
    if raw:
        return raw[:64]
    if biz_role == "监理":
        return "监理机构"
    if biz_role in ("检测", "养护"):
        return "我方"
    if biz_role == "施工":
        return "项目部"
    return "我方"


_PARAGRAPH_MODE_LABELS = {
    "plain": "普通段落",
    "titled": "小标题分段",
    "composite": "复合结构",
}
_WRITING_STYLE_LABELS = {
    "general": "通用表述",
    "data": "数据论证",
    "concise": "简洁精炼",
    "practical": "实务落地",
}


def _load_plan_md(db: Session, project_id: str) -> str:
    row = db.get(WritingPlan, project_id)
    if row is None or not row.content_md:
        return "（暂无写作规划，请结合目录标题与招文自行展开。）"
    return row.content_md.strip()


def _plan_excerpt(db: Session, project_id: str) -> str:
    """兼容入口：返回规划全文（截断由 _slice_plan_for_chapter 负责）。"""
    return _load_plan_md(db, project_id)


def _effective_score_refs(
    node: OutlineNode,
    nodes_map: dict[str, OutlineNode],
) -> list[str]:
    """叶子自身 score_refs 优先；有则只用叶子，无则取最近祖先（不整链合并）。"""
    own = OutlineRepository.loads_score_refs(node.score_refs_json) or []
    own_out = [str(r).strip() for r in own if str(r).strip()]
    if own_out:
        return own_out
    cur: OutlineNode | None = nodes_map.get(node.parent_id) if node.parent_id else None
    guard = 0
    while cur is not None and guard < 16:
        refs = OutlineRepository.loads_score_refs(cur.score_refs_json) or []
        out = [str(r).strip() for r in refs if str(r).strip()]
        if out:
            return out
        cur = nodes_map.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    return []


def _l1_outline_node(
    node: OutlineNode,
    nodes_map: dict[str, OutlineNode],
) -> OutlineNode | None:
    """沿 parent_id 找到一级章（无父或 level<=1）。"""
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parent_id = cur.parent_id
        if not parent_id:
            return cur
        if int(getattr(cur, "level", 0) or 0) <= 1:
            return cur
        parent = nodes_map.get(parent_id)
        if parent is None:
            return cur
        cur = parent
        guard += 1
    return cur


def _load_l1_direction_content(
    db: Session,
    project_id: str,
    l1_title: str,
    *,
    chapter_key: str | None = None,
) -> str:
    """按 L1 chapter_key 匹配 OutlineDirection；无 key 时才标题兜底。"""
    rows = OutlineRepository(db).list_directions(project_id)
    key = (chapter_key or "").strip()
    if key:
        for row in rows:
            if (getattr(row, "chapter_key", None) or "").strip() == key:
                return (row.content_md or "").strip()
    title = (l1_title or "").strip()
    if not title:
        return ""
    # 精确匹配优先，再宽松包含（仅旧数据无 key）
    for row in rows:
        if (row.title or "").strip() == title:
            return (row.content_md or "").strip()
    for row in rows:
        rt = (row.title or "").strip()
        if rt and (rt in title or title in rt):
            return (row.content_md or "").strip()
    return ""


def _slice_plan_for_chapter(plan_md: str, title: str, path: str) -> str:
    """截取与本章标题/路径末段相关的规划段落；无命中返回空（不回退文首）。"""
    text = (plan_md or "").strip()
    if not text:
        return text
    last_seg = path.rsplit(" / ", 1)[-1].strip() if path else ""
    needles = [n for n in (title.strip(), last_seg) if n]
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        heading_text = stripped.lstrip("#").strip()
        if any(n in heading_text for n in needles):
            chunk = "\n".join(lines[i:])
            if len(chunk) > PLAN_SLICE_LIMIT:
                return chunk[:PLAN_SLICE_LIMIT] + "\n…（规划已截断）"
            return chunk
    return ""


def _load_write_meta(raw: str | None) -> dict | None:
    """解析节点落库的 write_meta_json（可信 JSON，非 LLM 输出）。"""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _write_meta_prompt_section(meta: dict | None) -> str:
    """把节点写作设置压成短中文约束段落。"""
    if not meta:
        return ""
    lines: list[str] = []
    direction = str(meta.get("direction") or "").strip()
    if direction:
        lines.append(f"- 写作方向：{direction}")
    require = str(meta.get("require") or "").strip()
    if require:
        lines.append(f"- 必须满足：{require}")
    paragraph_mode = str(meta.get("paragraph_mode") or "").strip()
    if paragraph_mode:
        label = _PARAGRAPH_MODE_LABELS.get(paragraph_mode, paragraph_mode)
        lines.append(f"- 段落模式：{label}")
    writing_style = str(meta.get("writing_style") or "").strip()
    if writing_style:
        label = _WRITING_STYLE_LABELS.get(writing_style, writing_style)
        lines.append(f"- 文风：{label}")
    media: list[str] = []
    if meta.get("chart"):
        media.append("图表")
    if meta.get("table"):
        media.append("表格")
    if meta.get("image"):
        media.append("配图说明")
    if media:
        lines.append(f"- 内容形态：适当加入{'、'.join(media)}")
    if not lines:
        return ""
    return "## 本章写作设置\n" + "\n".join(lines)


def _chapter_score_prompt_section(
    db: Session,
    project_id: str,
    score_refs: list[str] | None,
) -> str:
    """按目录节点 score_refs 拼装本章须回应的评分点段落。"""
    if not score_refs:
        return ""
    row = db.get(ParseResult, project_id)
    if row is None:
        return ""
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        raw_scores = []
    matched = [
        item
        for item in resolve_scores_by_refs(raw_scores, score_refs)
        if score_item_for_tech_body(item)
    ]
    if not matched:
        return ""
    lines: list[str] = []
    for item in matched:
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        lines.append(f"- {item['name']}{pts_s}")
        detail = str(item.get("detail") or "").strip()
        if detail and detail != item["name"]:
            clipped = detail if len(detail) <= 500 else detail[:500] + "…"
            lines.append(f"  细则：{clipped}")
    return "## 本章须响应的评分点\n" + "\n".join(lines)


def _tech_body_score_refs(
    db: Session,
    project_id: str,
    score_refs: list[str] | None,
) -> list[str]:
    """过滤后仅保留适合技术方案正文响应的 score ref（与 prompt 段一致）。"""
    if not score_refs:
        return []
    row = db.get(ParseResult, project_id)
    if row is None:
        return list(score_refs)
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        return list(score_refs)
    matched = resolve_scores_by_refs(raw_scores, score_refs)
    keep = {str(item.get("id") or "") for item in matched if score_item_for_tech_body(item)}
    return [r for r in score_refs if str(r).strip() in keep]


def _chapter_score_names_from_body(score_body: str) -> list[str]:
    """从评分 prompt 段正文解析评分点名称（与 - name（分）行格式一致）。"""
    names: list[str] = []
    for line in (score_body or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        name = stripped[2:].strip()
        if "（" in name and name.endswith("分）"):
            name = name[: name.rfind("（")].strip()
        if name:
            names.append(name)
    return names


def _chapter_score_coverage(content: str, score_names: list[str]) -> float | None:
    """章内软覆盖率：评分名作子串命中比例；无名称时不打分。"""
    if not score_names:
        return None
    body = content or ""
    hit = sum(1 for n in score_names if n.strip() and n.strip() in body)
    return hit / len(score_names)
