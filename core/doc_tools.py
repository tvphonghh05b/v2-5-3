import os
import re
import threading
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Mm, Pt, RGBColor


NAVY_HEX = "1B365D"
ZEBRA_HEX = "F4F7FA"
BORDER_HEX = "CBD5E1"
CODE_BG_HEX = "F1F5F9"
NAVY_RGB = RGBColor(0x1B, 0x36, 0x5D)
CHARCOAL_RGB = RGBColor(0x1E, 0x29, 0x3B)
MUTED_RGB = RGBColor(0x64, 0x74, 0x8B)


def _shade_docx_cell(cell, hex_color: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def _clean_cell_text(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"[ \t]+", " ", str(val).replace("\r\n", "\n")).strip()


def _parse_numeric_if_clean(text: str) -> Any:
    s = (text or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"0\d+", s):
        return s
    cleaned = s.replace(",", "")
    if re.fullmatch(r"[-+]?\d+", cleaned):
        try:
            return int(cleaned)
        except ValueError:
            return s
    if re.fullmatch(r"[-+]?\d+\.\d+", cleaned):
        try:
            return float(cleaned)
        except ValueError:
            return s
    return s


def _obj_in_any_bbox(obj: Dict[str, Any], bboxes: List[Tuple[float, float, float, float]], tol: float = 2.0) -> bool:
    """Return True if a pdfplumber char/object center lies inside any table bounding box."""
    if "x0" not in obj or "top" not in obj:
        return False
    cx = (float(obj["x0"]) + float(obj.get("x1", obj["x0"]))) / 2.0
    cy = (float(obj["top"]) + float(obj.get("bottom", obj["top"]))) / 2.0
    for (bx0, btop, bx1, bbot) in bboxes:
        if (bx0 - tol) <= cx <= (bx1 + tol) and (btop - tol) <= cy <= (bbot + tol):
            return True
    return False


def _write_docx_paragraphs(doc: Document, raw_text: str) -> int:
    added = 0
    if not raw_text or not raw_text.strip():
        return 0
    blocks = re.split(r"\n{2,}", raw_text.strip())
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        for ln in lines:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            r = p.add_run(ln)
            r.font.name = "Arial"
            r.font.size = Pt(10)
            if len(ln) <= 85 and ln.isupper() and any(ch.isalpha() for ch in ln):
                r.bold = True
                r.font.color.rgb = NAVY_RGB
            added += 1
    return added


def _write_docx_table(doc: Document, tbl_data: List[List[Any]]) -> bool:
    clean_rows = []
    for row in tbl_data:
        if not row:
            continue
        c_row = [_clean_cell_text(c) for c in row]
        if any(c_row):
            clean_rows.append(c_row)
    if not clean_rows:
        return False
    max_cols = max(len(r) for r in clean_rows)
    if max_cols < 1:
        return False
    w_tbl = doc.add_table(rows=len(clean_rows), cols=max_cols)
    w_tbl.style = "Table Grid"
    for ri, r_vals in enumerate(clean_rows):
        for ci in range(max_cols):
            cell = w_tbl.cell(ri, ci)
            val = r_vals[ci] if ci < len(r_vals) else ""
            cell.text = ""
            cp = cell.paragraphs[0]
            cp.paragraph_format.space_before = Pt(1)
            cp.paragraph_format.space_after = Pt(1)
            cr = cp.add_run(val)
            cr.font.name = "Arial"
            cr.font.size = Pt(8.8)
            if ri == 0:
                cr.bold = True
                cr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                _shade_docx_cell(cell, NAVY_HEX)
            elif ri % 2 == 0:
                _shade_docx_cell(cell, ZEBRA_HEX)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)
    return True


