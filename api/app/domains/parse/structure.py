"""Markdown 轻量结构化：标题 / 概况 / 目录（toc）与条款噪声分离。

目录优先采用文档自带「总目录/目录」列表；否则取 ATX 真标题。
条款序号（1. / 一、）进 clauses，避免淹没章节目录。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.boq_extract import extract_boq_from_markdown, extract_boq_items
from app.domains.parse.lot_extract import extract_lots_heuristic
from app.domains.parse.tech_dir_extract import extract_tech_dir_heuristic

# 文档自带目录常见标题
_TOC_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s*)?(?:\*\*)?(?:总目录|目\s*录|目录)(?:\*\*)?\s*$"
)
# 目录行：第二章投标人须知<tab/空格>8
_NATIVE_TOC_ITEM_RE = re.compile(
    r"^"
    r"(?:[-*]\s+)?"
    r"(?P<title>第[一二三四五六七八九十百千零〇两\d]+[章节篇].+?)"
    r"(?:\s{2,}|\t)+"
    r"(?P<page>\d+)\s*$"
)
# 宽松：无页码的「第X章…」独占行（含 Markdown 列表）
_NATIVE_TOC_LOOSE_RE = re.compile(
    r"^(?:[-*]\s+)?(?P<title>第[一二三四五六七八九十百千零〇两\d]+[章节篇]\S.*)$"
)
# ATX 标题
_ATX_RE = re.compile(r"^(#{1,3})\s+(.+)$")
# 正文条款序号（非标题行）
_CLAUSE_RE = re.compile(
    r"^([一二三四五六七八九十百千]+[、．.]|\d+[、．.])\s*\S+"
)
# 章级标题特征
_CHAPTER_RE = re.compile(r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]")
# 写标方案名：优先正文标签字段，避免误用「第一章…」
_LABEL_PROJECT_NAME_RE = re.compile(
    r"(?:项目名称|采购内容|采购项目名称)\s*[：:]\s*[《「]?([^\n《」》]{4,80})"
)
_LABEL_BIZ_RE = re.compile(r"采购类别\s*[：:]\s*([^\n]{2,20})")
# 工程类别启发式（细类优先；裸「施工/工程」不足以判道路工程）
_MAINTENANCE_HINT_RE = re.compile(r"养护")
_BRIDGE_TUNNEL_HINT_RE = re.compile(r"桥梁|隧道")
_MUNICIPAL_HINT_RE = re.compile(r"市政|管网|排水|环卫|绿化|给水|污水")
_BUILDING_HINT_RE = re.compile(r"房建|建筑|装修|房屋|住宅|办公楼")
_ROAD_HINT_RE = re.compile(r"公路|道路|路面|路基")
_SUPERVISION_HINT_RE = re.compile(r"工程监理|监理服务|监理项目|招标代理监理")
_TESTING_HINT_RE = re.compile(r"检测|试验检测")
_MONITORING_HINT_RE = re.compile(r"监测")
# 子型判定用「服务形态」短语，避免采购人名「监测中心」或排斥条款「检测等服务」误触发
_TESTING_SERVICE_RE = re.compile(r"试验检测|检测服务|检测项目|检测工程")
_MONITORING_SERVICE_RE = re.compile(r"监测服务|监测项目|监测工程")
_SUPERVISION_SERVICE_RE = re.compile(r"监理服务|工程监理|监理项目")


def extract_structure_from_markdown(text: str, source_name: str | None = None) -> dict[str, Any]:
    """从 Markdown 抽最小结构，供后续规划步骤使用。"""
    lines = [ln.rstrip() for ln in text.splitlines()]
    title = _project_title(text, lines, source_name)
    guessed = _guess_biz_type(text, title)
    toc, toc_source = _resolve_toc(lines)
    clauses = _extract_clauses(lines, toc)
    # 概况取前若干自然段，避免只剩文首碎片
    overview_paras = _overview_paragraphs(lines, limit=40)
    boq_text = extract_boq_from_markdown(text)
    boq_items = extract_boq_items(text)
    tech_dir, tech_meta = extract_tech_dir_heuristic(text)
    lot_meta = extract_lots_heuristic(text)
    lots = list(lot_meta.get("lots") or [])

    overview = {
        "title": title,
        "summary": "\n".join(overview_paras) if overview_paras else title,
        # sections 与 toc 对齐：兼容旧前端只读 sections（招文总目录）
        "sections": toc,
        "toc": toc,
        # 技术标目录模板要求（与 toc 分离；对齐小晓 techRequireDir）
        "tech_dir": tech_dir,
        "tech_dir_source": tech_meta.get("tech_dir_source"),
        "clauses": clauses,
        # 双写：detected_* 为主建议字段；biz_type 别名供过渡期前端兼容
        "detected_biz_type": guessed["biz_type"],
        "detected_biz_subtype": guessed["biz_subtype"],
        "biz_confidence": guessed["confidence"],
        "biz_evidence": guessed["evidence"],
        "biz_type": guessed["biz_type"],
        "source_name": source_name,
        # 多标段：识别结果；selected_lot_id 由用户选择后写入（L1）
        "lots": lots,
        "lot_rules": lot_meta.get("lot_rules"),
        "selected_lot_id": None,
    }
    quality = {
        "source": "markdown_heuristic",
        "section_count": len(toc),
        "clause_count": len(clauses),
        "toc_source": toc_source,
        "boq_chars": len(boq_text),
        "boq_item_count": len(boq_items),
        "tech_dir_count": len(tech_dir),
        "lot_count": len(lots),
        "lot_source": lot_meta.get("lot_source"),
        "char_count": len(text),
        "notes": "轻量启发式抽取；评分项/否决项/技术标目录要求可由 LLM 增强或手动补录",
    }
    quality.update({k: v for k, v in tech_meta.items() if k != "tech_dir_source"})
    return {
        "overview": overview,
        "scores": [],
        "veto": [],
        "boq": boq_text or None,
        "boq_items": boq_items,
        "quality": quality,
    }


def _clean_title(raw: str) -> str:
    """剥 Markdown/HTML 粗体残渣与内联标签。"""
    s = raw.strip()
    s = re.sub(r"</?strong>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\*\*", "", s)
    s = re.sub(r"</?[^>]+>", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _is_chapter_like_title(title: str) -> bool:
    t = title.strip()
    if _CHAPTER_RE.search(t):
        return True
    if re.match(r"^第.+[章节篇]", t):
        return True
    return False


def _project_title(text: str, lines: list[str], source_name: str | None) -> str:
    """方案名：项目名称/采购内容标签 > 非章级标题 > 源文件名。"""
    for m in _LABEL_PROJECT_NAME_RE.finditer(text[:20000]):
        candidate = _clean_title(m.group(1))
        # 去掉尾部标点与过长噪声
        candidate = re.sub(r"[。；;]+$", "", candidate).strip()
        if 4 <= len(candidate) <= 60 and not _is_chapter_like_title(candidate):
            return candidate

    heading = _first_heading(lines)
    if heading and not _is_chapter_like_title(heading):
        return heading[:60]

    if source_name:
        stem = re.sub(r"\.[^.]+$", "", source_name).strip()
        stem = _clean_title(stem)
        if stem:
            return stem[:60]
    return "未命名招文"


def _guess_supervision_subtype(sample: str, title: str) -> str:
    """监理检测子型轻量推断。

    标题已是监理服务时默认「监理」；仅当正文出现明确的检测/监测「服务形态」
    短语才升为组合或单子型，避免采购人「监测中心」等误伤。
    """
    title_s = title or ""
    body = sample or ""
    hit_sup = bool(
        "监理" in title_s
        or _SUPERVISION_SERVICE_RE.search(title_s)
        or _SUPERVISION_SERVICE_RE.search(body[:8000])
    )
    hit_test = bool(
        _TESTING_SERVICE_RE.search(title_s) or _TESTING_SERVICE_RE.search(body[:8000])
    )
    hit_mon = bool(
        _MONITORING_SERVICE_RE.search(title_s) or _MONITORING_SERVICE_RE.search(body[:8000])
    )
    hits = sum(1 for x in (hit_sup, hit_test, hit_mon) if x)
    if hits >= 2:
        return "组合"
    if hit_test and not hit_sup:
        return "检测"
    if hit_mon and not hit_sup:
        return "监测"
    return "监理"


def _guess_biz_type(text: str, title: str) -> dict[str, Any]:
    """工程类别启发式：细类优先；返回建议值 + 轻量置信度/证据。"""
    sample = f"{title}\n{text[:12000]}"
    # 标题含监理 → 监理检测（强于养护/工程弱匹配；排斥条款中的裸「监理」不走此分支）
    if "监理" in title:
        subtype = _guess_supervision_subtype(sample, title)
        return {
            "biz_type": "监理检测",
            "biz_subtype": subtype,
            "confidence": 0.9,
            "evidence": [f"项目名称含监理（子型建议：{subtype}）"],
        }
    if _MAINTENANCE_HINT_RE.search(sample):
        return {
            "biz_type": "道路养护",
            "biz_subtype": None,
            "confidence": 0.86,
            "evidence": ["正文或标题含养护"],
        }
    if _BRIDGE_TUNNEL_HINT_RE.search(sample):
        return {
            "biz_type": "桥梁隧道",
            "biz_subtype": None,
            "confidence": 0.84,
            "evidence": ["正文或标题含桥梁/隧道"],
        }
    if _MUNICIPAL_HINT_RE.search(sample):
        return {
            "biz_type": "市政工程",
            "biz_subtype": None,
            "confidence": 0.82,
            "evidence": ["正文或标题含市政/管网等关键词"],
        }
    if _BUILDING_HINT_RE.search(sample):
        return {
            "biz_type": "房建工程",
            "biz_subtype": None,
            "confidence": 0.82,
            "evidence": ["正文或标题含房建/建筑等关键词"],
        }
    if _SUPERVISION_HINT_RE.search(sample):
        subtype = _guess_supervision_subtype(sample, title)
        return {
            "biz_type": "监理检测",
            "biz_subtype": subtype,
            "confidence": 0.8,
            "evidence": [f"正文含监理服务类表述（子型建议：{subtype}）"],
        }
    if _ROAD_HINT_RE.search(sample):
        return {
            "biz_type": "道路工程",
            "biz_subtype": None,
            "confidence": 0.78,
            "evidence": ["正文或标题含公路/道路/路面/路基"],
        }
    m = _LABEL_BIZ_RE.search(sample)
    if m:
        label = _clean_title(m.group(1))
        if "养护" in label:
            return {
                "biz_type": "道路养护",
                "biz_subtype": None,
                "confidence": 0.75,
                "evidence": [f"采购类别标签：{label}"],
            }
        if "市政" in label:
            return {
                "biz_type": "市政工程",
                "biz_subtype": None,
                "confidence": 0.75,
                "evidence": [f"采购类别标签：{label}"],
            }
        if "监理" in label:
            return {
                "biz_type": "监理检测",
                "biz_subtype": "监理",
                "confidence": 0.75,
                "evidence": [f"采购类别标签：{label}"],
            }
        # 裸「工程/服务」等泛词不足以判道路工程
    return {
        "biz_type": "其他",
        "biz_subtype": None,
        "confidence": 0.4,
        "evidence": ["未匹配到明确工程细类关键词"],
    }


def _first_heading(lines: list[str]) -> str | None:
    for ln in lines:
        m = _ATX_RE.match(ln.strip())
        if m:
            return _clean_title(m.group(2))
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("```"):
            return _clean_title(s)[:120]
    return None


def _resolve_toc(lines: list[str]) -> tuple[list[str], str]:
    """优先文档自带 TOC，并用 ATX 章级/格式小节补洞。"""
    native = _native_toc(lines)
    atx = _atx_toc(lines)
    atx_chapters = [t for t in atx if _CHAPTER_RE.search(t)]
    atx_sections = [t for t in atx if t not in atx_chapters]

    if len(native) >= 3:
        # 原生 TOC 偶发漏章（如仅剩页码），用 ATX 章级补齐
        toc = _fill_missing_chapters(native, atx_chapters)
        # 追加格式小节（授权委托书等），便于「按已有目录生成」
        for sec in atx_sections:
            if sec not in toc:
                toc.append(sec)
        return _dedupe_near_toc(_dedupe(toc))[:40], "native"

    if atx:
        return _dedupe_near_toc(atx), "atx"
    if native:
        return _dedupe_near_toc(native), "native_sparse"
    return [], "empty"


def _chapter_key(title: str) -> str | None:
    m = re.search(r"第([一二三四五六七八九十百千零〇两\d]+)[章节篇]", title)
    return m.group(1) if m else None


def _fill_missing_chapters(native: list[str], atx_chapters: list[str]) -> list[str]:
    keys = {_chapter_key(n) for n in native}
    keys.discard(None)
    missing = [c for c in atx_chapters if _chapter_key(c) not in keys]
    if not missing:
        return list(native)
    # 缺章按 ATX 出现序插到对应位置之前：简化为「缺章在前 + 原生列表」再去重保序
    return _dedupe(missing + list(native))


def _native_toc(lines: list[str]) -> list[str]:
    """从「总目录/目录」块解析章节列表。"""
    start: int | None = None
    for i, ln in enumerate(lines):
        cleaned_head = _clean_title(ln)
        if cleaned_head in {"总目录", "目录", "目 录"} or _TOC_HEADING_RE.match(cleaned_head):
            start = i + 1
            break

    if start is None:
        return []

    titles: list[str] = []
    blank_streak = 0
    for ln in lines[start : start + 80]:
        s = ln.strip()
        if not s:
            blank_streak += 1
            if titles and blank_streak >= 3:
                break
            continue
        blank_streak = 0
        if s.startswith("```") or _ATX_RE.match(s):
            break
        # 先匹配目录行再清洗：_clean_title 会把 \t 压成单空格，破坏页码分隔
        m = _NATIVE_TOC_ITEM_RE.match(s)
        if not m:
            m = _NATIVE_TOC_ITEM_RE.match(re.sub(r"[ \t]+", "\t", s))
        if m:
            titles.append(_clean_title(m.group("title")))
            continue
        cleaned = _clean_title(s)
        if re.fullmatch(r"\d+", cleaned):
            continue
        m2 = _NATIVE_TOC_LOOSE_RE.match(cleaned)
        if m2:
            # 松匹配若尾部粘了页码，剥掉
            title = re.sub(r"\s+\d+$", "", _clean_title(m2.group("title"))).strip()
            titles.append(title)
            continue
        if titles:
            break
    return _dedupe(titles)[:40]


def _atx_toc(lines: list[str]) -> list[str]:
    """ATX 真标题：章级 + 格式小节（## 序号），不含正文条款噪声。"""
    titles: list[str] = []
    for ln in lines:
        m = _ATX_RE.match(ln.strip())
        if not m:
            continue
        level = len(m.group(1))
        title = _clean_title(m.group(2))
        if not title:
            continue
        if level == 1 or _CHAPTER_RE.search(title):
            titles.append(title)
            continue
        # ## / ###：保留「N、xxx」格式小节与「第N节」（不含「13.条款」式须知标题）
        if level <= 2 and (
            re.match(r"^\d+、", title)
            or re.match(r"^（\d+）", title)
            or re.match(r"^第.+节", title)
            or "一览表" in title
            or "委托书" in title
            or "声明函" in title
            or "投标函" in title
        ):
            titles.append(title)
    return _dedupe(titles)[:40]


