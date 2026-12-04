# -*- coding: utf-8 -*-
"""
أداة إنشاء تقارير **Microsoft Word DOCX** بالعربية وباتجاه **RTL**.

تُستخدم لحفظ التقارير والتوثيق داخل مجلد `المساعدة/` (حسب قواعد المشروع).
تعتمد على `python-docx`. لا تُعدّل الملفات الموجودة إن وُجدت إلا بطلب صريح.

الاستخدام كمكتبة:
    from tools.make_docx_report import build_report
    build_report(path, title=..., sections=[...])

الاستخدام كسكربت:
    python3 tools/make_docx_report.py output.docx
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence, Union

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ARABIC_FONT = "Arial"  # خط عام يدعم العربية؛ يمكن تغييره
RTL_LANG = "ar-SA"


def _ensure_child(parent, tag: str):
    child = parent.find(qn(tag))
    if child is None:
        child = OxmlElement(tag)
        parent.append(child)
    return child


def _set_val(element, attr: str, value: str) -> None:
    element.set(qn(attr), value)


def set_paragraph_rtl(paragraph, align_right: bool = True) -> None:
    """جعل الفقرة RTL (w:bidi) ومحاذاتها يميناً."""
    pPr = paragraph._p.get_or_add_pPr()
    bidi = _ensure_child(pPr, "w:bidi")
    _set_val(bidi, "w:val", "1")
    if align_right:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def set_run_rtl(run) -> None:
    """جعل الـ run RTL (w:rtl) ولغته العربية."""
    rPr = run._r.get_or_add_rPr()
    rtl = _ensure_child(rPr, "w:rtl")
    _set_val(rtl, "w:val", "1")
    lang = _ensure_child(rPr, "w:lang")
    _set_val(lang, "w:val", RTL_LANG)
    _set_val(lang, "w:bidi", RTL_LANG)
    _set_val(lang, "w:eastAsia", RTL_LANG)
    # الخط
    rFonts = _ensure_child(rPr, "w:rFonts")
    _set_val(rFonts, "w:ascii", ARABIC_FONT)
    _set_val(rFonts, "w:hAnsi", ARABIC_FONT)
    _set_val(rFonts, "w:cs", ARABIC_FONT)


def add_paragraph(doc, text: str, *, style: Optional[str] = None,
                  bold: bool = False, size: Optional[float] = None,
                  color: Optional[RGBColor] = None, align_right: bool = True):
    paragraph = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = bold
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    set_run_rtl(run)
    set_paragraph_rtl(paragraph, align_right=align_right)
    return paragraph


def add_heading(doc, text: str, level: int = 1):
    paragraph = doc.add_heading(text, level=level)
    for run in paragraph.runs:
        set_run_rtl(run)
    set_paragraph_rtl(paragraph, align_right=True)
    return paragraph


def add_bullet(doc, text: str):
    paragraph = doc.add_paragraph(style="List Bullet")
    run = paragraph.add_run(text)
    set_run_rtl(run)
    set_paragraph_rtl(paragraph, align_right=True)
    return paragraph


def add_table(doc, headers: Sequence[str], rows: Sequence[Sequence[Any]], *, header_bold: bool = True):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    # RTL table
    tblPr = table._tbl.tblPr
    bidi_visual = _ensure_child(tblPr, "w:bidiVisual")
    _set_val(bidi_visual, "w:val", "1")

    hdr_cells = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr_cells[i].text = ""
        p = hdr_cells[i].paragraphs[0]
        run = p.add_run(str(h))
        run.bold = header_bold
        set_run_rtl(run)
        set_paragraph_rtl(p, align_right=True)

    for r_idx, row in enumerate(rows, start=1):
        cells = table.rows[r_idx].cells
        for c_idx, value in enumerate(row):
            cells[c_idx].text = ""
            p = cells[c_idx].paragraphs[0]
            run = p.add_run("" if value is None else str(value))
            set_run_rtl(run)
            set_paragraph_rtl(p, align_right=True)
    return table


def _apply_document_rtl_defaults(doc) -> None:
    # الخط واللغة والاتجاه على نمط Normal
    style = doc.styles["Normal"]
    style.font.name = ARABIC_FONT
    rPr = style.element.get_or_add_rPr()
    rFonts = _ensure_child(rPr, "w:rFonts")
    _set_val(rFonts, "w:ascii", ARABIC_FONT)
    _set_val(rFonts, "w:hAnsi", ARABIC_FONT)
    _set_val(rFonts, "w:cs", ARABIC_FONT)
    lang = _ensure_child(rPr, "w:lang")
    _set_val(lang, "w:val", RTL_LANG)
    _set_val(lang, "w:bidi", RTL_LANG)
    _set_val(lang, "w:eastAsia", RTL_LANG)
    rtl = _ensure_child(rPr, "w:rtl")
    _set_val(rtl, "w:val", "1")
    # الاتجاه على مستوى المستند
    sectPr = doc.sections[0]._sectPr
    bidi = _ensure_child(sectPr, "w:bidi")
    _set_val(bidi, "w:val", "1")


def build_report(output_path: Union[str, os.PathLike], *,
                 title: str,
                 subtitle: Optional[str] = None,
                 sections: Optional[List[Dict[str, Any]]] = None,
                 meta: Optional[Dict[str, str]] = None) -> str:
    """
    بناء تقرير DOCX عربي RTL.

    sections: قائمة بنود، كل نود قاموس:
        {"heading": "...", "level": 1|2|3, "paragraphs": [...], "bullets": [...],
         "table": {"headers": [...], "rows": [[...]]}}
    """
    doc = Document()
    _apply_document_rtl_defaults(doc)

    add_heading(doc, title, level=1)
    if subtitle:
        add_paragraph(doc, subtitle, size=11)
    if meta:
        for key, value in meta.items():
            add_paragraph(doc, "%s: %s" % (key, value), size=10)

    for section in sections or []:
        if section.get("heading"):
            add_heading(doc, section["heading"], level=int(section.get("level", 2)))
        for para in section.get("paragraphs", []):
            add_paragraph(doc, str(para))
        for bullet in section.get("bullets", []):
            add_bullet(doc, str(bullet))
        table = section.get("table")
        if table:
            add_table(doc, table.get("headers", []), table.get("rows", []))
            doc.add_paragraph()

    output_path = os.fspath(output_path)
    parent = os.path.dirname(output_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    doc.save(output_path)
    return output_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    out = args[0] if args else os.path.join("المساعدة", "تقرير.docx")
    path = build_report(
        out,
        title="تقرير",
        subtitle="تقرير عربي باتجاه RTL",
        sections=[{"heading": "مقدمة", "paragraphs": ["هذا مثال تقرير DOCX عربي."]}],
    )
    print("Saved:", path)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
