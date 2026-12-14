import os
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt, RGBColor


FONT_NAME = "Arial"
NAVY = RGBColor(0x1B, 0x36, 0x5D)
CHARCOAL = RGBColor(0x1E, 0x29, 0x3B)
MUTED = RGBColor(0x64, 0x74, 0x8B)
LINE_GRAY = RGBColor(0x94, 0xA3, 0xB8)

HEX_NAVY = "1B365D"
HEX_TINT = "F0F4F8"
HEX_ZEBRA = "F8FAFC"
HEX_BORDER = "CBD5E1"

# Exact user-standardized 4-col metadata widths (32.0 / 90.2 / 27.0 / 28.8 mm = 178.0 mm)
META_WIDTHS_DXA = [1815, 5116, 1529, 1631]
FULL_WIDTH_DXA = 10091

TIME_OPTIONS_XML = "\n".join(
    f'      <w:listItem w:displayText="{h:02d}:{m:02d}" w:value="{h:02d}:{m:02d}"/>'
    for h in range(24) for m in (0, 30)
)

ISSUER_LETTERHEADS = [
    ("Master (M/V)", "Master"),
    ("Master (M/T — Tanker)", "Master"),
    ("Requestor / Company", "Charterer / Requestor"),
    ("Surveyor / Inspector", "Surveyor"),
]

SIGNATURE_STYLES = [
    "Master + Receipt Acknowledged (Standard LOP)",
    "Master + Chief Engineer + Barge Master (Bunkering 3-Col)",
    "Surveyor + Vessel Receipt (For Receipt Only)",
    "Requestor / Company Signatory (LOI)",
]

SALUTATION_OPTIONS = [
    "Dear Sirs,",
    "Dear Sir,",
    "Gentlemen,",
    "To Whom It May Concern,",
]

STANDARD_RESERVATION_CLAUSE = (
    "I hereby lodge this Letter of Protest to place these facts on formal record and expressly "
    "reserve all rights of the Vessel, Master, Owners, and Principals under the governing Charter "
    "Party and applicable law, including the right to extend this protest at a time and place convenient."
)


def _xml_attr(val: str) -> str:
    return xml_escape(val, {'"': "&quot;"})


class _SdtIdGen:
    def __init__(self, start: int = 204857601):
        self._cur = start

    def next(self) -> int:
        val = self._cur
        self._cur += 1
        return val


def _make_date_picker_sdt(id_gen: _SdtIdGen, sz_half_pt: str = "18") -> Any:
    sid = id_gen.next()
    xml = f"""
<w:sdt {nsdecls("w")}>
  <w:sdtPr>
    <w:rPr>
      <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
      <w:color w:val="1E293B"/>
      <w:sz w:val="{sz_half_pt}"/>
      <w:szCs w:val="{sz_half_pt}"/>
    </w:rPr>
    <w:alias w:val="Date"/>
    <w:tag w:val="Date_Picker"/>
    <w:id w:val="{sid}"/>
    <w:showingPlcHdr/>
    <w:date>
      <w:dateFormat w:val="dd/MMM/yy"/>
      <w:lid w:val="en-GB"/>
      <w:storeMappedDataAs w:val="dateTime"/>
      <w:calendar w:val="gregorian"/>
    </w:date>
  </w:sdtPr>
  <w:sdtEndPr/>
  <w:sdtContent>
    <w:r>
      <w:rPr>
        <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
        <w:color w:val="1B365D"/>
        <w:sz w:val="{sz_half_pt}"/>
        <w:szCs w:val="{sz_half_pt}"/>
        <w:bdr w:val="single" w:sz="4" w:space="1" w:color="CBD5E1"/>
        <w:shd w:val="clear" w:color="auto" w:fill="F1F5F9"/>
      </w:rPr>
      <w:t>DD/MMM/YY</w:t>
    </w:r>
  </w:sdtContent>
</w:sdt>
"""
    return parse_xml(xml)


def _make_time_combobox_sdt(id_gen: _SdtIdGen, sz_half_pt: str = "18") -> Any:
    sid = id_gen.next()
    xml = f"""
<w:sdt {nsdecls("w")}>
  <w:sdtPr>
    <w:rPr>
      <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
      <w:color w:val="1E293B"/>
      <w:sz w:val="{sz_half_pt}"/>
      <w:szCs w:val="{sz_half_pt}"/>
    </w:rPr>
    <w:alias w:val="Time (HH:MM)"/>
    <w:tag w:val="Time_Picker"/>
    <w:id w:val="{sid}"/>
    <w:showingPlcHdr/>
    <w:comboBox>
{TIME_OPTIONS_XML}
    </w:comboBox>
  </w:sdtPr>
  <w:sdtEndPr/>
  <w:sdtContent>
    <w:r>
      <w:rPr>
        <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
        <w:color w:val="1B365D"/>
        <w:sz w:val="{sz_half_pt}"/>
        <w:szCs w:val="{sz_half_pt}"/>
        <w:bdr w:val="single" w:sz="4" w:space="1" w:color="CBD5E1"/>
        <w:shd w:val="clear" w:color="auto" w:fill="F1F5F9"/>
      </w:rPr>
      <w:t>HH:MM</w:t>
    </w:r>
  </w:sdtContent>
</w:sdt>
"""
    return parse_xml(xml)


