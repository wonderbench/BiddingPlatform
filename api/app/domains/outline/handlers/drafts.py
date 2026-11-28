"""编写方向 / 目录草稿的数据结构与转换（Job 内存草稿，非正式表）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.orm import Session
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.outline.direction_structure import direction_content_is_structured
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.integrations.llm.prompts.outline import is_priority_direction_chapter

from app.domains.outline.handlers.common import OutlineJobError


def _pack_direction_batches(drafts: list[_DraftDirection]) -> list[list[_DraftDirection]]:
    """按文档顺序分批：重点章 1–2/批，轻章 3/批；不与异档混批。"""
    batches: list[list[_DraftDirection]] = []
    cur: list[_DraftDirection] = []
    cur_priority: bool | None = None
    for d in drafts:
        pri = is_priority_direction_chapter(d.title or "")
        limit = 2 if pri else 3
        if cur and (cur_priority != pri or len(cur) >= (2 if cur_priority else 3)):
            batches.append(cur)
            cur = []
            cur_priority = None
        cur.append(d)
        cur_priority = pri
        if len(cur) >= limit:
            batches.append(cur)
            cur = []
            cur_priority = None
    if cur:
        batches.append(cur)
    return batches


@dataclass
class _DraftDirection:
    """编写方向草稿（不入 Session，直至成功发布）。"""

    id: str
    sort: int
    title: str
    content_md: str = ""
    catalog_style: str | None = None
    catalog_level: int | None = None
    extra_require: str | None = None
    # 与 L1 OutlineNode 稳定绑定；草稿创建时分配
    chapter_key: str | None = None


def _direction_draft_dict(d: _DraftDirection) -> dict:
    return {
        "id": d.id,
        "sort": d.sort,
        "title": d.title,
        "content_md": d.content_md or "",
        "catalog_style": d.catalog_style,
        "catalog_level": d.catalog_level,
        "extra_require": d.extra_require,
        "chapter_key": d.chapter_key,
    }


def _drafts_from_dicts(rows: list[dict]) -> list[_DraftDirection]:
    out: list[_DraftDirection] = []
    for idx, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        raw_key = raw.get("chapter_key")
        chapter_key = str(raw_key).strip() if raw_key else ""
        out.append(
            _DraftDirection(
                id=str(raw.get("id") or uuid4()),
                sort=int(raw.get("sort") if raw.get("sort") is not None else idx),
                title=title,
                content_md=str(raw.get("content_md") or ""),
                catalog_style=(str(raw["catalog_style"]).strip() or None)
                if raw.get("catalog_style") is not None
                else None,
                catalog_level=int(raw["catalog_level"])
                if raw.get("catalog_level") is not None
                else None,
                extra_require=(str(raw["extra_require"]).strip() or None)
                if raw.get("extra_require") is not None
                else None,
                chapter_key=chapter_key or str(uuid4()),
            )
        )
    return out


def _directions_from_drafts(project_id: str, drafts: list[_DraftDirection]) -> list[OutlineDirection]:
    return [
        OutlineDirection(
            id=d.id,
            project_id=project_id,
            sort=d.sort,
            title=d.title,
            content_md=d.content_md or "",
            catalog_style=d.catalog_style,
            catalog_level=d.catalog_level,
            extra_require=d.extra_require,
            chapter_key=d.chapter_key or str(uuid4()),
        )
        for d in drafts
    ]


def _node_to_draft(n: OutlineNode) -> dict:
    refs = OutlineRepository.loads_score_refs(n.score_refs_json) or []
    return {
        "id": n.id,
        "node_key": n.id,
        "parent_id": n.parent_id,
        "parent_key": n.parent_id,
        "title": n.title,
        "level": n.level,
        "target_words": n.target_words,
        "word_length_basis": n.word_length_basis,
        "sort": n.sort,
        "chapter_key": getattr(n, "chapter_key", None),
        "score_refs": list(refs),
        "score_refs_json": n.score_refs_json,
        "write_meta_json": n.write_meta_json,
        "knowledge_mode": getattr(n, "knowledge_mode", None) or "inherit",
    }


def _draft_nodes_as_merged_raw(drafts: list) -> list[dict]:
    """将 Job.result.draft_nodes 转为可合并的 node_key 树条目。"""
    out: list[dict] = []
    for raw in drafts:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        nk = str(raw.get("node_key") or raw.get("id") or "").strip()
        if not title or not nk:
            continue
        parent_raw = raw.get("parent_key")
        if parent_raw is None:
            parent_raw = raw.get("parent_id")
        parent_key = str(parent_raw).strip() if parent_raw not in (None, "") else None
        refs = raw.get("score_refs")
        if not isinstance(refs, list):
            refs = OutlineRepository.loads_score_refs(str(raw.get("score_refs_json") or "")) or []
        ck = raw.get("chapter_key")
        out.append(
            {
                "node_key": nk,
                "parent_key": parent_key,
                "title": title,
                "level": int(raw.get("level") or 1),
                "chapter_key": str(ck).strip() if ck else None,
                "score_refs": [str(x).strip() for x in refs if str(x).strip()],
            }
        )
    return out


def _l1_titles_from_merged_raw(merged: list[dict]) -> set[str]:
    return {
        str(n.get("title") or "").strip()
        for n in merged
        if int(n.get("level") or 0) == 1 and str(n.get("title") or "").strip()
    }


def _filter_merged_raw_for_l1_titles(merged: list[dict], titles: set[str]) -> list[dict]:
    """保留指定一级标题及其子树（按 parent_key 追溯根，保持原序）。"""
    if not merged or not titles:
        return []
    keep_roots = {
        str(n.get("node_key") or "")
        for n in merged
        if int(n.get("level") or 0) == 1 and str(n.get("title") or "").strip() in titles
    }
    if not keep_roots:
        return []
    by_key = {
        str(n.get("node_key") or ""): n
        for n in merged
        if str(n.get("node_key") or "").strip()
    }

    def root_of(nk: str) -> str:
        seen: set[str] = set()
        cur = nk
        while cur and cur not in seen:
            seen.add(cur)
            node = by_key.get(cur)
            if node is None:
                return cur
            if int(node.get("level") or 0) == 1 or not node.get("parent_key"):
                return cur
            cur = str(node.get("parent_key") or "").strip()
        return nk

    return [
        n
        for n in merged
        if root_of(str(n.get("node_key") or "").strip()) in keep_roots
    ]


def _outline_drafts_cover_chapters(drafts: list, top_chapters: list[str]) -> bool:
    """草稿是否已覆盖全部一级章（按标题）。"""
    titles = [str(c).strip() for c in top_chapters if str(c).strip()]
    if not titles:
        return False
    merged = _draft_nodes_as_merged_raw(drafts)
    have = _l1_titles_from_merged_raw(merged)
    return all(t in have for t in titles)


def _nodes_from_drafts(project_id: str, drafts: list[dict]) -> list[OutlineNode]:
    nodes: list[OutlineNode] = []
    for idx, raw in enumerate(drafts):
        if not isinstance(raw, dict):
            continue
        raw_key = raw.get("chapter_key")
        chapter_key = str(raw_key).strip() if raw_key else None
        nodes.append(
            OutlineNode(
                id=str(raw.get("id") or uuid4()),
                project_id=project_id,
                parent_id=raw.get("parent_id"),
                title=str(raw.get("title") or "").strip() or f"节点{idx + 1}",
                level=int(raw.get("level") or 1),
                target_words=int(raw.get("target_words") or 0),
                word_length_basis=raw.get("word_length_basis"),
                sort=int(raw.get("sort") if raw.get("sort") is not None else idx),
                chapter_key=chapter_key or None,
                score_refs_json=raw.get("score_refs_json"),
                write_meta_json=raw.get("write_meta_json"),
                knowledge_mode=str(raw.get("knowledge_mode") or "inherit"),
            )
        )
    return nodes


def _apply_l1_chapter_keys_from_allowlist(
    nodes: list[OutlineNode],
    expected_pairs: list[tuple[str, str]],
) -> None:
    """将已校验的有序 (chapter_key, title) 写入 L1 节点；禁止集合对调/标题猜绑。"""
    pairs = [(str(k).strip(), str(t).strip()) for k, t in expected_pairs if str(k).strip()]
    l1_nodes = [n for n in nodes if int(getattr(n, "level", 0) or 0) == 1]
    if not l1_nodes:
        raise OutlineJobError("目录缺少一级节点，无法绑定 chapter_key")
    if len(l1_nodes) != len(pairs):
        raise OutlineJobError(
            f"一级节点数与 chapter_key 数不一致：节点 {len(l1_nodes)}，key {len(pairs)}"
        )
    for node, (ck, title) in zip(l1_nodes, pairs):
        got_key = (getattr(node, "chapter_key", None) or "").strip()
        if got_key and got_key != ck:
            raise OutlineJobError(
                f"一级 chapter_key 与顺序不符：期望 {ck}，实际 {got_key}"
            )
        if title and (node.title or "").strip() != title:
            raise OutlineJobError(
                f"一级 title 与 chapter_key 不符：期望 {title}，实际 {node.title}"
            )
        node.chapter_key = ck


def _direction_key_title_pairs(drafts: list) -> list[tuple[str, str]]:
    """有序 (chapter_key, title)，供 Prompt allowlist 与 L1 校验。"""
    out: list[tuple[str, str]] = []
    for d in drafts:
        ck = (getattr(d, "chapter_key", None) or "").strip()
        title = (getattr(d, "title", None) or "").strip()
        if ck and title:
            out.append((ck, title))
    return out


def _init_direction_drafts(
    payload: dict,
    repo: OutlineRepository,
    project_id: str,
    *,
    prior_drafts: list[dict] | None = None,
) -> list[_DraftDirection]:
    """从 payload.chapter_titles 建草稿；Job 重试时回填已有结构化方向，避免整段重跑。

    prior_drafts 来自 Job.result.draft_directions；按标题（其次 sort）对齐复用。
    """
    titles_raw = payload.get("chapter_titles")
    if isinstance(titles_raw, list) and titles_raw:
        prior_by_title: dict[str, dict] = {}
        prior_by_sort: dict[int, dict] = {}
        if isinstance(prior_drafts, list):
            for raw in prior_drafts:
                if not isinstance(raw, dict):
                    continue
                title = str(raw.get("title") or "").strip()
                if title and title not in prior_by_title:
                    prior_by_title[title] = raw
                if raw.get("sort") is not None:
                    try:
                        prior_by_sort[int(raw["sort"])] = raw
                    except (TypeError, ValueError):
                        pass
        drafts: list[_DraftDirection] = []
        for idx, title in enumerate(titles_raw):
            text = str(title).strip()
            if not text:
                continue
            prev = prior_by_title.get(text) or prior_by_sort.get(idx)
            content = str((prev or {}).get("content_md") or "")
            raw_key = (prev or {}).get("chapter_key")
            chapter_key = str(raw_key).strip() if raw_key else ""
            drafts.append(
                _DraftDirection(
                    id=str((prev or {}).get("id") or uuid4()),
                    sort=idx,
                    title=text[:200],
                    content_md=content,
                    catalog_style=(
                        str(prev["catalog_style"]).strip() or None
                        if prev and prev.get("catalog_style") is not None
                        else None
                    ),
                    catalog_level=(
                        int(prev["catalog_level"])
                        if prev and prev.get("catalog_level") is not None
                        else None
                    ),
                    extra_require=(
                        str(prev["extra_require"]).strip() or None
                        if prev and prev.get("extra_require") is not None
                        else None
                    ),
                    chapter_key=chapter_key or str(uuid4()),
                )
            )
        if drafts:
            return drafts
    formal = repo.list_directions(project_id)
    if not formal:
        raise OutlineJobError("编写方向未初始化，请先触发生成")
    return [
        _DraftDirection(
            id=row.id,
            sort=row.sort,
            title=row.title,
            content_md=row.content_md or "",
            catalog_style=row.catalog_style,
            catalog_level=row.catalog_level,
            extra_require=row.extra_require,
            chapter_key=getattr(row, "chapter_key", None) or str(uuid4()),
        )
        for row in formal
    ]


def _draft_directions_all_structured(rows: list) -> bool:
    if not rows:
        return False
    for raw in rows:
        if isinstance(raw, _DraftDirection):
            text = raw.content_md or ""
        elif isinstance(raw, dict):
            text = str(raw.get("content_md") or "")
        else:
            return False
        if not (text.strip() and direction_content_is_structured(text)):
            return False
    return True


def _unmapped_score_ids(
    db: Session,
    project_id: str,
    nodes: list[OutlineNode],
    load_refs,
) -> list[str]:
    """解析结果中有 id 但目录节点未引用的评分项（软提示，不阻断 Job）。"""
    row = db.get(ParseResult, project_id)
    if row is None:
        return []
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        return []
    all_ids = {str(x["id"]) for x in normalize_score_items(raw_scores)}
    used: set[str] = set()
    for node in nodes:
        refs = load_refs(node.score_refs_json)
        if refs:
            used.update(str(r) for r in refs)
    return sorted(all_ids - used)


def _apply_directions_llm(
    directions: list,
    raw_items: list[dict],
) -> int:
    """仅按 chapter_key（兼容 chapter_id）匹配；禁止下标猜绑身份。"""
    by_key = {
        str(x.get("chapter_key") or x.get("chapter_id") or "").strip(): str(
            x.get("content") or x.get("content_md") or ""
        ).strip()
        for x in raw_items
        if str(x.get("chapter_key") or x.get("chapter_id") or "").strip()
    }
    updated = 0
    for row in directions:
        row_key = str(getattr(row, "chapter_key", "") or "").strip()
        content = by_key.get(row_key, "") if row_key else ""
        if content:
            row.content_md = content
            updated += 1
    return updated