# ==========================================================
# 1. OFFLINE PDF -> WORD (.DOCX) — DEDUPLICATED & TOP-TO-BOTTOM ORDERED
# ==========================================================
def convert_pdf_to_word(
    pdf_path: str,
    output_docx_path: str,
    include_tables: bool = True,
    keep_page_breaks: bool = True,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Convert PDF -> Word (.docx) 100% offline.
    Filters table bounding boxes out of plain text extraction so table content is NEVER duplicated,
    and interleaves paragraphs and tables in natural top-to-bottom reading order.
    """
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"Không tìm thấy file PDF: {pdf_path}")

    doc = Document()
    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(18)
        sec.bottom_margin = Mm(18)
        sec.left_margin = Mm(18)
        sec.right_margin = Mm(18)

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10)
    normal.font.color.rgb = CHARCOAL_RGB

    pages_done = 0
    tables_done = 0
    paras_done = 0

    try:
        import pdfplumber

        with pdfplumber.open(pdf_path) as pdf:
            total_pages = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, start=1):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Đã dừng chuyển đổi PDF sang Word theo yêu cầu.")
                if progress_cb:
                    progress_cb(idx, total_pages, f"Trang {idx}/{total_pages}")

                if idx > 1 and keep_page_breaks:
                    doc.add_page_break()

                found_tables = (page.find_tables() or []) if include_tables else []
                # Sort tables top-to-bottom by their y-top bbox coordinate
                found_tables.sort(key=lambda t: (float(t.bbox[1]), float(t.bbox[0])))
                bboxes = [tuple(float(v) for v in t.bbox) for t in found_tables]

                if not bboxes:
                    raw_text = (page.extract_text() or "").strip()
                    paras_done += _write_docx_paragraphs(doc, raw_text)
                else:
                    # Remove all objects inside table bboxes so text inside tables is never duplicated
                    non_table_page = page.filter(lambda obj, _b=bboxes: not _obj_in_any_bbox(obj, _b))
                    cursor_y = 0.0
                    p_width = float(page.width)
                    p_height = float(page.height)

                    for t_obj in found_tables:
                        _, t_top, _, t_bot = (float(v) for v in t_obj.bbox)
                        # 1. Extract non-table text strictly above this table
                        band_top = max(0.0, cursor_y)
                        band_bot = min(p_height, max(band_top, t_top))
                        if band_bot - band_top >= 2.0:
                            try:
                                cropped = non_table_page.crop((0.0, band_top, p_width, band_bot))
                                band_txt = (cropped.extract_text() or "").strip()
                                paras_done += _write_docx_paragraphs(doc, band_txt)
                            except Exception:
                                pass

                        # 2. Write the Word table cleanly once
                        t_data = t_obj.extract() or []
                        if _write_docx_table(doc, t_data):
                            tables_done += 1

                        cursor_y = max(cursor_y, t_bot)

                    # 3. Extract remaining non-table text below the last table
                    if p_height - cursor_y >= 2.0:
                        try:
                            cropped_tail = non_table_page.crop((0.0, max(0.0, cursor_y), p_width, p_height))
                            tail_txt = (cropped_tail.extract_text() or "").strip()
                            paras_done += _write_docx_paragraphs(doc, tail_txt)
                        except Exception:
                            pass

                pages_done += 1
    except InterruptedError:
        raise
    except Exception:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        total_pages = len(reader.pages)
        for idx, page in enumerate(reader.pages, start=1):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Đã dừng chuyển đổi PDF sang Word theo yêu cầu.")
            if progress_cb:
                progress_cb(idx, total_pages, f"Trang {idx}/{total_pages}")
            if idx > 1 and keep_page_breaks:
                doc.add_page_break()
            txt = (page.extract_text() or "").strip()
            paras_done += _write_docx_paragraphs(doc, txt)
            pages_done += 1

    os.makedirs(os.path.dirname(os.path.abspath(output_docx_path)), exist_ok=True)
    doc.save(output_docx_path)
    return {
        "output_path": output_docx_path,
        "pages": pages_done,
        "paragraphs": paras_done,
        "tables": tables_done,
    }


# ==========================================================
# 2. OFFLINE PDF -> EXCEL (.XLSX)
# ==========================================================
def _style_excel_sheet(ws, header_row_indices: List[int]) -> None:
    hdr_fill = PatternFill(start_color=NAVY_HEX, end_color=NAVY_HEX, fill_type="solid")
    hdr_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Arial", size=9.5, color="1E293B")
    zebra_fill = PatternFill(start_color=ZEBRA_HEX, end_color=ZEBRA_HEX, fill_type="solid")
    thin = Side(border_style="thin", color=BORDER_HEX)
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    hdr_set = set(header_row_indices)
    col_widths: Dict[int, int] = {}

    for r_idx, row in enumerate(ws.iter_rows(), start=1):
        is_hdr = r_idx in hdr_set
        for c_idx, cell in enumerate(row, start=1):
            val_str = str(cell.value or "")
            lines = val_str.splitlines() or [""]
            max_line = max(len(x) for x in lines)
            col_widths[c_idx] = min(56, max(col_widths.get(c_idx, 10), max_line + 4))

            if is_hdr:
                cell.fill = hdr_fill
                cell.font = hdr_font
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = border
            elif val_str != "":
                cell.font = body_font
                cell.alignment = Alignment(
                    horizontal="right" if isinstance(cell.value, (int, float)) else "left",
                    vertical="center",
                    wrap_text=True,
                )
                cell.border = border
                if r_idx % 2 == 0:
                    cell.fill = zebra_fill

    for ci, w in col_widths.items():
        ws.column_dimensions[get_column_letter(ci)].width = max(11, w)
    if 1 in hdr_set:
        ws.freeze_panes = "A2"


def convert_pdf_to_excel(
    pdf_path: str,
    output_xlsx_path: str,
    combine_single_sheet: bool = False,
    fallback_text_lines: bool = True,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"Không tìm thấy file PDF: {pdf_path}")

    import pdfplumber

    wb = openpyxl.Workbook()
    default_ws = wb.active
    pages_processed = 0
    tables_extracted = 0
    rows_written = 0

    if combine_single_sheet:
        ws = default_ws
        ws.title = "Extracted_Data"
        header_rows: List[int] = []
        cur_row = 1

        with pdfplumber.open(pdf_path) as pdf:
            total_pages = len(pdf.pages)
            for p_idx, page in enumerate(pdf.pages, start=1):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Đã dừng chuyển đổi PDF sang Excel theo yêu cầu.")
                if progress_cb:
                    progress_cb(p_idx, total_pages, f"Trang {p_idx}/{total_pages}")

                tables = page.extract_tables() or []
                found_on_page = False
                for tbl in tables:
                    clean_rows = [[_clean_cell_text(c) for c in r] for r in tbl if r and any(_clean_cell_text(c) for c in r)]
                    if not clean_rows:
                        continue
                    found_on_page = True
                    tables_extracted += 1
                    header_rows.append(cur_row)
                    for r_vals in clean_rows:
                        for ci, val in enumerate(r_vals, start=1):
                            ws.cell(row=cur_row, column=ci, value=_parse_numeric_if_clean(val))
                        cur_row += 1
                        rows_written += 1
                    cur_row += 1

                if not found_on_page and fallback_text_lines:
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        header_rows.append(cur_row)
                        ws.cell(row=cur_row, column=1, value=f"Page {p_idx}")
                        ws.cell(row=cur_row, column=2, value="Extracted Text Line")
                        cur_row += 1
                        for ln in txt.splitlines():
                            if ln.strip():
                                ws.cell(row=cur_row, column=1, value=p_idx)
                                ws.cell(row=cur_row, column=2, value=ln.strip())
                                cur_row += 1
                                rows_written += 1
                        cur_row += 1
                pages_processed += 1

        _style_excel_sheet(ws, header_rows)
    else:
        sheets_created = 0
        with pdfplumber.open(pdf_path) as pdf:
            total_pages = len(pdf.pages)
            for p_idx, page in enumerate(pdf.pages, start=1):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Đã dừng chuyển đổi PDF sang Excel theo yêu cầu.")
                if progress_cb:
                    progress_cb(p_idx, total_pages, f"Trang {p_idx}/{total_pages}")

                tables = page.extract_tables() or []
                page_rows_blocks: List[List[List[str]]] = []
                for tbl in tables:
                    clean_rows = [[_clean_cell_text(c) for c in r] for r in tbl if r and any(_clean_cell_text(c) for c in r)]
                    if clean_rows:
                        page_rows_blocks.append(clean_rows)
                        tables_extracted += 1

                if page_rows_blocks:
                    ws = default_ws if sheets_created == 0 else wb.create_sheet()
                    ws.title = f"Page_{p_idx}"
                    sheets_created += 1
                    cur_row = 1
                    hdrs: List[int] = []
                    for blk in page_rows_blocks:
                        hdrs.append(cur_row)
                        for r_vals in blk:
                            for ci, val in enumerate(r_vals, start=1):
                                ws.cell(row=cur_row, column=ci, value=_parse_numeric_if_clean(val))
                            cur_row += 1
                            rows_written += 1
                        cur_row += 1
                    _style_excel_sheet(ws, hdrs)
                elif fallback_text_lines:
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        ws = default_ws if sheets_created == 0 else wb.create_sheet()
                        ws.title = f"Page_{p_idx}_Text"
                        sheets_created += 1
                        ws.cell(row=1, column=1, value="Line #")
                        ws.cell(row=1, column=2, value="Content")
                        cur_row = 2
                        for li, ln in enumerate(txt.splitlines(), start=1):
                            if ln.strip():
                                ws.cell(row=cur_row, column=1, value=li)
                                ws.cell(row=cur_row, column=2, value=ln.strip())
                                cur_row += 1
                                rows_written += 1
                        _style_excel_sheet(ws, [1])
                pages_processed += 1

        if sheets_created == 0:
            default_ws.title = "No_Data"
            default_ws["A1"] = "Không tìm thấy bảng hoặc văn bản đọc được trong PDF (PDF dạng ảnh scan?)."

    os.makedirs(os.path.dirname(os.path.abspath(output_xlsx_path)), exist_ok=True)
    wb.save(output_xlsx_path)
    return {
        "output_path": output_xlsx_path,
        "pages": pages_processed,
        "tables": tables_extracted,
        "rows": rows_written,
    }


# ==========================================================
# 3. OFFLINE PDF MERGE & SPLIT
# ==========================================================
def merge_pdfs(
    pdf_paths: List[str],
    output_pdf_path: str,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Merge multiple PDF files into a single PDF in the exact list order."""
    from pypdf import PdfReader, PdfWriter

    if len(pdf_paths) < 2:
        raise ValueError("Cần chọn ít nhất 2 tệp PDF để gộp.")

    writer = PdfWriter()
    total_files = len(pdf_paths)
    total_pages = 0

    for idx, p in enumerate(pdf_paths, start=1):
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Đã dừng gộp PDF theo yêu cầu.")
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Không tìm thấy tệp PDF: {p}")
        if progress_cb:
            progress_cb(idx, total_files, f"Đang gộp ({idx}/{total_files}): {os.path.basename(p)}")
        reader = PdfReader(p)
        for page in reader.pages:
            writer.add_page(page)
            total_pages += 1

    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)
    with open(output_pdf_path, "wb") as f:
        writer.write(f)

    return {"output_path": output_pdf_path, "files_merged": total_files, "total_pages": total_pages}


