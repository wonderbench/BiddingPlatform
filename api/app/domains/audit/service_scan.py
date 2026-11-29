"""标书质检：内容规则扫描与启发式框架（AuditService 混入）。"""

from __future__ import annotations

import re


from app.domains.audit.enums import (
    AuditFindingSeverity,
)
from app.domains.audit.models import AuditFinding, AuditProject



_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)

_CONTENT_RULES: list[tuple[str, str, str, str, str]] = [
    (
        "投标保证金",
        "reject",
        AuditFindingSeverity.HIGH.value,
        "未明确投标保证金",
        "对照招标文件核对保证金金额、形式与到账要求，并在投标函中明确承诺。",
    ),
    (
        "法定代表人",
        "reject",
        AuditFindingSeverity.HIGH.value,
        "法定代表人信息表述不足",
        "补充法定代表人姓名、职务及身份证明，并与授权委托链条一致。",
    ),
    (
        "营业执照",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "资格证明材料不完整",
        "附有效营业执照复印件并加盖公章，确保在有效期内。",
    ),
    (
        "授权委托",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "授权委托材料可能缺失",
        "如由代理人签署，应附法定代表人授权委托书及双方身份证明。",
    ),
    (
        "投标有效期",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "投标有效期未明确",
        "在投标函中写明投标有效期，且不低于招标文件要求。",
    ),
    (
        "技术响应",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "技术响应章节薄弱",
        "按招标技术要求逐条响应，避免笼统承诺。",
    ),
    (
        "暗标",
        "blind",
        AuditFindingSeverity.LOW.value,
        "暗标格式提示",
        "检查是否存在可识别投标人身份的页眉页脚、特殊字体或彩色标识。",
    ),
]


class AuditScanMixin:
    def scan_bid_heuristic(self, row: AuditProject, check_types: list[str]) -> list[AuditFinding]:
        return self._scan_bid(row, check_types)

    def _scan_bid(self, row: AuditProject, check_types: list[str]) -> list[AuditFinding]:
        findings: list[AuditFinding] = []
        bid_path = self._files_root / (row.bid_path or "")
        text = ""
        if row.bid_text_path:
            text_path = self._files_root / row.bid_text_path
            if text_path.is_file():
                try:
                    text = text_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    text = ""

        if "content" in check_types:
            if text.strip():
                lowered = text.lower()
                for keyword, category, severity, title, suggestion in _CONTENT_RULES:
                    pos = text.find(keyword)
                    if pos < 0:
                        pos = lowered.find(keyword.lower())
                    if pos < 0:
                        findings.append(
                            self.new_finding(
                                row.id,
                                severity,
                                category,
                                title,
                                f"投标稿正文中未检索到「{keyword}」相关表述。",
                                suggestion,
                                chapter_title=None,
                            )
                        )
                    else:
                        # 命中落在 ATX 节内时解析章节名（缺失类不落 finding）
                        _ = self._nearest_atx_heading_title(text, pos)
                if len(text.strip()) < 200:
                    findings.append(
                        self.new_finding(
                            row.id,
                            AuditFindingSeverity.MEDIUM.value,
                            "format",
                            "投标稿篇幅过短",
                            "当前文本长度明显偏短，可能缺少完整章节。",
                            "对照招标文件目录补齐各章正文后再复检。",
                        )
                    )
            else:
                findings.append(
                    self.new_finding(
                        row.id,
                        AuditFindingSeverity.MEDIUM.value,
                        "format",
                        "非纯文本格式，已启用规则占位扫描",
                        f"文件「{row.bid_name}」需后续接入解析流水线后做深度对照。",
                        "可先导出为 Markdown/文本复检，或等待 Phase C 全文解析能力。",
                    )
                )

        if "seal" in check_types:
            findings.append(
                self.new_finding(
                    row.id,
                    AuditFindingSeverity.LOW.value,
                    "seal",
                    "签章齐全性待人工复核",
                    "签章质检通道尚未接入多模态识别，本项为占位提示。",
                    "逐页核对投标函、授权书、报价表等关键页公章与法人章。",
                )
            )

        if not findings:
            findings.append(
                self.new_finding(
                    row.id,
                    AuditFindingSeverity.LOW.value,
                    "response",
                    "未发现明显规则命中",
                    "启发式规则未命中高风险关键词，仍建议人工通读。",
                    "重点复核废标条款与评分响应表。",
                )
            )
        return findings

    @staticmethod
    def _nearest_atx_heading_title(text: str, offset: int) -> str | None:
        """返回 offset 之前最近的 ATX 标题文案；无标题则 None。"""
        best: str | None = None
        for match in _ATX_HEADING_RE.finditer(text):
            if match.start() > offset:
                break
            title = match.group(2).strip()
            if title:
                best = title[:512]
        return best

    @staticmethod
    def build_heuristic_framework(tender_name: str) -> dict:
        name_lower = (tender_name or "").lower()
        extra_reject = 2 if "废标" in tender_name or "否决" in tender_name else 0
        reject_items = [
            {"title": "投标保证金与有效期", "severity_hint": "high", "rule_text": "核对保证金与有效期"},
            {"title": "联合体与分包限制", "severity_hint": "high", "rule_text": "核对联合体与分包条款"},
            {"title": "签字盖章形式要求", "severity_hint": "medium", "rule_text": "核对签章要求"},
        ]
        response_items = [
            {"title": "资质证书与业绩证明", "severity_hint": "medium", "rule_text": "资格证明材料"},
            {"title": "技术参数逐条响应", "severity_hint": "medium", "rule_text": "技术响应完整性"},
            {"title": "商务条款偏离表", "severity_hint": "medium", "rule_text": "商务偏离"},
        ]
        blind_items = [
            {"title": "版式与字体统一", "severity_hint": "low", "rule_text": "暗标版式"},
            {"title": "隐去投标人识别信息", "severity_hint": "low", "rule_text": "暗标匿名"},
            {"title": "页码与目录规范", "severity_hint": "low", "rule_text": "格式规范"},
        ]
        return {
            "source": "heuristic",
            "tender_hint": tender_name,
            "groups": [
                {
                    "key": "reject",
                    "title": "废标风险条款",
                    "count": len(reject_items) + extra_reject,
                    "items": reject_items,
                },
                {
                    "key": "response",
                    "title": "资格与响应完整性",
                    "count": len(response_items),
                    "items": response_items,
                },
                {
                    "key": "blind",
                    "title": "暗标与格式规范",
                    "count": len(blind_items) + (2 if "暗标" in name_lower else 0),
                    "items": blind_items,
                },
            ],
        }
