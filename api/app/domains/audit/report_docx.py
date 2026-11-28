"""质检报告 DOCX 导出。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from docx import Document

from app.core.files import atomic_publish_bytes


def build_audit_report_docx(
    *,
    project_name: str,
    conclusion: str,
    findings: list[dict[str, str]],
) -> Document:
    doc = Document()
    doc.add_heading(f"标书质检报告：{project_name}", level=0)
    doc.add_paragraph(conclusion or "（无总结）")

    if not findings:
        doc.add_paragraph("未发现结构化风险项。")
        return doc

    table = doc.add_table(rows=1, cols=5)
    hdr = table.rows[0].cells
    hdr[0].text = "级别"
    hdr[1].text = "类别"
    hdr[2].text = "标题"
    hdr[3].text = "说明"
    hdr[4].text = "建议"
    for item in findings:
        row = table.add_row().cells
        row[0].text = item.get("severity", "")
        row[1].text = item.get("category", "")
        row[2].text = item.get("title", "")
        row[3].text = item.get("detail", "")
        row[4].text = item.get("suggestion", "")
    return doc


def save_audit_report_docx(doc: Document, files_root: Path, rel_path: str) -> None:
    buffer = BytesIO()
    doc.save(buffer)
    atomic_publish_bytes(files_root, rel_path, buffer.getvalue())
