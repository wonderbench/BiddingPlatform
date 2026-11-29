"""正文图片嵌入。"""

from __future__ import annotations

import logging

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.image.image import Image
from docx.shared import Pt, Twips

from app.integrations.docx_export.options import (
    _usable_width_twips,
    DocxExportOptions,
    ImagePathResolver,
)
from app.integrations.docx_export.primitives import _set_run_fonts

logger = logging.getLogger(__name__)


def _try_add_picture(
    doc: Document,
    url: str,
    alt: str,
    *,
    resolve_image: ImagePathResolver | None,
    options: DocxExportOptions,
) -> bool:
    if resolve_image is None:
        return False
    path = resolve_image(url)
    if path is None or not path.is_file():
        return False
    picture = None
    try:
        picture = doc.add_paragraph()
        picture.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        picture.paragraph_format.keep_with_next = True
        max_width = Twips(_usable_width_twips(options))
        try:
            width = min(Image.from_file(str(path)).width, max_width)
        except Exception:  # noqa: BLE001 — 无法读取固有尺寸时以版心上限兜底
            width = max_width
        picture.add_run().add_picture(str(path), width=width)
    except Exception:  # noqa: BLE001 — 坏图不阻断导出
        if picture is not None and picture._element.getparent() is not None:
            picture._element.getparent().remove(picture._element)
        logger.warning("docx embed image failed path=%s", path, exc_info=True)
        return False
    if alt.strip():
        cap = doc.add_paragraph()
        cap.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.first_line_indent = Pt(0)
        cap.paragraph_format.left_indent = Pt(0)
        cap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        cap.paragraph_format.line_spacing = options.line_height
        run = cap.add_run(alt.strip())
        run.italic = False
        _set_run_fonts(run, "宋体", "Times New Roman", 10.5)
    return True
