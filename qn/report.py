"""The check report as a Word file: plan with marks, recognised parameters, Problem — Norm — Recommendation."""
from __future__ import annotations

import io
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .i18n import STATUS, t

FILL = {"fail": "F6D9D3", "warn": "FBEBC8", "ok": "D3E6E4", "no_norm": "E6E6E6"}


def _shade(cell, hex_fill: str) -> None:
    tc = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc.append(shd)


def _table(doc, head: list[str], rows: list[list[str]], widths: list[float]):
    tb = doc.add_table(rows=1, cols=len(head))
    tb.style = "Table Grid"
    for i, h in enumerate(head):
        c = tb.rows[0].cells[i]
        c.text = h
        c.paragraphs[0].runs[0].bold = True
        _shade(c, "C3D7E5")
    for r in rows:
        cells = tb.add_row().cells
        for i, v in enumerate(r):
            cells[i].text = v
    for row in tb.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)
    return tb


def build_docx(lang: str, meta: dict, reading, findings: list[dict], marked_png: bytes) -> bytes:
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10)
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(1.8)

    h = doc.add_heading(t(lang, "report_title"), level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p = doc.add_paragraph()
    p.add_run(f"{t(lang, 'report_plan')}: ").bold = True
    p.add_run(meta.get("file", "—"))
    p = doc.add_paragraph()
    p.add_run(f"{t(lang, 'report_date')}: ").bold = True
    p.add_run(datetime.now().strftime("%d.%m.%Y %H:%M"))
    p = doc.add_paragraph()
    p.add_run(f"{t(lang, 'building')}: ").bold = True
    p.add_run(f"{meta.get('building_label', '')}; {t(lang, 'klass')}: {meta.get('klass', '')}")

    counts = {k: sum(1 for f in findings if f["status"] == k) for k in STATUS["ru"]}
    p = doc.add_paragraph()
    p.add_run(" · ".join(f"{STATUS[lang][k]}: {v}" for k, v in counts.items()))
    if meta.get("summary"):
        doc.add_paragraph(meta["summary"])

    doc.add_picture(io.BytesIO(marked_png), width=Cm(16.5))

    doc.add_heading(t(lang, "report_found"), level=1)
    _table(doc, ["№", t(lang, "col_problem"), t(lang, "col_norm"), t(lang, "col_fix")],
           [[str(i), f"{STATUS[lang].get(f['status'], f['status'])}. {f['element']}: {f['topic']}\n{t(lang, 'col_measured')}: {f['measured']}",
             f"{f['doc']}, п. {f['clause']}\n{t(lang, 'col_required')}: {f['required']}\n«{f['quote']}»"
             + ("" if f.get("verified") else f"\n({t(lang, 'unverified')})"),
             f["recommendation"]] for i, f in enumerate(findings, 1)],
           [0.8, 5.2, 6.2, 5.2])
    tb = doc.tables[-1]
    for i, f in enumerate(findings, 1):
        _shade(tb.rows[i].cells[0], FILL.get(f["status"], "FFFFFF"))

    doc.add_heading(t(lang, "report_params"), level=1)
    _table(doc, ["№", t(lang, "col_room"), "S, м²", t(lang, "col_width"), t(lang, "col_source")],
           [[str(e.id), e.name, _n(e.area_m2), _n(e.width_m), e.source] for e in reading.elements],
           [0.8, 6.5, 2.5, 3, 4.6])
    if reading.uncertainties:
        doc.add_paragraph(t(lang, "uncertain") + ": " + "; ".join(reading.uncertainties))

    doc.add_heading(t(lang, "report_sources"), level=1)
    for s in meta.get("sources", []):
        doc.add_paragraph(f"{s['code']} «{s['title']}» — {s['url']}", style="List Bullet")
    note = doc.add_paragraph(t(lang, "disclaimer"))
    note.runs[0].italic = True
    note.runs[0].font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _n(v) -> str:
    return "—" if v is None else f"{v:g}"
