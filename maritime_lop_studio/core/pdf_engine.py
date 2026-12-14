import os
import sys
from typing import Optional
from xml.sax.saxutils import escape as xml_escape

from docx import Document
from docx.oxml.ns import qn
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

NAVY = colors.HexColor("#1B365D")
SLATE = colors.HexColor("#334E68")
CHARCOAL = colors.HexColor("#1E293B")
MUTED = colors.HexColor("#64748B")
TINT = colors.HexColor("#F0F4F8")
ZEBRA = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")
WHITE = colors.white


def _try_word_com_pdf(docx_path: str, pdf_path: str) -> bool:
    """Use Microsoft Word COM on Windows for pixel-identical DOCX->PDF when Word is installed."""
    if sys.platform != "win32":
        return False
    word = None
    doc = None
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(os.path.abspath(docx_path), ReadOnly=True)
        # 17 = wdFormatPDF
        doc.SaveAs(os.path.abspath(pdf_path), FileFormat=17)
        return os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0
    except Exception:
        return False
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        except Exception:
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _extract_para_markup(p_el) -> str:
    """Convert a Word <w:p> element into ReportLab Paragraph XML markup."""
    parts = []
    for node in p_el.iter():
        if node.tag == qn("w:r"):
            rPr = node.find(qn("w:rPr"))
            is_bold = False
            is_italic = False
            if rPr is not None:
                b = rPr.find(qn("w:b"))
                if b is not None and b.get(qn("w:val")) not in ("0", "false"):
                    is_bold = True
                i = rPr.find(qn("w:i"))
                if i is not None and i.get(qn("w:val")) not in ("0", "false"):
                    is_italic = True
            for sub in node:
                if sub.tag == qn("w:t") and sub.text:
                    txt = xml_escape(sub.text)
                    if is_bold and is_italic:
                        parts.append(f"<b><i>{txt}</i></b>")
                    elif is_bold:
                        parts.append(f"<b>{txt}</b>")
                    elif is_italic:
                        parts.append(f"<i>{txt}</i>")
                    else:
                        parts.append(txt)
                elif sub.tag == qn("w:br"):
                    parts.append("<br/>")
    return "".join(parts)