def parse_page_ranges(range_expr: str, total_pages: int) -> List[Tuple[str, List[int]]]:
    """
    Parse expressions like '1-3, 5, 7-9' into [(label, [0-based page indices]), ...].
    """
    raw = (range_expr or "").strip()
    if not raw:
        raise ValueError("Vui lòng nhập dải trang cần tách (ví dụ: 1-3, 4-6, 7).")

    groups: List[Tuple[str, List[int]]] = []
    for part in raw.split(","):
        tok = part.strip()
        if not tok:
            continue
        if "-" in tok:
            a_s, b_s = tok.split("-", 1)
            a, b = int(a_s.strip()), int(b_s.strip())
            if a < 1 or b < 1 or a > total_pages or b > total_pages or a > b:
                raise ValueError(f"Dải trang '{tok}' không hợp lệ (file chỉ có {total_pages} trang).")
            groups.append((f"pages_{a}-{b}", list(range(a - 1, b))))
        else:
            p = int(tok)
            if p < 1 or p > total_pages:
                raise ValueError(f"Trang '{tok}' không hợp lệ (file chỉ có {total_pages} trang).")
            groups.append((f"page_{p}", [p - 1]))
    if not groups:
        raise ValueError("Không đọc được dải trang hợp lệ.")
    return groups