def _make_dropdown_sdt(
    id_gen: _SdtIdGen,
    alias: str,
    tag: str,
    placeholder: str,
    options: List[Tuple[str, str]],
    combo: bool = False,
    sz_half_pt: str = "18",
) -> Any:
    sid = id_gen.next()
    kind_tag = "comboBox" if combo else "dropDownList"
    items_xml = "\n".join(
        f'      <w:listItem w:displayText="{_xml_attr(d)}" w:value="{_xml_attr(v)}"/>'
        for d, v in options
    )
    xml = f"""
<w:sdt {nsdecls("w")}>
  <w:sdtPr>
    <w:rPr>
      <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
      <w:color w:val="1E293B"/>
      <w:sz w:val="{sz_half_pt}"/>
      <w:szCs w:val="{sz_half_pt}"/>
    </w:rPr>
    <w:alias w:val="{_xml_attr(alias)}"/>
    <w:tag w:val="{_xml_attr(tag)}"/>
    <w:id w:val="{sid}"/>
    <w:showingPlcHdr/>
    <w:{kind_tag}>
{items_xml}
    </w:{kind_tag}>
  </w:sdtPr>
  <w:sdtEndPr/>
  <w:sdtContent>
    <w:r>
      <w:rPr>
        <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:cs="{FONT_NAME}"/>
        <w:b/>
        <w:color w:val="1B365D"/>
        <w:sz w:val="{sz_half_pt}"/>
        <w:szCs w:val="{sz_half_pt}"/>
        <w:bdr w:val="single" w:sz="4" w:space="1" w:color="2C5282"/>
        <w:shd w:val="clear" w:color="auto" w:fill="E2E8F0"/>
      </w:rPr>
      <w:t xml:space="preserve">{xml_escape(placeholder)}</w:t>
    </w:r>
  </w:sdtContent>
</w:sdt>
"""
    return parse_xml(xml)


def _add_run(p, text: str, size_pt: float = 9.0, bold: bool = False, italic: bool = False, color: RGBColor = CHARCOAL):
    r = p.add_run(text)
    r.font.name = FONT_NAME
    r.font.size = Pt(size_pt)
    r.bold = bold
    r.italic = italic
    r.font.color.rgb = color
    return r


# Token splitter recognizing interactive tokens, checkboxes, bold/italic, and blanks
BODY_TOKEN_RE = re.compile(
    r"(DD/MMM/YY|DD/MM/YYYY|____\s*/\s*____\s*/\s*20____|HH:MM|____:____"
    r"|\[POSITION\]|\[VESSEL POSITION\]"
    r"|\[LOAD/DISCH\]|\[\s{1,2}\]\s*loading\s+\[\s{1,2}\]\s*discharging"
    r"|\[CP_DATE\]|\*\*.*?\*\*|\*[^*]+\*|\[\s{1,2}\]|_{3,})",
    re.IGNORECASE,
)


def _append_smart_body_runs(p, text: str, id_gen: _SdtIdGen, size_pt: float = 9.0) -> None:
    sz_half = str(int(round(size_pt * 2)))
    pos = 0
    for m in BODY_TOKEN_RE.finditer(text):
        s, e = m.span()
        if s > pos:
            _add_run(p, text[pos:s], size_pt=size_pt, color=CHARCOAL)
        tok = m.group(0)
        tok_up = tok.upper()

        if tok_up in ("DD/MMM/YY", "DD/MM/YYYY") or ("/" in tok and "20____" in tok):
            p._p.append(_make_date_picker_sdt(id_gen, sz_half_pt=sz_half))
        elif tok_up == "HH:MM" or tok == "____:____":
            p._p.append(_make_time_combobox_sdt(id_gen, sz_half_pt=sz_half))
        elif tok_up == "[LOAD/DISCH]" or ("loading" in tok.lower() and "discharging" in tok.lower()):
            p._p.append(_make_dropdown_sdt(
                id_gen,
                alias="Cargo Operation",
                tag="Custom_Cargo_Op",
                placeholder=" Choose loading / discharging ▼ ",
                options=[("loading", "loading"), ("discharging", "discharging")],
                combo=False,
                sz_half_pt=sz_half,
            ))
        elif tok_up in ("[POSITION]", "[VESSEL POSITION]"):
            _add_run(p, "at position ", size_pt=size_pt, color=CHARCOAL)
            _add_run(p, "______________________", size_pt=size_pt, color=LINE_GRAY)
        elif tok_up == "[CP_DATE]":
            p._p.append(_make_dropdown_sdt(
                id_gen,
                alias="Charter Party Date Option",
                tag="Custom_CP_Date",
                placeholder=" Charter Party (with / without date) ▼ ",
                options=[("Charter Party", "cp_no_date"), ("Charter Party dated DD/MMM/YY", "cp_with_date")],
                combo=True,
                sz_half_pt=sz_half,
            ))
        elif re.fullmatch(r"\[\s{1,2}\]", tok):
            _add_run(p, "[  ]", size_pt=size_pt, bold=True, color=NAVY)
        elif tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            _add_run(p, tok[2:-2], size_pt=size_pt, bold=True, color=CHARCOAL)
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            _add_run(p, tok[1:-1], size_pt=size_pt, italic=True, color=CHARCOAL)
        elif re.fullmatch(r"_{3,}", tok):
            _add_run(p, tok, size_pt=size_pt, color=LINE_GRAY)
        else:
            _add_run(p, tok, size_pt=size_pt, color=CHARCOAL)
        pos = e

    if pos < len(text):
        _add_run(p, text[pos:], size_pt=size_pt, color=CHARCOAL)


def _setup_table_xml(table, widths_dxa: List[int], border_color: Optional[str] = HEX_BORDER) -> None:
    total = sum(widths_dxa)
    tbl = table._tbl
    tblPr = tbl.tblPr

    for tag in ("w:tblW", "w:jc", "w:tblBorders", "w:tblLayout", "w:tblLook"):
        for old in tblPr.findall(qn(tag)):
            tblPr.remove(old)

    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(total))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)

    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    tblPr.append(jc)

    tblBorders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        if border_color:
            b.set(qn("w:val"), "single")
            b.set(qn("w:sz"), "4")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), border_color)
        else:
            b.set(qn("w:val"), "none")
            b.set(qn("w:sz"), "0")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "FFFFFF")
        tblBorders.append(b)
    tblPr.append(tblBorders)

    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)

    tblGrid = tbl.tblGrid
    if tblGrid is not None:
        for gc in list(tblGrid):
            tblGrid.remove(gc)
        for w in widths_dxa:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), str(w))
            tblGrid.append(gc)

    for row in table.rows:
        for ci, cell in enumerate(row.cells):
            if ci >= len(widths_dxa):
                continue
            tcPr = cell._tc.get_or_add_tcPr()
            for old in tcPr.findall(qn("w:tcW")):
                tcPr.remove(old)
            tcW = OxmlElement("w:tcW")
            tcW.set(qn("w:w"), str(widths_dxa[ci]))
            tcW.set(qn("w:type"), "dxa")
            tcPr.insert(0, tcW)