def _extract_clauses(lines: list[str], toc: list[str]) -> list[str]:
    """正文条款序号，排除已入 toc 的标题。"""
    toc_set = set(toc)
    out: list[str] = []
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#") or s.startswith("```") or s.startswith("<"):
            continue
        if not _CLAUSE_RE.match(s):
            continue
        cleaned = _clean_title(s)[:120]
        if cleaned in toc_set:
            continue
        # 排除过长正文（条款标题通常较短）
        if len(cleaned) > 80:
            continue
        out.append(cleaned)
    return _dedupe(out)[:80]


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for t in items:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _toc_core(title: str) -> str:
    """目录近重复比对用：去掉序号前缀与「（第__标段）」变体。"""
    s = re.sub(r"^\d+、", "", title)
    s = re.sub(r"（第[_＿\s]*标段）", "", s)
    s = re.sub(r"\s+", "", s)
    return s


def _dedupe_near_toc(titles: list[str]) -> list[str]:
    """合并近似重复目录项（如「7、一览表」与「一览表（第__标段）」）。"""
    out: list[str] = []
    cores: list[str] = []
    for t in titles:
        if not t:
            continue
        c = _toc_core(t)
        if not c:
            continue
        dup_idx = next(
            (i for i, x in enumerate(cores) if c == x or c in x or x in c),
            None,
        )
        if dup_idx is None:
            out.append(t)
            cores.append(c)
            continue
        # 保留带「N、」序号的版本
        existing = out[dup_idx]
        prefer_new = bool(re.match(r"^\d+、", t)) and not re.match(r"^\d+、", existing)
        if prefer_new:
            out[dup_idx] = t
            cores[dup_idx] = c
    return out


def _overview_paragraphs(lines: list[str], limit: int = 8) -> list[str]:
    paras: list[str] = []
    buf: list[str] = []
    for ln in lines:
        s = ln.strip()
        if not s:
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        if s.startswith("#") or s.startswith("```"):
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        # 跳过大段 HTML 表，避免概况被表格撑爆
        if s.startswith("<table") or s.startswith("<tr") or s.startswith("<td"):
            continue
        buf.append(_clean_title(s) if ("**" in s or "<" in s) else s)
        if len(paras) >= limit:
            break
    if buf and len(paras) < limit:
        paras.append(" ".join(buf))
    return paras[:limit]
