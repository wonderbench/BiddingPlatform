"""正文文风校验器——分阶段升级为硬门禁。

禁用词立即为硬错误，其余先作为预警；试点校准后再升级。
跨章重复检查不在此模块，在编译阶段 cross_chapter_review 中统一执行。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── 禁用词（硬错误，命中即报错）──

BANNED_WORDS: list[tuple[str, str]] = [
    ("\u6709\u6743\u4e3b\u4f53", "\u5e94\u5199\u5177\u4f53\u89d2\u8272"),
    ("\u786e\u8ba4\u6709\u6548\u5b8c\u6210", "\u5e94\u5199\u8ba1\u5165\u6709\u6548\u5b8c\u6210\u91cf"),
    ("\u91c7\u7528\u4e8b\u5b9e", "\u5e94\u5199\u4f9d\u636e\u68c0\u6d4b\u8bb0\u5f55"),
    ("\u51b3\u5b9a\u884c\u63a5", "\u5e94\u5199\u5de5\u5e8f\u4ea4\u63a5"),
    ("\u5e72\u51c0\u7684\u5206\u6bcd", "\u5e94\u5199\u6709\u6548\u7edf\u8ba1\u57fa\u6570"),
    ("\u5408\u6cd5\u8bc1\u636e", "\u5e94\u5199\u68c0\u6d4b\u8bb0\u5f55\u6216\u539f\u59cb\u6570\u636e"),
    ("\u6570\u91cf\u7ebf", "\u5e94\u5199\u9891\u7387\u8981\u6c42"),
    ("\u4ee3\u8868\u6027\u7ebf", "\u5e94\u5199\u4ee3\u8868\u6027\u8981\u6c42"),
    ("\u72ec\u7acb\u6027\u7ebf", "\u5e94\u5199\u72ec\u7acb\u6027\u8981\u6c42"),
    ("\u5c55\u793a\u5b9e\u529b", "\u5220\u9664\u2014\u2014\u6280\u672f\u65b9\u6848\u4e0d\u9700\u8981\u81ea\u6211\u8bc4\u4ef7"),
    ("\u4f53\u73b0\u80fd\u529b", "\u5220\u9664\u2014\u2014\u6280\u672f\u65b9\u6848\u4e0d\u9700\u8981\u81ea\u6211\u8bc4\u4ef7"),
    ("\u5c55\u793a\u4e86", "\u5220\u9664\u2014\u2014\u6280\u672f\u65b9\u6848\u4e0d\u9700\u8981\u81ea\u6211\u8bc4\u4ef7"),
    ("\u4f53\u73b0\u4e86", "\u5220\u9664\u2014\u2014\u6280\u672f\u65b9\u6848\u4e0d\u9700\u8981\u81ea\u6211\u8bc4\u4ef7"),
]

BANNED_PATTERNS: list[tuple[str, str]] = [
    (r"\u6211\u65b9\u5224\u65ad", "\u201c\u6211\u65b9\u5224\u65ad\u201d\u539f\u5219\u4e0a\u7981\u7528"),
    (r"\u6211\u65b9\u8ba4\u4e3a", "\u201c\u6211\u65b9\u8ba4\u4e3a\u201d\u539f\u5219\u4e0a\u7981\u7528"),
    (r"\u6211\u65b9\u628a[^\u3002\uff1b]{2,20}\u5b9a\u4e49\u4e3a", "\u201c\u6211\u65b9\u628a\u2026\u2026\u5b9a\u4e49\u4e3a\u201d\u539f\u5219\u4e0a\u7981\u7528"),
]


@dataclass
class StyleIssue:
    """一条文风问题。"""

    level: str  # "error" | "warning"
    rule: str
    message: str
    location: str = ""


@dataclass
class StyleReport:
    """单节校验报告。"""

    issues: list[StyleIssue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.level == "error" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.level == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.level == "warning")


def _clean_chars(text: str) -> int:
    """去空白字符计数。"""
    return len(re.sub(r"\s", "", text))


def _extract_paragraphs(text: str) -> list[str]:
    """提取实质性正文段落（排除标题、表格行、空行）。"""
    paras = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        # 排除 Markdown 标题
        if stripped.startswith("#"):
            continue
        # 排除表格行
        if stripped.startswith("|") or re.match(r"^[\-:| ]+$", stripped):
            continue
        # 排除加粗小标题（独立成行的 **xxx**）
        if re.match(r"^\*\*[^*]+\*\*$", stripped):
            continue
        paras.append(stripped)
    return paras


def validate_style(text: str, title: str = "") -> StyleReport:
    """校验单节正文的文风问题。"""
    report = StyleReport()
    loc = title or "(未知节)"

    if not text or not text.strip():
        return report

    # ── 1. 禁用词检查（硬错误）──
    for word, fix in BANNED_WORDS:
        count = text.count(word)
        if count > 0:
            report.issues.append(StyleIssue(
                level="error",
                rule="banned_word",
                message=f"\u7981\u7528\u8bcd\u300c{word}\u300d\u51fa\u73b0 {count} \u6b21\u3002{fix}",
                location=loc,
            ))

    for pattern, msg in BANNED_PATTERNS:
        matches = re.findall(pattern, text)
        if matches:
            report.issues.append(StyleIssue(
                level="error",
                rule="banned_pattern",
                message=f"{msg}\uff08\u51fa\u73b0 {len(matches)} \u6b21\uff09",
                location=loc,
            ))

    # ── 2. "我方"密度检查（预警）──
    total_chars = _clean_chars(text)
    kchars = total_chars / 1000 if total_chars > 0 else 1
    wofang_count = len(re.findall(r"我方", text))
    wofang_density = wofang_count / kchars

    if wofang_density > 1.2:
        report.issues.append(StyleIssue(
            level="warning",
            rule="appellation_density",
            message=f"\u201c\u6211\u65b9\u201d\u5bc6\u5ea6 {wofang_density:.2f}/\u5343\u5b57\uff0c\u8d85\u8fc7 1.2/\u5343\u5b57\u9884\u8b66\u503c",
            location=loc,
        ))

    # 检查连续两段以"我方"开头
    paras = _extract_paragraphs(text)
    for i in range(len(paras) - 1):
        if paras[i].startswith("我方") and paras[i + 1].startswith("我方"):
            report.issues.append(StyleIssue(
                level="warning",
                rule="consecutive_wofang",
                message="\u8fde\u7eed\u4e24\u6bb5\u4ee5\u201c\u6211\u65b9\u201d\u5f00\u5934",
                location=loc,
            ))
            break

    # ── 3. 否定句比例（预警）──
    # 仅统计实质性正文段落，排除标题、表格、规范禁止条款和原文引述
    # 难点/风险类节标题中否定描述属于正常叙事，提高阈值
    _is_difficulty_section = bool(re.search(r"难点|风险|瓶颈|约束|限制", loc))
    _neg_threshold = 0.50 if _is_difficulty_section else 0.15
    neg_patterns = [r"不得", r"不能", r"不允许", r"禁止", r"严禁", r"不可"]
    neg_count = 0
    for para in paras:
        if re.search(r"(JTG|标准规定|合同约定|规范要求)", para):
            continue
        for pat in neg_patterns:
            if re.search(pat, para):
                neg_count += 1
                break

    if len(paras) > 3:
        neg_ratio = neg_count / len(paras)
        if neg_ratio > _neg_threshold:
            report.issues.append(StyleIssue(
                level="warning",
                rule="negative_ratio",
                message=f"\u5426\u5b9a\u53e5\u6bb5\u843d\u5360\u6bd4 {neg_ratio:.0%}\uff08{neg_count}/{len(paras)}\uff09\uff0c\u8d85\u8fc7 {_neg_threshold:.0%} \u9884\u8b66\u503c",
                location=loc,
            ))

    # ── 4. 连续同构段落检查（预警）──
    # 判断标准：连续3段长度接近（差异<30%）且句式结尾相同
    for i in range(len(paras) - 2):
        lens = [len(paras[j]) for j in range(i, i + 3)]
        avg = sum(lens) / 3
        if avg > 0 and all(abs(l - avg) / avg < 0.3 for l in lens):
            # 检查结尾是否都是句号
            ends = [paras[j].rstrip()[-1] if paras[j].rstrip() else "" for j in range(i, i + 3)]
            if len(set(ends)) == 1 and ends[0] == "。":
                report.issues.append(StyleIssue(
                    level="warning",
                    rule="isomorphic_paragraphs",
                    message=f"\u7b2c {i + 1}-{i + 3} \u6bb5\u53ef\u80fd\u540c\u6784\uff08\u957f\u5ea6\u63a5\u8fd1\u4e14\u5747\u4ee5\u53e5\u53f7\u7ed3\u5c3e\uff09",
                    location=loc,
                ))
                break

    return report