def split_pdf(
    pdf_path: str,
    output_dir: str,
    mode: str = "range",  # "range" | "per_page"
    page_ranges: str = "",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Split a PDF by page ranges (e.g. '1-3, 4-6') or into individual single-page PDFs."""
    from pypdf import PdfReader, PdfWriter

    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"Không tìm thấy tệp PDF: {pdf_path}")

    reader = PdfReader(pdf_path)
    total_pages = len(reader.pages)
    if total_pages == 0:
        raise ValueError("Tệp PDF không có trang nào.")

    base = os.path.splitext(os.path.basename(pdf_path))[0]
    os.makedirs(output_dir, exist_ok=True)

    if mode == "per_page":
        groups = [(f"page_{i + 1:03d}", [i]) for i in range(total_pages)]
    else:
        groups = parse_page_ranges(page_ranges, total_pages)

    outputs: List[str] = []
    total_out = len(groups)
    for idx, (lbl, page_indices) in enumerate(groups, start=1):
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Đã dừng tách PDF theo yêu cầu.")
        if progress_cb:
            progress_cb(idx, total_out, f"Đang xuất tệp {idx}/{total_out}: {base}_{lbl}.pdf")
        writer = PdfWriter()
        for pi in page_indices:
            writer.add_page(reader.pages[pi])
        out_p = os.path.join(output_dir, f"{base}_{lbl}.pdf")
        with open(out_p, "wb") as f:
            writer.write(f)
        outputs.append(out_p)

    return {"outputs": outputs, "source_pages": total_pages, "files_created": len(outputs)}


# ==========================================================
# 4. BATCH WHOLE-FILE TRANSLATOR WITH RUN-FORMAT PRESERVATION
# ==========================================================
def _set_paragraph_text_preserve_format(paragraph, new_text: str) -> None:
    """Replace paragraph text while preserving the first non-empty run's font, size, bold, italic & color."""
    runs = list(paragraph.runs)
    if not runs:
        paragraph.text = new_text
        return
    # Pick first non-empty run (or run 0) to keep dominant style
    primary = runs[0]
    for r in runs:
        if r.text and r.text.strip():
            primary = r
            break
    primary.text = new_text
    for r in runs:
        if r is not primary:
            r.text = ""


def _translate_batch_texts(
    items: List[str],
    direction: str,
    dict_engine,
    settings: Dict[str, Any],
    provider_id: str,
    batch_size: int = 12,
    max_batch_chars: int = 2400,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[List[str], str, int]:
    """
    Translate a list of text items efficiently in batches (for AI / Ollama) or per-item (for Offline Dictionary).
    Returns (translated_list, provider_label, api_batches_used).
    """
    total = len(items)
    if total == 0:
        return [], provider_id, 0

    provider_used = provider_id
    out: List[str] = list(items)
    batches_used = 0

    if provider_id == "offline_builtin":
        for idx, txt in enumerate(items, start=1):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Đã dừng dịch tệp theo yêu cầu.")
            if progress_cb:
                progress_cb(idx, total, f"Đang dịch Offline ({idx}/{total})...")
            res = dict_engine.translate_text(txt, direction, settings, provider_id="offline_builtin")
            provider_used = res.get("provider_label", provider_used)
            # Strip glossary footer for clean document replacement
            tr_txt = str(res.get("translation", txt) or txt)
            tr_txt = tr_txt.split("\n\n--- THUẬT NGỮ TRA CỨU")[0].strip()
            out[idx - 1] = tr_txt
            batches_used += 1
        return out, provider_used, batches_used

    # Build char-bounded batches of up to batch_size items
    batches: List[List[int]] = []
    cur_b: List[int] = []
    cur_chars = 0
    for i, txt in enumerate(items):
        if cur_b and (len(cur_b) >= batch_size or cur_chars + len(txt) > max_batch_chars):
            batches.append(cur_b)
            cur_b = []
            cur_chars = 0
        cur_b.append(i)
        cur_chars += len(txt)
    if cur_b:
        batches.append(cur_b)

    done_items = 0
    for b_idx, idx_list in enumerate(batches, start=1):
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Đã dừng dịch tệp theo yêu cầu.")
        if progress_cb:
            progress_cb(done_items + 1, total, f"Đang dịch lô {b_idx}/{len(batches)} ({done_items}/{total} đoạn)...")

        if len(idx_list) == 1:
            k = idx_list[0]
            res = dict_engine.translate_text(items[k], direction, settings, provider_id=provider_id)
            provider_used = res.get("provider_label", provider_used)
            tr_val = str(res.get("translation", items[k]) or items[k]).split("\n\n--- THUẬT NGỮ TRA CỨU")[0].strip()
            out[k] = tr_val
            batches_used += 1
            done_items += 1
            continue

        # Build structured numbered batch payload
        tagged_lines = []
        for local_n, orig_i in enumerate(idx_list, start=1):
            tagged_lines.append(f"<<<ITEM_{local_n}>>>\n{items[orig_i]}\n<<<END_{local_n}>>>")
        batch_prompt_body = (
            "IMPORTANT: Translate EACH numbered block independently and keep EVERY exact marker "
            "<<<ITEM_N>>> and <<<END_N>>> unchanged in your output.\n\n"
            + "\n\n".join(tagged_lines)
        )

        res = dict_engine.translate_text(batch_prompt_body, direction, settings, provider_id=provider_id)
        provider_used = res.get("provider_label", provider_used)
        batches_used += 1
        raw_out = str(res.get("translation", "") or "")

        # Parse markers cleanly
        parsed_ok = True
        parsed_vals: List[str] = []
        for local_n in range(1, len(idx_list) + 1):
            m = re.search(
                rf"<<<ITEM_{local_n}>>>\s*(.*?)\s*<<<END_{local_n}>>>",
                raw_out,
                flags=re.DOTALL,
            )
            if not m:
                parsed_ok = False
                break
            parsed_vals.append(m.group(1).strip())

        if parsed_ok and len(parsed_vals) == len(idx_list):
            for orig_i, tr_v in zip(idx_list, parsed_vals):
                out[orig_i] = tr_v
        else:
            # Safe fallback per-item if model omitted batch markers or fell back to offline dict
            for orig_i in idx_list:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Đã dừng dịch tệp theo yêu cầu.")
                r_single = dict_engine.translate_text(items[orig_i], direction, settings, provider_id=provider_id)
                provider_used = r_single.get("provider_label", provider_used)
                tr_v = str(r_single.get("translation", items[orig_i]) or items[orig_i])
                tr_v = tr_v.split("\n\n--- THUẬT NGỮ TRA CỨU")[0].strip()
                out[orig_i] = tr_v

        done_items += len(idx_list)

    if progress_cb:
        progress_cb(total, total, f"Hoàn tất {total}/{total} đoạn.")
    return out, provider_used, batches_used


def translate_document_file(
    input_path: str,
    output_path: str,
    direction: str,
    dict_engine,
    settings: Dict[str, Any],
    provider_id: str = "auto",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Batch-translate an entire .docx, .pdf, .xlsx, .txt, or .md file EN -> VI or VI -> EN
    while preserving Word run formatting (font, size, bold, italic, color) and table structure.
    """
    if not os.path.isfile(input_path):
        raise FileNotFoundError(f"Không tìm thấy tệp gốc: {input_path}")

    ext = os.path.splitext(input_path)[1].lower()

    if ext == ".docx":
        doc = Document(input_path)
        targets = [p for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        if p.text.strip():
                            targets.append(p)
        src_texts = [p.text.strip() for p in targets]
        translated, provider_used, batches = _translate_batch_texts(
            src_texts, direction, dict_engine, settings, provider_id,
            progress_cb=progress_cb, cancel_event=cancel_event,
        )
        for p, tr_t in zip(targets, translated):
            _set_paragraph_text_preserve_format(p, tr_t)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc.save(output_path)
        return {"output_path": output_path, "units": len(targets), "batches": batches, "provider_label": provider_used}

    if ext == ".pdf":
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dx = os.path.join(tmp, "extracted.docx")
            convert_pdf_to_word(input_path, tmp_dx, include_tables=True, keep_page_breaks=True, cancel_event=cancel_event)
            return translate_document_file(
                tmp_dx, output_path, direction=direction, dict_engine=dict_engine,
                settings=settings, provider_id=provider_id, progress_cb=progress_cb, cancel_event=cancel_event,
            )

    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(input_path)
        text_cells = []
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.strip() and not cell.value.startswith("="):
                        text_cells.append(cell)
        src_texts = [c.value.strip() for c in text_cells]
        translated, provider_used, batches = _translate_batch_texts(
            src_texts, direction, dict_engine, settings, provider_id,
            progress_cb=progress_cb, cancel_event=cancel_event,
        )
        for cell, tr_t in zip(text_cells, translated):
            cell.value = tr_t
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        wb.save(output_path)
        return {"output_path": output_path, "units": len(text_cells), "batches": batches, "provider_label": provider_used}

    if ext in (".txt", ".md"):
        raw = open(input_path, "r", encoding="utf-8", errors="replace").read()
        blocks = [b.strip() for b in re.split(r"\n{2,}", raw) if b.strip()]
        translated, provider_used, batches = _translate_batch_texts(
            blocks, direction, dict_engine, settings, provider_id,
            progress_cb=progress_cb, cancel_event=cancel_event,
        )
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(translated) + "\n")
        return {"output_path": output_path, "units": len(blocks), "batches": batches, "provider_label": provider_used}

    raise ValueError(f"Chưa hỗ trợ dịch nguyên tệp định dạng '{ext}'. Hỗ trợ: .docx, .pdf, .xlsx, .txt, .md.")


# ==========================================================
# 5. EXPORT CHAT / TECHNICAL REPORT TO WORD, MARKDOWN & UNICODE PDF
# ==========================================================
def export_chat_to_markdown(
    output_path: str,
    title: str,
    chat_history: List[Dict[str, str]],
    project_files: Optional[Dict[str, str]] = None,
) -> str:
    now_str = datetime.now().strftime("%d/%b/%Y %H:%M")
    lines = [
        f"# {title or 'Personal AI Studio Report'}",
        f"*Generated: {now_str}*",
        "",
        "---",
        "",
    ]
    for msg in chat_history:
        role = "User" if msg.get("role") == "user" else "AI Studio"
        tag = f" ({msg.get('tag')})" if msg.get("tag") else ""
        lines.append(f"## {role}{tag}")
        lines.append("")
        lines.append(str(msg.get("content", "") or "").strip())
        lines.append("")
        lines.append("---")
        lines.append("")

    if project_files:
        lines.append("# Project Files Summary")
        lines.append("")
        for rp in sorted(project_files.keys()):
            lines.append(f"- `{rp}` ({len(project_files[rp])} chars)")
        lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return output_path


def export_chat_to_word(
    output_path: str,
    title: str,
    chat_history: List[Dict[str, str]],
    project_files: Optional[Dict[str, str]] = None,
) -> str:
    doc = Document()
    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(18)
        sec.bottom_margin = Mm(18)
        sec.left_margin = Mm(18)
        sec.right_margin = Mm(18)

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10)
    normal.font.color.rgb = CHARCOAL_RGB

    t_hdr = doc.add_table(rows=1, cols=1)
    cell = t_hdr.cell(0, 0)
    _shade_docx_cell(cell, NAVY_HEX)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(4)
    p0.paragraph_format.space_after = Pt(2)
    r0 = p0.add_run(title or "PERSONAL AI STUDIO — TECHNICAL & CODE REPORT")
    r0.bold = True
    r0.font.name = "Arial"
    r0.font.size = Pt(13)
    r0.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    p1 = cell.add_paragraph()
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(4)
    r1 = p1.add_run(f"Exported: {datetime.now().strftime('%d/%b/%Y %H:%M')}   |   Messages: {len(chat_history)}")
    r1.font.name = "Arial"
    r1.font.size = Pt(8.5)
    r1.font.color.rgb = RGBColor(0xBF, 0xDB, 0xFE)

    doc.add_paragraph()
    fence_re = re.compile(r"```[A-Za-z0-9_+#.\-]*\n(.*?)```", re.DOTALL)

    for msg in chat_history:
        is_user = msg.get("role") == "user"
        tag = f"  [{msg.get('tag')}]" if msg.get("tag") else ""
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(3)
        hr = hp.add_run(("BẠN (USER)" if is_user else "AI STUDIO") + tag)
        hr.bold = True
        hr.font.name = "Arial"
        hr.font.size = Pt(10.5)
        hr.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8) if is_user else NAVY_RGB

        content = str(msg.get("content", "") or "").strip()
        pos = 0
        for m in fence_re.finditer(content):
            s, e = m.span()
            if s > pos:
                for ln in content[pos:s].strip().splitlines():
                    if ln.strip():
                        bp = doc.add_paragraph(ln.strip())
                        bp.paragraph_format.space_after = Pt(3)
            code_tbl = doc.add_table(rows=1, cols=1)
            code_tbl.style = "Table Grid"
            cc = code_tbl.cell(0, 0)
            _shade_docx_cell(cc, CODE_BG_HEX)
            cp = cc.paragraphs[0]
            cp.paragraph_format.space_before = Pt(3)
            cp.paragraph_format.space_after = Pt(3)
            cr = cp.add_run(m.group(1).rstrip())
            cr.font.name = "Consolas"
            cr.font.size = Pt(8.5)
            cr.font.color.rgb = CHARCOAL_RGB
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
            pos = e

        if pos < len(content):
            for ln in content[pos:].strip().splitlines():
                if ln.strip():
                    bp = doc.add_paragraph(ln.strip())
                    bp.paragraph_format.space_after = Pt(3)

    if project_files:
        doc.add_page_break()
        ph = doc.add_paragraph()
        rh = ph.add_run(f"DANH SÁCH TỆP MÃ NGUỒN DỰ ÁN ({len(project_files)} files)")
        rh.bold = True
        rh.font.size = Pt(11.5)
        rh.font.color.rgb = NAVY_RGB
        for rp in sorted(project_files.keys()):
            p = doc.add_paragraph(f"• {rp}  ({len(project_files[rp]):,} ký tự)")
            p.paragraph_format.space_after = Pt(2)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    doc.save(output_path)
    return output_path


def _register_unicode_pdf_fonts() -> Tuple[str, str, str]:
    """Register Unicode (Vietnamese-safe) Regular, Bold, and Monospace TTF fonts for ReportLab."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    reg_candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    bold_candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    mono_candidates = [
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\cour.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ]

    reg_name, bold_name, mono_name = "Helvetica", "Helvetica-Bold", "Courier"
    registered = set(pdfmetrics.getRegisteredFontNames())

    for p in reg_candidates:
        if os.path.isfile(p):
            if "StudioUniReg" not in registered:
                pdfmetrics.registerFont(TTFont("StudioUniReg", p))
            reg_name = "StudioUniReg"
            break
    for p in bold_candidates:
        if os.path.isfile(p):
            if "StudioUniBold" not in registered:
                pdfmetrics.registerFont(TTFont("StudioUniBold", p))
            bold_name = "StudioUniBold"
            break
    else:
        bold_name = reg_name

    for p in mono_candidates:
        if os.path.isfile(p):
            if "StudioUniMono" not in registered:
                pdfmetrics.registerFont(TTFont("StudioUniMono", p))
            mono_name = "StudioUniMono"
            break
    else:
        mono_name = reg_name

    return reg_name, bold_name, mono_name


def export_chat_to_pdf(
    output_path: str,
    title: str,
    chat_history: List[Dict[str, str]],
    project_files: Optional[Dict[str, str]] = None,
) -> str:
    """Export chat session & technical analysis cleanly to an A4 Unicode PDF report offline."""
    import html as html_lib
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle

    f_reg, f_bold, f_mono = _register_unicode_pdf_fonts()
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    pdf = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )

    st_banner_t = ParagraphStyle("bt", fontName=f_bold, fontSize=12.5, leading=16, textColor=colors.white)
    st_banner_s = ParagraphStyle("bs", fontName=f_reg, fontSize=8.5, leading=11, textColor=colors.HexColor("#BFDBFE"))
    st_user_hdr = ParagraphStyle("uh", fontName=f_bold, fontSize=10, leading=14, textColor=colors.HexColor("#1D4ED8"), spaceBefore=8, spaceAfter=3)
    st_ai_hdr = ParagraphStyle("ah", fontName=f_bold, fontSize=10, leading=14, textColor=colors.HexColor("#1B365D"), spaceBefore=8, spaceAfter=3)
    st_body = ParagraphStyle("bd", fontName=f_reg, fontSize=9.3, leading=13.2, textColor=colors.HexColor("#1E293B"), spaceAfter=3)
    st_code = ParagraphStyle("cd", fontName=f_mono, fontSize=8.0, leading=10.5, textColor=colors.HexColor("#0F172A"))

    story: List[Any] = []
    avail_w = A4[0] - 32 * mm

    banner_tbl = Table(
        [
            [Paragraph(html_lib.escape(title or "PERSONAL AI STUDIO REPORT"), st_banner_t)],
            [Paragraph(f"Exported: {datetime.now().strftime('%d/%b/%Y %H:%M')}   |   Messages: {len(chat_history)}", st_banner_s)],
        ],
        colWidths=[avail_w],
    )
    banner_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1B365D")),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(banner_tbl)
    story.append(Spacer(1, 5 * mm))

    fence_re = re.compile(r"```[A-Za-z0-9_+#.\-]*\n(.*?)```", re.DOTALL)

    for msg in chat_history:
        is_user = msg.get("role") == "user"
        tag = f"  [{msg.get('tag')}]" if msg.get("tag") else ""
        hdr_txt = ("BẠN (USER)" if is_user else "AI STUDIO") + tag
        story.append(Paragraph(html_lib.escape(hdr_txt), st_user_hdr if is_user else st_ai_hdr))

        content = str(msg.get("content", "") or "").strip()
        pos = 0
        for m in fence_re.finditer(content):
            s, e = m.span()
            if s > pos:
                for ln in content[pos:s].strip().splitlines():
                    if ln.strip():
                        story.append(Paragraph(html_lib.escape(ln.strip()), st_body))
            code_str = m.group(1).rstrip()
            # Wrap very long code lines so ReportLab Preformatted fits A4 width
            wrapped_lines = []
            for cl in code_str.splitlines():
                while len(cl) > 96:
                    wrapped_lines.append(cl[:96])
                    cl = cl[96:]
                wrapped_lines.append(cl)
            code_box = Table([[Preformatted("\n".join(wrapped_lines), st_code)]], colWidths=[avail_w])
            code_box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.append(code_box)
            story.append(Spacer(1, 2.5 * mm))
            pos = e

        if pos < len(content):
            for ln in content[pos:].strip().splitlines():
                if ln.strip():
                    story.append(Paragraph(html_lib.escape(ln.strip()), st_body))

    if project_files:
        story.append(PageBreak())
        story.append(Paragraph(f"DANH SÁCH TỆP MÃ NGUỒN DỰ ÁN ({len(project_files)} files)", st_ai_hdr))
        for rp in sorted(project_files.keys()):
            story.append(Paragraph(html_lib.escape(f"• {rp}  ({len(project_files[rp]):,} ký tự)"), st_body))

    pdf.build(story)
    return output_path