def export_pdf_reportlab(docx_path: str, pdf_path: str, stamp_image_path: str = "") -> str:
    """Pure-Python offline DOCX->A4 PDF renderer using ReportLab (no MS Word required)."""
    doc = Document(docx_path)
    pdf_doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=13 * mm,
        bottomMargin=13 * mm,
    )
    usable_w = 178 * mm

    st_body = ParagraphStyle(
        "Body",
        fontName="Helvetica",
        fontSize=8.8,
        leading=11.8,
        textColor=CHARCOAL,
        spaceAfter=4,
    )
    st_lh_main = ParagraphStyle(
        "LHMain",
        fontName="Helvetica-Bold",
        fontSize=10.0,
        leading=12.5,
        textColor=NAVY,
        spaceAfter=1,
    )
    st_lh_sub = ParagraphStyle(
        "LHSub",
        fontName="Helvetica",
        fontSize=7.4,
        leading=9.5,
        textColor=MUTED,
        spaceAfter=0,
    )
    st_title = ParagraphStyle(
        "FormTitle",
        fontName="Helvetica-Bold",
        fontSize=9.8,
        leading=12.5,
        textColor=NAVY,
        spaceAfter=0,
    )
    st_tbl_hdr = ParagraphStyle(
        "TblHdr",
        fontName="Helvetica-Bold",
        fontSize=7.6,
        leading=9.5,
        textColor=WHITE,
    )
    st_tbl_lbl = ParagraphStyle(
        "TblLbl",
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=9.5,
        textColor=NAVY,
    )
    st_tbl_cell = ParagraphStyle(
        "TblCell",
        fontName="Helvetica",
        fontSize=7.8,
        leading=10.0,
        textColor=CHARCOAL,
    )

    story = []
    body_children = [ch for ch in doc.element.body if ch.tag in (qn("w:p"), qn("w:tbl"))]
    tbl_positions = [i for i, ch in enumerate(body_children) if ch.tag == qn("w:tbl")]
    lh_idx = tbl_positions[0] if len(tbl_positions) >= 1 else -1
    title_idx = tbl_positions[1] if len(tbl_positions) >= 2 else -1
    meta_idx = tbl_positions[2] if len(tbl_positions) >= 3 else -1
    sig_idx = tbl_positions[-1] if len(tbl_positions) >= 4 else -1

    for idx, el in enumerate(body_children):
        if el.tag == qn("w:p"):
            markup = _extract_para_markup(el).strip()
            if not markup:
                continue
            pPr = el.find(qn("w:pPr"))
            ind = pPr.find(qn("w:ind")) if pPr is not None else None
            left_ind = 0
            if ind is not None and ind.get(qn("w:left")):
                try:
                    left_ind = int(ind.get(qn("w:left"))) / 20.0
                except Exception:
                    left_ind = 0
            st = ParagraphStyle(
                f"P_{idx}",
                parent=st_body,
                leftIndent=left_ind,
                spaceBefore=2 if markup.startswith("<b>Dear") or markup.startswith("<b>Gentlemen") else 0,
            )
            story.append(Paragraph(markup, st))

        elif el.tag == qn("w:tbl"):
            trs = el.findall(qn("w:tr"))
            grid_cols = []
            tblGrid = el.find(qn("w:tblGrid"))
            if tblGrid is not None:
                raw_w = [int(gc.get(qn("w:w"))) for gc in tblGrid if gc.get(qn("w:w"))]
                if raw_w and sum(raw_w) > 0:
                    total_raw = sum(raw_w)
                    grid_cols = [usable_w * (w / total_raw) for w in raw_w]

            if idx == lh_idx:
                tc = trs[0].findall(qn("w:tc"))[0]
                ps = tc.findall(qn("w:p"))
                cell_flow = []
                for pi, p_el in enumerate(ps):
                    m = _extract_para_markup(p_el).strip()
                    if m:
                        cell_flow.append(Paragraph(m, st_lh_main if pi == 0 else st_lh_sub))
                t = Table([[cell_flow]], colWidths=[usable_w])
                t.setStyle(TableStyle([
                    ("LINEBELOW", (0, 0), (-1, -1), 1.6, NAVY),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                story.append(t)
                story.append(Spacer(1, 3 * mm))

            elif idx == title_idx:
                tc = trs[0].findall(qn("w:tc"))[0]
                m = _extract_para_markup(tc.findall(qn("w:p"))[0]).strip()
                t = Table([[Paragraph(m, st_title)]], colWidths=[usable_w])
                t.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), TINT),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, NAVY),
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                story.append(t)
                story.append(Spacer(1, 2.5 * mm))

            elif idx == meta_idx:
                rows_data = []
                for tr in trs:
                    r_cells = []
                    for ci, tc in enumerate(tr.findall(qn("w:tc"))):
                        lines = [_extract_para_markup(p).strip() for p in tc.findall(qn("w:p"))]
                        joined = "<br/>".join(x for x in lines if x)
                        st_use = st_tbl_lbl if ci in (0, 2) else st_tbl_cell
                        r_cells.append(Paragraph(joined, st_use))
                    rows_data.append(r_cells)
                col_w = grid_cols if len(grid_cols) == 4 else [32 * mm, 90.2 * mm, 27 * mm, 28.8 * mm]
                t = Table(rows_data, colWidths=col_w, rowHeights=[20] * len(rows_data))
                t.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                    ("BACKGROUND", (0, 0), (0, -1), ZEBRA),
                    ("BACKGROUND", (2, 0), (2, -1), ZEBRA),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]))
                story.append(t)
                story.append(Spacer(1, 3.5 * mm))

            elif idx == sig_idx:
                rows_data = []
                for tr in trs:
                    r_cells = []
                    for ci, tc in enumerate(tr.findall(qn("w:tc"))):
                        flow = []
                        is_master_col = False
                        for pi, p_el in enumerate(tc.findall(qn("w:p"))):
                            m = _extract_para_markup(p_el).strip()
                            if not m:
                                continue
                            if "Ship's Stamp" in m:
                                is_master_col = True
                            flow.append(Paragraph(m, st_tbl_lbl if (pi == 0 and m.isupper()) else st_tbl_cell))
                        if is_master_col and stamp_image_path and os.path.exists(stamp_image_path):
                            try:
                                flow.append(Spacer(1, 2 * mm))
                                flow.append(RLImage(stamp_image_path, width=24 * mm, height=24 * mm, kind="proportional"))
                            except Exception:
                                pass
                        r_cells.append(flow)
                    rows_data.append(r_cells)
                ncols = len(rows_data[0]) if rows_data else 2
                col_w = grid_cols if len(grid_cols) == ncols else [usable_w / ncols] * ncols
                t = Table(rows_data, colWidths=col_w)
                ts = [
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                    ("LINEABOVE", (0, 0), (-1, 0), 1.2, NAVY),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
                if ncols >= 2:
                    ts.append(("BACKGROUND", (ncols - 1, 0), (ncols - 1, -1), ZEBRA))
                t.setStyle(TableStyle(ts))
                story.append(Spacer(1, 3.5 * mm))
                story.append(t)

            else:
                # Body Data Table
                rows_data = []
                for ri, tr in enumerate(trs):
                    r_cells = []
                    for tc in tr.findall(qn("w:tc")):
                        lines = [_extract_para_markup(p).strip() for p in tc.findall(qn("w:p"))]
                        joined = "<br/>".join(x for x in lines if x)
                        r_cells.append(Paragraph(joined, st_tbl_hdr if ri == 0 else st_tbl_cell))
                    rows_data.append(r_cells)
                ncols = len(rows_data[0]) if rows_data else 1
                col_w = grid_cols if len(grid_cols) == ncols else [usable_w / ncols] * ncols
                t = Table(rows_data, colWidths=col_w)
                ts = [
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
                for ri in range(1, len(rows_data)):
                    if ri % 2 == 0:
                        ts.append(("BACKGROUND", (0, ri), (-1, ri), ZEBRA))
                t.setStyle(TableStyle(ts))
                story.append(t)
                story.append(Spacer(1, 3 * mm))

    pdf_doc.build(story)
    return pdf_path


def export_pdf(docx_path: str, pdf_path: str, prefer_word: bool = True, stamp_image_path: str = "") -> str:
    """Export DOCX to PDF: uses MS Word on Windows if available, otherwise offline ReportLab."""
    if prefer_word and _try_word_com_pdf(docx_path, pdf_path):
        return pdf_path
    return export_pdf_reportlab(docx_path, pdf_path, stamp_image_path=stamp_image_path)