def _style_cell(
    cell,
    fill_hex: Optional[str] = None,
    margins: Tuple[int, int, int, int] = (40, 40, 60, 60),
    borders: Optional[Dict[str, Tuple[str, int, str]]] = None,
    valign: Optional[str] = None,
) -> None:
    """Apply tcBorders, shd, tcMar, vAlign in strict ECMA-376 OOXML child order."""
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("w:tcBorders", "w:shd", "w:tcMar", "w:vAlign"):
        for old in tcPr.findall(qn(tag)):
            tcPr.remove(old)

    if borders:
        tcB = OxmlElement("w:tcBorders")
        for side, (bval, bsz, bcol) in borders.items():
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:val"), bval)
            el.set(qn("w:sz"), str(bsz))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), bcol)
            tcB.append(el)
        tcPr.append(tcB)

    if fill_hex:
        tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>'))

    t_m, b_m, l_m, r_m = margins
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", t_m), ("bottom", b_m), ("left", l_m), ("right", r_m)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)

    if valign:
        va = OxmlElement("w:vAlign")
        va.set(qn("w:val"), valign)
        tcPr.append(va)


def _set_row_height(row, val_dxa: int, cant_split: bool = True) -> None:
    trPr = row._tr.get_or_add_trPr()
    if cant_split and trPr.find(qn("w:cantSplit")) is None:
        trPr.append(OxmlElement("w:cantSplit"))
    for old in trPr.findall(qn("w:trHeight")):
        trPr.remove(old)
    h = OxmlElement("w:trHeight")
    h.set(qn("w:val"), str(val_dxa))
    h.set(qn("w:hRule"), "atLeast")
    trPr.append(h)


def build_standardized_form_docx(spec: Dict[str, Any], output_path: str) -> str:
    """
    Create a standardized 1-page A4 Word (.docx) LOP/NOR/LOI form matching all 68 built-in forms.
    All placeholders (M/V, IMO, Flag, Call Sign, Date, Time, Dropdowns, Checkboxes, Data Tables)
    are automatically compatible with MaritimeFormEngine.
    """
    doc = Document()
    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(13)
        sec.bottom_margin = Mm(13)
        sec.left_margin = Mm(16)
        sec.right_margin = Mm(16)

    normal = doc.styles["Normal"]
    normal.font.name = FONT_NAME
    normal.font.size = Pt(9.0)
    normal.font.color.rgb = CHARCOAL

    id_gen = _SdtIdGen()
    issuer_type = str(spec.get("issuer_type", "Master (M/V)") or "Master (M/V)")
    title_en = str(spec.get("title_en", "LETTER OF PROTEST") or "LETTER OF PROTEST").strip().upper()
    salutation = str(spec.get("salutation", "Dear Sirs,") or "Dear Sirs,").strip()
    meta_r3_left = str(spec.get("meta_r3_left", "VOYAGE NO.:") or "VOYAGE NO.:").strip().upper()
    meta_r3_right = str(spec.get("meta_r3_right", "VESSEL POSITION:") or "VESSEL POSITION:").strip().upper()
    if not meta_r3_left.endswith(":"):
        meta_r3_left += ":"
    if not meta_r3_right.endswith(":"):
        meta_r3_right += ":"
    body_text = str(spec.get("body_text", "") or "")
    data_tables: List[Dict[str, Any]] = spec.get("data_tables") or []
    sig_style = str(spec.get("signature_style", SIGNATURE_STYLES[0]) or SIGNATURE_STYLES[0])

    # ---- 1. LETTERHEAD TABLE (1x1, 178 mm) ----
    t_lh = doc.add_table(rows=1, cols=1)
    _setup_table_xml(t_lh, [FULL_WIDTH_DXA], border_color=None)
    c_lh = t_lh.cell(0, 0)
    _style_cell(
        c_lh,
        margins=(0, 36, 0, 0),
        borders={"bottom": ("single", 14, HEX_NAVY)},
    )
    p_lh0 = c_lh.paragraphs[0]
    p_lh0.paragraph_format.space_before = Pt(0)
    p_lh0.paragraph_format.space_after = Pt(1)
    p_lh1 = c_lh.add_paragraph()
    p_lh1.paragraph_format.space_before = Pt(0)
    p_lh1.paragraph_format.space_after = Pt(0)

    if "M/T" in issuer_type:
        _add_run(p_lh0, "M/T ", size_pt=10.0, bold=True, color=NAVY)
        _add_run(p_lh0, "__________________________________", size_pt=10.0, color=LINE_GRAY)
        _add_run(p_lh1, "IMO No.: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "____________", size_pt=7.0, color=LINE_GRAY)
        _add_run(p_lh1, "   |   Flag: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "____________", size_pt=7.0, color=LINE_GRAY)
        _add_run(p_lh1, "   |   Call Sign: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "________", size_pt=7.0, color=LINE_GRAY)
    elif "Requestor" in issuer_type or "Company" in issuer_type:
        _add_run(p_lh0, "REQUESTOR / COMPANY LETTERHEAD", size_pt=9.5, bold=True, color=NAVY)
        _add_run(p_lh1, "Company Name: ", size_pt=7.5, color=MUTED)
        _add_run(p_lh1, "_____________________________________________________", size_pt=7.5, color=LINE_GRAY)
    elif "Surveyor" in issuer_type:
        _add_run(p_lh0, "SURVEY COMPANY / INSPECTOR LETTERHEAD", size_pt=9.5, bold=True, color=NAVY)
        _add_run(p_lh1, "Survey Company: ", size_pt=7.5, color=MUTED)
        _add_run(p_lh1, "__________________________", size_pt=7.5, color=LINE_GRAY)
        _add_run(p_lh1, "   |   Tel/Email: ", size_pt=7.5, color=MUTED)
        _add_run(p_lh1, "______________", size_pt=7.5, color=LINE_GRAY)
    else:
        _add_run(p_lh0, "M/V ", size_pt=10.0, bold=True, color=NAVY)
        _add_run(p_lh0, "__________________________________", size_pt=10.0, color=LINE_GRAY)
        _add_run(p_lh1, "IMO No.: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "____________", size_pt=7.0, color=LINE_GRAY)
        _add_run(p_lh1, "   |   Flag: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "____________", size_pt=7.0, color=LINE_GRAY)
        _add_run(p_lh1, "   |   Call Sign: ", size_pt=7.0, color=MUTED)
        _add_run(p_lh1, "________", size_pt=7.0, color=LINE_GRAY)

    sp1 = doc.add_paragraph()
    sp1.paragraph_format.space_before = Pt(3)
    sp1.paragraph_format.space_after = Pt(0)

    # ---- 2. TITLE BANNER (1x1, 178 mm) ----
    t_title = doc.add_table(rows=1, cols=1)
    _setup_table_xml(t_title, [FULL_WIDTH_DXA], border_color=None)
    c_t = t_title.cell(0, 0)
    _style_cell(
        c_t,
        fill_hex=HEX_TINT,
        margins=(50, 50, 95, 95),
        borders={
            "top": ("single", 4, HEX_BORDER),
            "bottom": ("single", 4, HEX_BORDER),
            "left": ("single", 24, HEX_NAVY),
            "right": ("single", 4, HEX_BORDER),
        },
    )
    p_t = c_t.paragraphs[0]
    p_t.paragraph_format.space_after = Pt(0)
    _add_run(p_t, title_en, size_pt=10.0, bold=True, color=NAVY)

    sp2 = doc.add_paragraph()
    sp2.paragraph_format.space_before = Pt(3)
    sp2.paragraph_format.space_after = Pt(0)

    # ---- 3. 3x4 METADATA GRID (32.0 / 90.2 / 27.0 / 28.8 mm) ----
    t_meta = doc.add_table(rows=3, cols=4)
    _setup_table_xml(t_meta, META_WIDTHS_DXA, border_color=HEX_BORDER)
    meta_rows = [
        ("TO:", "", "DATE:", "__DATE_PICKER__"),
        ("CC:", "", "PORT / LOCATION:", ""),
        (meta_r3_left, "", meta_r3_right, ""),
    ]
    for ri, (l1, v1, l2, v2) in enumerate(meta_rows):
        row = t_meta.rows[ri]
        _set_row_height(row, 430, cant_split=True)
        for ci, val in enumerate((l1, v1, l2, v2)):
            c = row.cells[ci]
            is_lbl = ci in (0, 2)
            _style_cell(
                c,
                fill_hex=HEX_ZEBRA if is_lbl else None,
                margins=(40, 40, 60, 60),
                valign="center",
            )
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if val == "__DATE_PICKER__":
                p._p.append(_make_date_picker_sdt(id_gen, sz_half_pt="15"))
            elif val:
                _add_run(p, val, size_pt=7.5, bold=is_lbl, color=NAVY if is_lbl else CHARCOAL)

    # ---- 4. SALUTATION + BODY PARAGRAPHS ----
    if salutation:
        p_sal = doc.add_paragraph()
        p_sal.paragraph_format.space_before = Pt(5.5)
        p_sal.paragraph_format.space_after = Pt(3.5)
        _add_run(p_sal, salutation, size_pt=9.0, bold=True, color=CHARCOAL)

    body_lines = body_text.replace("\r\n", "\n").split("\n")
    for raw_line in body_lines:
        line = raw_line.strip()
        if not line:
            continue
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.line_spacing = 1.15
        if line.startswith("[  ]") or line.startswith("[ ]") or line.startswith("•") or line.startswith("- "):
            p.paragraph_format.space_after = Pt(2.4)
            p.paragraph_format.left_indent = Mm(4)
            if line.startswith("- "):
                line = "•  " + line[2:].strip()
            elif line.startswith("[ ]"):
                line = "[  ]" + line[3:]
        else:
            p.paragraph_format.space_after = Pt(4.4)
        _append_smart_body_runs(p, line, id_gen, size_pt=9.0)

    # ---- 5. OPTIONAL DATA TABLES ----
    for dt in data_tables:
        headers = [str(h).strip() for h in dt.get("headers", []) if str(h).strip() != "" or True]
        rows_data = dt.get("rows", [])
        if not headers:
            continue
        ncols = len(headers)
        nrows = max(1, len(rows_data))
        col_w = [FULL_WIDTH_DXA // ncols] * ncols
        col_w[-1] += FULL_WIDTH_DXA - sum(col_w)

        tbl = doc.add_table(rows=1 + nrows, cols=ncols)
        _setup_table_xml(tbl, col_w, border_color=HEX_BORDER)

        # Header row
        _set_row_height(tbl.rows[0], 300, cant_split=True)
        for ci, h_txt in enumerate(headers):
            c = tbl.rows[0].cells[ci]
            _style_cell(c, fill_hex=HEX_NAVY, margins=(35, 35, 55, 55), valign="center")
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            _add_run(p, h_txt, size_pt=7.8, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

        # Body rows
        for ri in range(nrows):
            r_vals = rows_data[ri] if ri < len(rows_data) else [""] * ncols
            _set_row_height(tbl.rows[ri + 1], 320, cant_split=True)
            fill = HEX_ZEBRA if ri % 2 == 1 else "FFFFFF"
            for ci in range(ncols):
                c = tbl.rows[ri + 1].cells[ci]
                _style_cell(c, fill_hex=fill, margins=(35, 35, 55, 55), valign="center")
                p = c.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                val = str(r_vals[ci]) if ci < len(r_vals) else ""
                if val.strip():
                    _append_smart_body_runs(p, val.strip(), id_gen, size_pt=8.0)

        sp_t = doc.add_paragraph()
        sp_t.paragraph_format.space_before = Pt(2)
        sp_t.paragraph_format.space_after = Pt(0)

    # Spacer before signature block
    sp_sig = doc.add_paragraph()
    sp_sig.paragraph_format.space_before = Pt(5)
    sp_sig.paragraph_format.space_after = Pt(0)

    # ---- 6. SIGNATURE & ACKNOWLEDGMENT BLOCK ----
    vessel_prefix = "M/T" if "M/T" in issuer_type else "M/V"

    if "Bunkering" in sig_style:
        t_sig = doc.add_table(rows=1, cols=3)
        _setup_table_xml(t_sig, [3364, 3364, 3363], border_color=None)
        _set_row_height(t_sig.rows[0], 1100, cant_split=True)
        cols_cfg = [
            ("MASTER / C/O OF BUNKER BARGE", "Receipt Acknowledged:", "_____________________", "Name, Date & Barge Stamp", True),
            ("CHIEF ENGINEER", f"{vessel_prefix} ", "_____________________", "Name & Signature", False),
            ("MASTER", f"{vessel_prefix} ", "_____________________", "Name & Ship's Stamp", False),
        ]
        for ci, (hdr, sub_lbl, line_str, foot, tinted) in enumerate(cols_cfg):
            c = t_sig.cell(0, ci)
            _style_cell(
                c,
                fill_hex=HEX_ZEBRA if tinted else None,
                margins=(50, 50, 60, 60),
                borders={
                    "top": ("single", 6, HEX_NAVY),
                    "bottom": ("single", 4, HEX_BORDER),
                    "left": ("single", 4, HEX_BORDER),
                    "right": ("single", 4, HEX_BORDER),
                },
            )
            p0 = c.paragraphs[0]
            p0.paragraph_format.space_after = Pt(4)
            _add_run(p0, hdr, size_pt=7.5, bold=True, color=NAVY)
            p1 = c.add_paragraph()
            p1.paragraph_format.space_after = Pt(14)
            _add_run(p1, sub_lbl, size_pt=7.5, color=CHARCOAL)
            if sub_lbl.endswith(" "):
                _add_run(p1, "________________", size_pt=7.5, color=LINE_GRAY)
            p2 = c.add_paragraph()
            p2.paragraph_format.space_after = Pt(2)
            _add_run(p2, line_str, size_pt=7.5, color=LINE_GRAY)
            p3 = c.add_paragraph()
            p3.paragraph_format.space_after = Pt(0)
            _add_run(p3, foot, size_pt=7.2, color=MUTED)

    elif "For Receipt Only" in sig_style:
        t_sig = doc.add_table(rows=1, cols=2)
        _setup_table_xml(t_sig, [4649, 5442], border_color=None)
        _set_row_height(t_sig.rows[0], 1100, cant_split=True)

        c0 = t_sig.cell(0, 0)
        _style_cell(c0, margins=(50, 50, 25, 75))
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(4)
        _add_run(p0, "ATTENDING SURVEYOR / INSPECTOR", size_pt=8.0, bold=True, color=NAVY)
        p1 = c0.add_paragraph()
        p1.paragraph_format.space_after = Pt(18)
        _add_run(p1, "Company: ", size_pt=7.5, color=CHARCOAL)
        _add_run(p1, "________________________________", size_pt=7.5, color=LINE_GRAY)
        p2 = c0.add_paragraph()
        p2.paragraph_format.space_after = Pt(2)
        _add_run(p2, "__________________________________", size_pt=7.5, color=LINE_GRAY)
        p3 = c0.add_paragraph()
        p3.paragraph_format.space_after = Pt(0)
        _add_run(p3, "Name, Signature & Stamp", size_pt=7.4, color=MUTED)

        c1 = t_sig.cell(0, 1)
        _style_cell(
            c1,
            fill_hex=HEX_ZEBRA,
            margins=(50, 50, 80, 70),
            borders={
                "top": ("single", 6, HEX_NAVY),
                "bottom": ("single", 4, HEX_BORDER),
                "left": ("single", 4, HEX_BORDER),
                "right": ("single", 4, HEX_BORDER),
            },
        )
        p10 = c1.paragraphs[0]
        p10.paragraph_format.space_after = Pt(3)
        _add_run(p10, "RECEIPT ACKNOWLEDGED — VESSEL", size_pt=8.0, bold=True, color=NAVY)
        p11 = c1.add_paragraph()
        p11.paragraph_format.space_after = Pt(2)
        _add_run(p11, f"Master / Chief Officer of {vessel_prefix} ", size_pt=7.5, bold=True, color=CHARCOAL)
        _add_run(p11, "__________________", size_pt=7.5, color=LINE_GRAY)
        p12 = c1.add_paragraph()
        p12.paragraph_format.space_after = Pt(2)
        _add_run(p12, "For Receipt Only — Contents & Liability Not Admitted", size_pt=7.4, italic=True, color=NAVY)
        p13 = c1.add_paragraph()
        p13.paragraph_format.space_after = Pt(12)
        _add_run(p13, "All Owners' Rights Expressly Reserved", size_pt=7.4, italic=True, color=NAVY)
        p14 = c1.add_paragraph()
        p14.paragraph_format.space_after = Pt(2)
        _add_run(p14, "___________________________", size_pt=7.5, color=LINE_GRAY)
        p15 = c1.add_paragraph()
        p15.paragraph_format.space_after = Pt(0)
        _add_run(p15, "Name, Date, Signature & Ship's Stamp", size_pt=7.3, color=MUTED)

    elif "Requestor" in sig_style:
        t_sig = doc.add_table(rows=1, cols=1)
        _setup_table_xml(t_sig, [FULL_WIDTH_DXA], border_color=None)
        c0 = t_sig.cell(0, 0)
        _style_cell(
            c0,
            fill_hex=HEX_ZEBRA,
            margins=(55, 55, 80, 80),
            borders={
                "top": ("single", 6, HEX_NAVY),
                "bottom": ("single", 4, HEX_BORDER),
                "left": ("single", 4, HEX_BORDER),
                "right": ("single", 4, HEX_BORDER),
            },
        )
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(4)
        _add_run(p0, "FOR AND ON BEHALF OF THE REQUESTING COMPANY", size_pt=8.0, bold=True, color=NAVY)
        p1 = c0.add_paragraph()
        p1.paragraph_format.space_after = Pt(4)
        _add_run(p1, "Company Full Name & Address: ", size_pt=7.8, color=CHARCOAL)
        _add_run(p1, "_________________________________________________________________", size_pt=7.8, color=LINE_GRAY)
        p2 = c0.add_paragraph()
        p2.paragraph_format.space_after = Pt(0)
        _add_run(p2, "Authorised Name & Title: ", size_pt=7.8, color=CHARCOAL)
        _add_run(p2, "_________________________", size_pt=7.8, color=LINE_GRAY)
        _add_run(p2, "   Signature & Company Seal: ", size_pt=7.8, color=CHARCOAL)
        _add_run(p2, "_________________________", size_pt=7.8, color=LINE_GRAY)

    else:
        # Standard 2-col Master + Clean RECEIPT ACKNOWLEDGED (handwritten Date & Time line)
        t_sig = doc.add_table(rows=1, cols=2)
        _setup_table_xml(t_sig, [4649, 5442], border_color=None)
        _set_row_height(t_sig.rows[0], 1100, cant_split=True)

        c0 = t_sig.cell(0, 0)
        _style_cell(c0, margins=(50, 50, 25, 75))
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(2)
        _add_run(p0, "Yours faithfully,", size_pt=8.2, italic=True, color=MUTED)
        p1 = c0.add_paragraph()
        p1.paragraph_format.space_before = Pt(20)
        p1.paragraph_format.space_after = Pt(2)
        _add_run(p1, "__________________________________", size_pt=8.0, color=LINE_GRAY)
        p2 = c0.add_paragraph()
        p2.paragraph_format.space_after = Pt(1)
        _add_run(p2, f"Master of {vessel_prefix} ", size_pt=8.0, bold=True, color=NAVY)
        _add_run(p2, "______________________", size_pt=8.0, color=LINE_GRAY)
        p3 = c0.add_paragraph()
        p3.paragraph_format.space_after = Pt(0)
        _add_run(p3, "Name: ", size_pt=7.4, color=MUTED)
        _add_run(p3, "____________________", size_pt=7.4, color=LINE_GRAY)
        _add_run(p3, " | Ship's Stamp", size_pt=7.4, color=MUTED)

        c1 = t_sig.cell(0, 1)
        _style_cell(
            c1,
            fill_hex=HEX_ZEBRA,
            margins=(50, 50, 80, 70),
            borders={
                "top": ("single", 6, HEX_NAVY),
                "bottom": ("single", 4, HEX_BORDER),
                "left": ("single", 4, HEX_BORDER),
                "right": ("single", 4, HEX_BORDER),
            },
        )
        p10 = c1.paragraphs[0]
        p10.paragraph_format.space_after = Pt(3)
        _add_run(p10, "RECEIPT ACKNOWLEDGED", size_pt=8.0, bold=True, color=NAVY)

        for lbl_txt, blank_str in [
            ("On behalf of: ", "_______________________________"),
            ("Name & Title: ", "______________________________"),
            ("Date & Time:  ", "_____________________________"),
            ("Signature & Stamp: ", "_________________________"),
        ]:
            pl = c1.add_paragraph()
            pl.paragraph_format.space_before = Pt(2)
            pl.paragraph_format.space_after = Pt(1.5)
            _add_run(pl, lbl_txt, size_pt=7.5, color=CHARCOAL)
            _add_run(pl, blank_str, size_pt=7.5, color=LINE_GRAY)

    doc.save(output_path)
    return output_path


_VESSEL_STOP_WORDS = {
    "ARRIVED", "AT", "ON", "IN", "OF", "IS", "WAS", "WERE", "HAS", "HAVE", "HAD",
    "BEEN", "COMPLETED", "COMMENCED", "SAILED", "BERTHED", "ANCHORED", "ANCHORAGE",
    "LOADING", "DISCHARGING", "BUNKERING", "SHIFTING", "OFF", "TO", "FROM", "FOR",
    "WITH", "BY", "UNDER", "HEREBY", "DATED", "THE", "AND", "OR", "THAT", "WHICH",
    "WHO", "WHILE", "WHILST", "DURING", "UPON", "AS", "PER", "SHALL", "WILL",
    "MAY", "CAN", "NOT", "NOW", "LYING", "PROCEEDING", "ASSISTED", "STRUCK",
    "PORT", "BERTH", "TERMINAL", "HOLD", "HOLDS", "CARGO", "MASTER", "OWNERS",
}


def _replace_vessel_mentions(text: str, known_vessel: str = "") -> str:
    """Normalize M/V, MV, M.V., M/T, MT, M.T. + blank/placeholder/old vessel name into M/V ______________________."""
    out = text

    # 1. Explicit placeholders like [VESSEL NAME], {VESSEL}, <SHIP NAME>
    out = re.sub(
        r"\b(?:M/V|M\.V\.|MV)\s*(?:\[[^\]]{1,25}\]|\{[^}]{1,25}\}|<[^>]{1,25}>|__+|\.{3,})",
        "M/V ______________________",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\b(?:M/T|M\.T\.|MT)\s*(?:\[[^\]]{1,25}\]|\{[^}]{1,25}\}|<[^>]{1,25}>|__+|\.{3,})",
        "M/T ______________________",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"(?:\[(?:VESSEL|SHIP)\s*NAME\]|\{(?:VESSEL|SHIP)_?NAME\}|<(?:VESSEL|SHIP)\s*NAME>)",
        "M/V ______________________",
        out,
        flags=re.IGNORECASE,
    )

    # 2. If user's known vessel name appears after M/V / MV / M.V. / M/T, convert it cleanly
    kv = re.sub(r"^(?:M/[VT]|M\.[VT]\.|M[VT])\s+", "", (known_vessel or "").strip(), flags=re.IGNORECASE).strip()
    if kv and len(kv) >= 3:
        kv_esc = re.escape(kv)
        out = re.sub(
            rf"\b(M/V|M\.V\.|MV)\s+[\"']?{kv_esc}[\"']?",
            "M/V ______________________",
            out,
            flags=re.IGNORECASE,
        )
        out = re.sub(
            rf"\b(M/T|M\.T\.|MT)\s+[\"']?{kv_esc}[\"']?",
            "M/T ______________________",
            out,
            flags=re.IGNORECASE,
        )

    # 3. Any M/V / MV / M.V. / M/T / M.T. followed by an ALL-CAPS ship name (e.g. "M/V OCEAN STAR")
    # Note: Avoid bare "MT" without slash/dot before numbers (e.g. "72600 MT")
    def _cap_vessel_sub(m: re.Match) -> str:
        prefix_raw = m.group(1).upper()
        prefix = "M/T" if "T" in prefix_raw else "M/V"
        tail = m.group(2)
        tokens = tail.split()
        ship_tokens = []
        rest_start = 0
        for idx, tok in enumerate(tokens):
            clean = tok.strip("\",.'();:")
            # Stop if blank already, lowercase word, or maritime stop-word
            if not clean or "_" in clean:
                break
            if clean.upper() in _VESSEL_STOP_WORDS:
                break
            # Ship names in LOPs are uppercase letters/digits/hyphens
            if re.fullmatch(r"[A-Z][A-Z0-9\-']{1,}", clean) or (ship_tokens and re.fullmatch(r"[0-9IVX]+", clean)):
                ship_tokens.append(tok)
                rest_start = idx + 1
                # If token ended with punctuation like comma/period, stop after it
                if tok.endswith((",", ".", ";", ")")):
                    break
            else:
                break
        if not ship_tokens:
            return m.group(0)
        trailing_punct = ""
        if ship_tokens[-1].endswith((",", ".", ";", ")")):
            trailing_punct = ship_tokens[-1][-1]
        rest = " ".join(tokens[rest_start:])
        return f"{prefix} ______________________{trailing_punct}" + (f" {rest}" if rest else "")

    out = re.sub(
        r"\b(M/V|M\.V\.|MV|M/T|M\.T\.)\s+([A-Z\"'][^\n]{1,60})",
        _cap_vessel_sub,
        out,
    )
    return out


def _replace_position_mentions(text: str) -> str:
    """Normalize Lat/Long coordinates & position placeholders into auto-filled Vessel Position blanks."""
    out = text

    # Full Lat ... Long ... coordinates (supports LAT 23-12.0N LONG 036-24.8E, Lat. 23°12.0' N, Long. 046°24.8' W, blanks)
    coord_pat = (
        r"(?:Lat(?:itude)?\.?\s*:?\s*[\d_°'\"′″\.\-\s]{3,22}\s*[NS](?:/S)?)"
        r"\s*[,;/\-\s]*\s*"
        r"(?:Long(?:itude)?|Lon)\.?\s*:?\s*[\d_°'\"′″\.\-\s]{3,24}\s*[EW](?:/W)?"
    )
    out = re.sub(
        rf"(?:at\s+)?(?:vessel\s+)?position\s*:?\s*{coord_pat}",
        "at position ______________________",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        rf"(?:\bat\s+)?{coord_pat}",
        "at position ______________________",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\bat\s+at\s+position\b", "at position", out, flags=re.IGNORECASE)

    # Explicit position placeholders
    out = re.sub(
        r"(?:at\s+)?(?:vessel\s+)?position\s*:?\s*(?:\[[^\]]{1,25}\]|<[^>]{1,25}>|\.{3,}|_{2,})",
        "at position ______________________",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\[(?:VESSEL\s+)?POSITION\]|\{(?:VESSEL_)?POSITION\}|<(?:VESSEL\s+)?POSITION>",
        "at position ______________________",
        out,
        flags=re.IGNORECASE,
    )
    return out


def _replace_date_and_time_mentions(text: str) -> str:
    """Convert blank or pre-filled dates and times into interactive DD/MMM/YY and HH:MM tokens."""
    out = text

    # ---- DATES -> DD/MMM/YY ----
    # Underscore/dot blank dates
    out = re.sub(r"_{2,}\s*[/\-]\s*_{2,}\s*[/\-]\s*(?:20)?_{2,}", "DD/MMM/YY", out)
    out = re.sub(r"\.{2,}\s*[/\-]\s*\.{2,}\s*[/\-]\s*(?:20)?\.{2,}", "DD/MMM/YY", out)
    # Placeholder tokens
    out = re.sub(r"\b(?:DD|dd)[/\-.](?:MMM?|mmm?)[/\-.](?:YYYY|YY|yyyy|yy)\b", "DD/MMM/YY", out)
    out = re.sub(r"\[DATE\]|\{DATE\}|<DATE>", "DD/MMM/YY", out, flags=re.IGNORECASE)
    # Pre-filled dates: 01/Dec/26, 12-Dec-2026, 01.Dec.2026
    out = re.sub(
        r"\b\d{1,2}[/\-.](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[/\-.]\d{2,4}\b",
        "DD/MMM/YY",
        out,
        flags=re.IGNORECASE,
    )
    # Pre-filled dates: 12 December 2026, 12th Dec 2026, 12 Dec, 2026
    out = re.sub(
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?,?\s+\d{2,4}\b",
        "DD/MMM/YY",
        out,
        flags=re.IGNORECASE,
    )
    # Pre-filled dates: December 12, 2026 / Dec 12, 2026
    out = re.sub(
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b",
        "DD/MMM/YY",
        out,
        flags=re.IGNORECASE,
    )
    # Pre-filled numeric dates: 12/12/2026, 01-12-26, 12.12.2026, 2026-12-12
    out = re.sub(r"\b(?:0?[1-9]|[12]\d|3[01])[/\-.](?:0?[1-9]|1[0-2])[/\-.](?:19|20)?\d{2}\b", "DD/MMM/YY", out)
    out = re.sub(r"\b20\d{2}[/\-](?:0[1-9]|1[0-2])[/\-](?:0[1-9]|[12]\d|3[01])\b", "DD/MMM/YY", out)

    # ---- TIMES -> HH:MM ----
    # Blank times & placeholders
    out = re.sub(r"_{2,}\s*:\s*_{2,}", "HH:MM", out)
    out = re.sub(r"\.{2,}\s*:\s*\.{2,}", "HH:MM", out)
    out = re.sub(r"\b(?:HH|hh):(?:MM|mm)\b|\[TIME\]|\{TIME\}|<TIME>", "HH:MM", out, flags=re.IGNORECASE)
    # Blank hours right after at/from/to/until/of before hrs/LT/UTC (not durations like "total: ____ hrs")
    out = re.sub(
        r"(\b(?:at|from|to|until|of)\s+)(?:_{2,}|\.{3,})(?=\s*(?:hrs\.?|hours|LT|UTC|GMT)\b)",
        r"\1HH:MM",
        out,
        flags=re.IGNORECASE,
    )
    # Pre-filled HH:MM (e.g. 08:30, 14:00, 23:45)
    out = re.sub(r"\b(?:[01]\d|2[0-3]):[0-5]\d\b", "HH:MM", out)
    # Pre-filled 4-digit maritime time (e.g. 0830 hrs, 1400 LT, 0415 UTC)
    out = re.sub(
        r"\b(?:[01]\d|2[0-3])[0-5]\d(?=\s*(?:hrs\.?|hours|LT|UTC|GMT)\b)",
        "HH:MM",
        out,
        flags=re.IGNORECASE,
    )

    return out


def auto_sync_line(text: str, known_vessel: str = "") -> str:
    """Normalize a single LOP line so Vessel Name, Position, Date, Time, and Checkboxes are in Auto Mode."""
    t = text.replace("\t", "  ").strip()
    if not t:
        return ""
    # Normalize unicode checkboxes to standard [  ]
    t = re.sub(r"[☐□■▪]|(\[\s*\])", "[  ]", t)
    # 1. Position first (so lat/long hyphens are never mistaken for dates)
    t = _replace_position_mentions(t)
    # 2. Vessel Name
    t = _replace_vessel_mentions(t, known_vessel=known_vessel)
    # 3. Dates & Times
    t = _replace_date_and_time_mentions(t)
    # 4. Remaining dot-fill blanks -> underscores
    t = re.sub(r"\.{5,}", lambda m: "_" * min(28, len(m.group(0))), t)
    return t


def auto_sync_body_text(body_text: str, known_vessel: str = "") -> str:
    """Apply Auto-Mode token conversion line-by-line across an entire LOP body text."""
    lines = body_text.replace("\r\n", "\n").split("\n")
    out_lines = []
    for ln in lines:
        if not ln.strip():
            out_lines.append("")
        else:
            out_lines.append(auto_sync_line(ln, known_vessel=known_vessel))
    return "\n".join(out_lines)


def _normalize_imported_line(text: str, known_vessel: str = "") -> str:
    return auto_sync_line(text, known_vessel=known_vessel)


def _is_boilerplate_header_or_sig(line: str) -> bool:
    low = line.lower().strip()
    if not low:
        return True
    if low in ("without prejudice", "dear sirs,", "dear sir,", "gentlemen,", "to whom it may concern,", "yours faithfully,", "yours truly,", "receipt acknowledged"):
        return True
    if re.match(r"^(to|cc|from|date|port|berth|voyage|voyage no\.?|ref|ref no\.?|imo no\.?|position|vessel position)\s*:", low):
        return True
    if re.match(r"^(m/v|m\.v\.|mv|m/t|m\.t\.|mt)\s+[_.\s]*$", low):
        return True
    if re.match(r"^(?:M/V|M\.V\.|MV|M/T|M\.T\.|MT|m/v|m\.v\.|mv|m/t|m\.t\.|mt)\s+[A-Z0-9\s\-'\"]{2,35}$", line.strip()) and len(line.strip()) < 45:
        return True
    if "master of m/v" in low or "master of m/t" in low or "ship's stamp" in low or "signature & stamp" in low:
        return True
    if re.fullmatch(r"[_.\-\s]{8,}", low):
        return True
    return False


def import_source_document(file_path: str, known_vessel: str = "") -> Dict[str, Any]:
    """
    Extract Title, Salutation, cleaned Auto-Mode Body Text, and any Data Tables from an existing
    .docx, .doc (on Windows with MS Word), or .txt file so it auto-syncs into software format.
    """
    ext = os.path.splitext(file_path)[1].lower()
    base_title = os.path.splitext(os.path.basename(file_path))[0].replace("_", " ").replace("-", " ").strip().upper()

    tmp_converted: Optional[str] = None
    try:
        if ext == ".txt":
            raw = open(file_path, "r", encoding="utf-8", errors="replace").read()
            raw_lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
            raw_tables: List[Dict[str, Any]] = []
        elif ext == ".docx":
            read_path = file_path

            d = Document(read_path)
            raw_lines = []
            for p in d.paragraphs:
                txt = "".join(t.text or "" for t in p._p.findall(f".//{qn('w:t')}")).strip()
                if txt:
                    raw_lines.append(txt)

            raw_tables = []
            for tbl in d.tables:
                if len(tbl.rows) < 2 or len(tbl.columns) < 2:
                    continue
                first_row = [c.text.strip() for c in tbl.rows[0].cells]
                joined_first = " ".join(first_row).upper()
                # Skip standard letterhead, 4-col TO/DATE metadata, and signature tables
                if len(tbl.columns) == 4 and first_row[0].endswith(":") and first_row[2].endswith(":"):
                    continue
                if any(k in joined_first for k in ("IMO NO", "RECEIPT ACKNOWLEDGED", "YOURS FAITHFULLY", "MASTER OF M/V", "NOR TENDERED")):
                    continue
                grid = []
                for r in tbl.rows[1:]:
                    grid.append([_normalize_imported_line(c.text.strip(), known_vessel=known_vessel) for c in r.cells])
                raw_tables.append({"headers": first_row, "rows": grid})
        else:
            raise ValueError(f"Unsupported file format: {ext}. Please select a .docx or .txt file.")

        detected_title = ""
        detected_salutation = "Dear Sirs,"
        body_lines: List[str] = []

        for ln in raw_lines:
            low = ln.lower().strip()
            if low in ("dear sirs,", "dear sir,", "gentlemen,", "to whom it may concern,"):
                detected_salutation = ln.strip()
                continue
            if not detected_title and any(
                k in low for k in ("letter of protest", "note of protest", "notice of", "letter of indemnity", "certificate", "agreement", "declaration", "protest for", "protest on", "confirmation")
            ) and len(ln) <= 110:
                detected_title = ln.strip().upper()
                continue
            if _is_boilerplate_header_or_sig(ln):
                continue
            norm = _normalize_imported_line(ln, known_vessel=known_vessel)
            if norm:
                body_lines.append(norm)

        if not detected_title:
            detected_title = base_title if "PROTEST" in base_title or "NOTICE" in base_title else f"LETTER OF PROTEST — {base_title}"

        return {
            "title_en": detected_title,
            "salutation": detected_salutation,
            "body_text": "\n\n".join(body_lines),
            "data_tables": raw_tables,
        }
    finally:
        if tmp_converted and os.path.exists(tmp_converted):
            try:
                os.remove(tmp_converted)
            except Exception:
                pass
