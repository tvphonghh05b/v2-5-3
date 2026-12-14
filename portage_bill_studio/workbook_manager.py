import calendar
from copy import copy
import datetime
import io
import json
import os
import re
import sys
import threading
import openpyxl
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.utils import get_column_letter, range_boundaries

from formula_engine import (
    FormulaEvaluator,
    format_cell_display,
)

TEMPLATE_FILENAME = "PORTAGE_BILL_AND_SALARY_SLIP_MV_QUEEN_BAY_NOV_2026_V6.xlsx"

# Clean vertical sidebar grouping (all 20 active MV QUEEN BAY sheets in 1 vertical column)
SIDEBAR_GROUPS = [
    ("PAYROLL & CREW", [
        ("Portage Bill", "Portage Bill"),
        ("SALARY SLIP", "Salary Slips (22 Crew)"),
        ("Allowance Break-Ups", "Allowance Break-Ups"),
        ("Cah adv paid", "Cash Advance Paid"),
        ("WIFI DATA CARD", "WiFi Data Cards"),
        ("HRA 22 CREW ", "HRA / War Risk (22)"),
    ]),
    ("BOND STORE", [
        ("Bond Store Summary", "Bond Store Summary"),
        ("Crew Account", "Crew Bond Account"),
        ("Owner Account", "Owner's Account"),
        ("Chrtr Account", "Charterer's Account"),
        ("Crew Welfare Account", "Crew Welfare Account"),
        ("Provision aCCOUNT", "Provisions Account"),
    ]),
    ("PROVISIONS & VICTUALLING", [
        ("VICT STATEMENT", "Victualling Statement"),
        ("MANDAYS", "Mandays Statement"),
        ("OUTPORT MESSING", "Outport Messing"),
        (" PROVISION", "Provision Stock (373)"),
    ]),
    ("CASH & INVENTORY", [
        ("MCA OWNER", "MCA Owner Cash"),
        ("MCA VIRDHI", "MCA Vridhi Cash"),
        ("CLUB ACCOUNT (2)", "Club Account"),
        ("Boiler suits -Inventory stateme", "Boiler Suits Inventory"),
    ]),
]

OFFICE_THEME_RGB = [
    (255, 255, 255),
    (0, 0, 0),
    (238, 236, 225),
    (31, 73, 125),
    (79, 129, 189),
    (192, 80, 77),
    (155, 187, 89),
    (128, 100, 162),
    (75, 172, 198),
    (247, 150, 70),
    (0, 0, 255),
    (128, 0, 128),
]


def _apply_tint(rgb: tuple, tint: float) -> tuple:
    r, g, b = rgb
    if tint < 0:
        f = 1.0 + tint
        return (int(round(r * f)), int(round(g * f)), int(round(b * f)))
    elif tint > 0:
        return (
            int(round(r + (255 - r) * tint)),
            int(round(g + (255 - g) * tint)),
            int(round(b + (255 - b) * tint)),
        )
    return rgb


def resolve_openpyxl_color(color_obj):
    if color_obj is None:
        return None
    ctype = getattr(color_obj, "type", None)
    if ctype == "rgb":
        rgb = color_obj.rgb
        if not rgb or not isinstance(rgb, str):
            return None
        if len(rgb) == 8:
            if rgb[:2].upper() == "00" and rgb[2:].upper() == "000000":
                return None
            return f"#{rgb[2:].upper()}"
        if len(rgb) == 6:
            return f"#{rgb.upper()}"
        return None
    if ctype == "theme":
        idx = color_obj.theme
        tint = getattr(color_obj, "tint", 0.0) or 0.0
        if isinstance(idx, int) and 0 <= idx < len(OFFICE_THEME_RGB):
            rgb = _apply_tint(OFFICE_THEME_RGB[idx], tint)
            return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
        return None
    if ctype == "indexed":
        idx = color_obj.indexed
        if idx is None or idx in (64, 65):
            return None
        if isinstance(idx, int) and 0 <= idx < len(COLOR_INDEX):
            hex8 = COLOR_INDEX[idx]
            if len(hex8) == 8:
                return f"#{hex8[2:].upper()}"
            if len(hex8) == 6:
                return f"#{hex8.upper()}"
        return None
    return None


def parse_user_input(text: str, existing_value=None, num_fmt: str = None):
    if text is None:
        return None
    s = str(text).strip()
    if s == "":
        return None
    if s.startswith("="):
        raise ValueError("Cannot enter formulas in input cells. Only data values are allowed.")

    is_date_cell = isinstance(existing_value, (datetime.datetime, datetime.date))
    if not is_date_cell and num_fmt:
        nf = re.sub(r"\[\$[^\]]*\]", "", num_fmt).lower()
        if any(k in nf for k in ("yy", "mmm", "dd")):
            is_date_cell = True

    if is_date_cell:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%d/%b/%Y", "%d-%b-%y"):
            try:
                return datetime.datetime.strptime(s, fmt)
            except ValueError:
                pass

    if s.endswith("%"):
        try:
            return float(s[:-1].replace(",", "").strip()) / 100.0
        except ValueError:
            pass

    num_candidate = s.replace(",", "")
    try:
        f = float(num_candidate)
        if f.is_integer() and "." not in num_candidate and "e" not in num_candidate.lower():
            return int(f)
        return f
    except ValueError:
        return text


class SheetMetadata:
    """Precomputed layout, styles, merges, and dropdown maps for fast 60-FPS Qt rendering."""

    def __init__(self, ws):
        self.name = ws.title
        self.tab_color = resolve_openpyxl_color(ws.sheet_properties.tabColor)
        self.max_row, self.max_col = self._compute_smart_bounds(ws)

        self.merges = []
        self.merged_slaves = set()
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= self.max_row and rng.min_col <= self.max_col:
                r2 = min(rng.max_row, self.max_row)
                c2 = min(rng.max_col, self.max_col)
                self._add_visual_merge(rng.min_row, rng.min_col, r2 - rng.min_row + 1, c2 - rng.min_col + 1)

        # Clean visual-only spans on SALARY SLIP so unmerged Excel overflow labels never clip on screen
        if self.name == "SALARY SLIP":
            for slip_i in range(22):
                base = slip_i * 47
                self._add_visual_merge(base + 36, 6, 1, 4)   # FINAL BALANCE(A-B)
                self._add_visual_merge(base + 40, 2, 1, 11)  # Declaration line 1
                self._add_visual_merge(base + 41, 2, 1, 11)  # Declaration line 2
                self._add_visual_merge(base + 45, 9, 1, 5)   # Master signature label
                for off in (16, 17, 18, 19, 25, 27, 28, 30, 31):
                    self._add_visual_merge(base + off, 2, 1, 2)

        self.col_widths = {}
        for c in range(1, self.max_col + 1):
            col_l = get_column_letter(c)
            dim = ws.column_dimensions.get(col_l)
            if dim and dim.hidden:
                self.col_widths[c] = 0
            else:
                w = dim.width if (dim and dim.width) else 11.0
                self.col_widths[c] = max(48, min(320, int(w * 8.0 + 12)))

        self.row_heights = {}
        for r in range(1, self.max_row + 1):
            dim = ws.row_dimensions.get(r)
            if dim and dim.hidden:
                self.row_heights[r] = 0
            elif dim and dim.height:
                self.row_heights[r] = max(23, min(140, int(dim.height * 1.42 + 4)))
            else:
                self.row_heights[r] = 26

        # Ultra-fast style deduplication: cells sharing the same openpyxl _style share 1 resolved dict!
        self.styles = {}
        style_cache = {}
        max_r, max_c = self.max_row, self.max_col
        for (r, c), cell in ws._cells.items():
            if r > max_r or c > max_c:
                continue
            raw_st = getattr(cell, "_style", None)
            st_key = tuple(raw_st) if raw_st is not None else None
            resolved = style_cache.get(st_key)
            if resolved is None:
                bg = None
                if cell.fill and cell.fill.fill_type == "solid":
                    bg = resolve_openpyxl_color(cell.fill.fgColor)
                fg = None
                bold = False
                italic = False
                fsize = 9
                fname = "Segoe UI"
                if cell.font:
                    fg = resolve_openpyxl_color(cell.font.color)
                    bold = bool(cell.font.bold)
                    italic = bool(cell.font.italic)
                    if cell.font.size:
                        fsize = max(8, min(17, int(round(cell.font.size))))
                    if cell.font.name:
                        fname = cell.font.name
                halign = cell.alignment.horizontal if cell.alignment else None
                valign = cell.alignment.vertical if cell.alignment else None
                wrap = bool(cell.alignment.wrap_text) if cell.alignment else False
                borders = (
                    bool(cell.border and cell.border.left and cell.border.left.style),
                    bool(cell.border and cell.border.right and cell.border.right.style),
                    bool(cell.border and cell.border.top and cell.border.top.style),
                    bool(cell.border and cell.border.bottom and cell.border.bottom.style),
                )
                resolved = {
                    "bg": bg,
                    "fg": fg,
                    "bold": bold,
                    "italic": italic,
                    "fsize": fsize,
                    "fname": fname,
                    "halign": halign,
                    "valign": valign,
                    "wrap": wrap,
                    "borders": borders,
                    "num_fmt": cell.number_format or "General",
                }
                style_cache[st_key] = resolved
            self.styles[(r, c)] = resolved

        self.dropdowns = {}
        for dv in ws.data_validations.dataValidation:
            if dv.type == "list" and dv.formula1:
                for sq in str(dv.sqref).split():
                    try:
                        c1, r1, c2, r2 = range_boundaries(sq)
                        for rr in range(r1, r2 + 1):
                            for cc in range(c1, c2 + 1):
                                self.dropdowns[(rr, cc)] = dv.formula1
                    except Exception:
                        pass

    def _add_visual_merge(self, r1: int, c1: int, rspan: int, cspan: int):
        if r1 > self.max_row or c1 > self.max_col:
            return
        r2 = min(self.max_row, r1 + rspan - 1)
        c2 = min(self.max_col, c1 + cspan - 1)
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                if (rr, cc) in self.merged_slaves:
                    return
        self.merges.append((r1, c1, r2 - r1 + 1, c2 - c1 + 1))
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                if not (rr == r1 and cc == c1):
                    self.merged_slaves.add((rr, cc))

    def _compute_smart_bounds(self, ws):
        max_r, max_c = 1, 1
        pa_r, pa_c = 0, 0
        if ws.print_area:
            pa_str = ws.print_area if isinstance(ws.print_area, str) else " ".join(str(x) for x in ws.print_area)
            for part in pa_str.split(","):
                ref = part.split("!")[-1].strip()
                try:
                    c1, r1, c2, r2 = range_boundaries(ref)
                    pa_r = max(pa_r, r2)
                    pa_c = max(pa_c, c2)
                except Exception:
                    pass

        non_empty_row_set = set()
        for (r_idx, c_idx), cell in ws._cells.items():
            if cell.value is not None:
                non_empty_row_set.add(r_idx)
                if c_idx > max_c:
                    max_c = c_idx
        non_empty_rows = sorted(non_empty_row_set)

        if non_empty_rows:
            last_main = non_empty_rows[0]
            for r_val in non_empty_rows[1:]:
                if r_val - last_main > 120 and r_val > pa_r:
                    break
                last_main = r_val
            max_r = max(last_main, pa_r)
        else:
            max_r = max(25, pa_r)

        max_c = max(max_c, pa_c, 6)
        if ws.title == "SALARY SLIP":
            return min(ws.max_row, 1035), min(ws.max_column, 13)
        return min(ws.max_row, max_r + 2), min(ws.max_column, max_c + 1)


class WorkbookManager:
    """Thread-safe workbook manager with zero-lag editing & non-blocking saves."""

    def __init__(self, filepath: str):
        self.filepath = os.path.abspath(filepath)
        self._save_lock = threading.Lock()
        self._image_bytes = {}
        self.wb = None
        self.evaluator = None
        self.sheet_meta = {}
        self.dirty = False
        self.reload(self.filepath)

    def _snapshot_images(self):
        self._image_bytes.clear()
        for sn in self.wb.sheetnames:
            ws = self.wb[sn]
            for img in getattr(ws, "_images", []):
                try:
                    raw = img._data()
                    self._image_bytes[id(img)] = raw
                    img.ref = io.BytesIO(raw)
                except Exception:
                    pass

    def _refresh_image_streams(self):
        for sn in self.wb.sheetnames:
            ws = self.wb[sn]
            for img in getattr(ws, "_images", []):
                raw = self._image_bytes.get(id(img))
                if raw is not None:
                    img.ref = io.BytesIO(raw)

    def _prune_ghost_cells(self):
        """Remove empty styled ghost cells far beyond actual used area (e.g., 56k blank cols on PROVISION)."""
        for sn in self.wb.sheetnames:
            ws = self.wb[sn]
            if len(ws._cells) < 5000:
                continue
            max_val_c = 1
            for (r, c), cell in ws._cells.items():
                if cell.value is not None and c > max_val_c:
                    max_val_c = c
            cut_c = max_val_c + 2
            ghosts = [k for k, cell in ws._cells.items() if k[1] > cut_c and cell.value is None]
            for k in ghosts:
                del ws._cells[k]

    def get_sheet_meta(self, sheet_name: str) -> SheetMetadata:
        meta = self.sheet_meta.get(sheet_name)
        if meta is None:
            meta = SheetMetadata(self.wb[sheet_name])
            self.sheet_meta[sheet_name] = meta
        return meta

    def get_tab_color(self, sheet_name: str):
        if sheet_name in self.sheet_meta:
            return self.sheet_meta[sheet_name].tab_color
        return resolve_openpyxl_color(self.wb[sheet_name].sheet_properties.tabColor)

    def reload(self, filepath: str = None):
        with self._save_lock:
            if filepath:
                self.filepath = os.path.abspath(filepath)
            self.wb = openpyxl.load_workbook(self.filepath, data_only=False)
            self.wb._external_links = []
            self._prune_ghost_cells()
            self._snapshot_images()
            self.evaluator = FormulaEvaluator(self.wb)
            # Lazy metadata & lazy formula evaluation for instant startup!
            self.sheet_meta.clear()
            self.dirty = False

    def get_live_kpi_summary(self) -> dict:
        """Fast live financial summary (< 3 ms) for the top KPI ribbon."""
        def _f(sn, r, c):
            if sn not in self.wb.sheetnames:
                return 0.0
            v = self.evaluator.get_value(sn, r, c)
            try:
                return float(v) if v not in (None, "") else 0.0
            except Exception:
                return 0.0

        vessel = "M V QUEEN BAY"
        period = "--"
        if "Portage Bill" in self.wb.sheetnames:
            v_nm = self.evaluator.get_value("Portage Bill", 3, 2)
            if v_nm:
                vessel = str(v_nm).strip()
            dt = self.evaluator.get_value("Portage Bill", 5, 2)
            if isinstance(dt, (datetime.datetime, datetime.date)):
                period = dt.strftime("%d %b %Y").upper()

        return {
            "vessel": vessel,
            "period": period,
            "total_earnings": _f("Portage Bill", 31, 19),   # S31
            "home_allotment": _f("Portage Bill", 31, 23),   # W31
            "bond_rob": _f("Bond Store Summary", 16, 6),    # F16
            "vict_rate": _f("VICT STATEMENT", 25, 8),       # H25
            "prov_rob": _f("VICT STATEMENT", 22, 12),       # L22
            "mca_vridhi": _f("MCA VIRDHI", 15, 4),          # D15
        }

    def save(self, target_path: str = None):
        """Fast save that NEVER reloads the workbook (refreshes BytesIO image buffers in-memory)."""
        with self._save_lock:
            dest = os.path.abspath(target_path or self.filepath)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self._refresh_image_streams()
            self.wb._external_links = []
            self.wb.save(dest)
            self.filepath = dest
            self.dirty = False

    def is_formula(self, sheet: str, row: int, col: int) -> bool:
        return self.evaluator.is_formula(sheet, row, col)

    def is_editable_formula_cell(self, sheet: str, row: int, col: int) -> bool:
        """Whitelist DAYS cells where user is allowed to enter custom Excel formulas (=...) or numbers."""
        if sheet == "Portage Bill" and col == 7 and ((9 <= row <= 30) or row == 33):
            return True
        if sheet == "HRA 22 CREW " and col == 6 and (10 <= row <= 31):
            return True
        if sheet == "MANDAYS" and col == 5 and (7 <= row <= 28):
            return True
        return False

    def is_locked_formula(self, sheet: str, row: int, col: int) -> bool:
        return self.is_formula(sheet, row, col) and not self.is_editable_formula_cell(sheet, row, col)

    def get_formula(self, sheet: str, row: int, col: int):
        return self.evaluator.get_formula(sheet, row, col)

    def get_display_value(self, sheet: str, row: int, col: int) -> str:
        val = self.evaluator.get_value(sheet, row, col)
        st = self.get_sheet_meta(sheet).styles.get((row, col))
        nf = st["num_fmt"] if st else "General"
        return format_cell_display(val, nf)

    def get_edit_value(self, sheet: str, row: int, col: int) -> str:
        if self.is_formula(sheet, row, col):
            return self.get_formula(sheet, row, col)
        val = self.evaluator.raw_values.get((sheet, row, col), None)
        if val is None:
            return ""
        if isinstance(val, (datetime.datetime, datetime.date)):
            return val.strftime("%Y-%m-%d")
        return str(val)

    def set_cell_input(self, sheet: str, row: int, col: int, raw_text: str):
        if self.is_editable_formula_cell(sheet, row, col):
            s = "" if raw_text is None else str(raw_text).strip()
            if s.startswith("="):
                self.evaluator.set_formula_or_value(sheet, row, col, s)
                self.dirty = True
                return s
            existing = self.evaluator.raw_values.get((sheet, row, col), None)
            st = self.get_sheet_meta(sheet).styles.get((row, col))
            nf = st["num_fmt"] if st else "General"
            parsed = parse_user_input(raw_text, existing_value=existing, num_fmt=nf)
            self.evaluator.set_formula_or_value(sheet, row, col, parsed)
            self.dirty = True
            return parsed

        if self.is_formula(sheet, row, col):
            raise PermissionError(f"Cell {sheet}!{get_column_letter(col)}{row} is a protected formula.")
        existing = self.evaluator.raw_values.get((sheet, row, col), None)
        st = self.get_sheet_meta(sheet).styles.get((row, col))
        nf = st["num_fmt"] if st else "General"
        parsed = parse_user_input(raw_text, existing_value=existing, num_fmt=nf)
        self.evaluator.set_raw_value(sheet, row, col, parsed)
        self.dirty = True
        return parsed

    def get_dropdown_options(self, sheet: str, row: int, col: int):
        meta = self.get_sheet_meta(sheet) if sheet in self.wb.sheetnames else None
        if not meta:
            return None
        f1 = meta.dropdowns.get((row, col))
        if not f1:
            return None
        s = f1.strip()
        if s.startswith("="):
            ref_str = s[1:].strip()
            if "!" in ref_str:
                sh_part, rng_part = ref_str.split("!", 1)
                target_sh = self.evaluator._resolve_sheet(sh_part)
            else:
                target_sh, rng_part = sheet, ref_str
            try:
                c1, r1, c2, r2 = range_boundaries(rng_part)
                opts = [""]
                for rr in range(r1, r2 + 1):
                    for cc in range(c1, c2 + 1):
                        v = self.evaluator.get_value(target_sh, rr, cc)
                        if v is not None and str(v).strip() != "":
                            opts.append(str(v))
                return opts
            except Exception:
                return None
        s = s.strip('"')
        return [""] + [x.strip() for x in s.split(",") if x.strip()]

    def get_salary_slip_crew_list(self):
        res = []
        if "Portage Bill" not in self.wb.sheetnames:
            return res
        for idx in range(22):
            r = 9 + idx
            nm = str(self.evaluator.get_value("Portage Bill", r, 3) or f"Crew #{idx+1}").strip()
            rk = str(self.evaluator.get_value("Portage Bill", r, 4) or "").strip()
            start_r = 1 + idx * 47
            end_r = min(1035, start_r + 46)
            res.append((idx, f"#{idx+1:02d}  {nm} ({rk})", start_r, end_r))
        return res

    def get_workbook_tag(self) -> str:
        if "Portage Bill" in self.wb.sheetnames:
            dt = self.evaluator.get_value("Portage Bill", 5, 2)
            if isinstance(dt, (datetime.datetime, datetime.date)):
                return dt.strftime("%b_%Y").upper()
        return datetime.datetime.now().strftime("%b_%Y").upper()

    def can_rollover(self) -> bool:
        return {"Portage Bill", "Bond Store Summary", "Crew Account", " PROVISION"}.issubset(set(self.wb.sheetnames))

    @staticmethod
    def compute_next_month_end(dt: datetime.date) -> datetime.datetime:
        ny = dt.year + (1 if dt.month == 12 else 0)
        nm = 1 if dt.month == 12 else dt.month + 1
        nd = calendar.monthrange(ny, nm)[1]
        return datetime.datetime(ny, nm, nd)

    def _collect_closing_balances(self) -> dict:
        """Read current month's closing balances for rollover or opening-balance sync."""
        bond_closing = [
            (r, float(self.evaluator.get_value("Bond Store Summary", r, 15) or 0),
                float(self.evaluator.get_value("Bond Store Summary", r, 12) or 0))
            for r in range(20, 40)
        ]
        prov_closing = []
        fwd_r = self.get_provision_fwd_row()
        for r in range(8, fwd_r):
            desc = str(self.evaluator.get_value(" PROVISION", r, 2) or "").strip()
            rq = float(self.evaluator.get_value(" PROVISION", r, 11) or 0)
            ra = float(self.evaluator.get_value(" PROVISION", r, 12) or 0)
            prov_closing.append((r, desc, rq, ra))
        return {
            "bond_closing": bond_closing,
            "prov_closing": prov_closing,
            "mca_owner_rob": float(self.evaluator.get_value("MCA OWNER", 16, 4) or 0) if "MCA OWNER" in self.wb.sheetnames else 0.0,
            "mca_vridhi_rob": float(self.evaluator.get_value("MCA VIRDHI", 15, 4) or 0) if "MCA VIRDHI" in self.wb.sheetnames else 0.0,
            "club_rob": float(self.evaluator.get_value("CLUB ACCOUNT (2)", 18, 4) or 0) if "CLUB ACCOUNT (2)" in self.wb.sheetnames else 0.0,
        }

    def rollover_next_month(self, archive_dir: str, target_path: str = None):
        """
        Create a fresh next-month workbook rolled over from the current month's closing balances.
        SAFETY GUARANTEES:
        1. Saves any unsaved edits to the current month's own file FIRST (before archiving).
        2. If the next-month file ALREADY exists on disk, creates a timestamped BACKUP copy
           before overwriting so existing user data is NEVER permanently lost.
        """
        if not self.can_rollover():
            raise RuntimeError("This workbook does not match the MV QUEEN BAY template.")
        cur_dt = self.get_current_month_date()
        os.makedirs(archive_dir, exist_ok=True)

        # 1. Save current month to its own file first so current month edits are preserved!
        orig_path = self.filepath
        if self.dirty:
            try:
                self.save(orig_path)
            except Exception:
                pass

        # 2. Save a timestamped archive snapshot of current month without losing orig_path
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        arch_path = os.path.join(
            archive_dir,
            f"ARCHIVE_{cur_dt.strftime('%b_%Y').upper()}_{ts}.xlsx"
        )
        self.save(arch_path)
        self.filepath = orig_path

        closing = self._collect_closing_balances()
        new_dt = self.compute_next_month_end(cur_dt)
        ny, nm, nd = new_dt.year, new_dt.month, new_dt.day
        new_path = os.path.abspath(
            target_path or os.path.join(archive_dir, f"PORTAGE_BILL_MV_QUEEN_BAY_{new_dt.strftime('%b_%Y').upper()}.xlsx")
        )

        # 3. Auto-backup existing next-month file if one already exists!
        backup_existing = None
        if os.path.exists(new_path):
            backup_existing = os.path.join(
                archive_dir,
                f"BACKUP_BEFORE_RESET_{new_dt.strftime('%b_%Y').upper()}_{ts}.xlsx"
            )
            import shutil as _shutil
            _shutil.copy2(new_path, backup_existing)

        ws_pb = self.wb["Portage Bill"]
        ws_pb["B5"] = new_dt
        start_str = f"0000 LT/   01-{nm:02d}-{ny}"
        bond_cols = ["D","E","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V","W"]

        for idx in range(22):
            pr = 9 + idx
            ws_pb[f"E{pr}"] = 1
            ws_pb[f"F{pr}"] = nd
            ws_pb[f"O{pr}"] = 0
            ws_pb[f"Q{pr}"] = None
            ws_pb[f"AA{pr}"] = None
            ws_pb[f"AB{pr}"] = None
            if "Allowance Break-Ups" in self.wb.sheetnames:
                for col in ("E", "F", "G", "H"):
                    self.wb["Allowance Break-Ups"][f"{col}{8 + idx}"] = None
            if "Cah adv paid" in self.wb.sheetnames:
                self.wb["Cah adv paid"][f"D{6 + idx}"] = None
            if "WIFI DATA CARD" in self.wb.sheetnames:
                self.wb["WIFI DATA CARD"][f"D{6 + idx}"] = None
            if "HRA 22 CREW " in self.wb.sheetnames:
                self.wb["HRA 22 CREW "][f"E{10 + idx}"] = start_str
            for col in bond_cols:
                self.wb["Crew Account"][f"{col}{10 + idx}"] = None
            if "MANDAYS" in self.wb.sheetnames:
                self.wb["MANDAYS"][f"C{7 + idx}"] = datetime.datetime(ny, nm, 1)
                self.wb["MANDAYS"][f"D{7 + idx}"] = new_dt

        for col in bond_cols:
            self.wb["Crew Account"][f"{col}36"] = None
            self.wb["Crew Account"][f"{col}37"] = None

        ws_b = self.wb["Bond Store Summary"]
        for r, bq, uc in closing["bond_closing"]:
            ws_b[f"C{r}"] = round(bq, 4) if bq > 0 else None
            ws_b[f"D{r}"] = round(uc, 6) if bq > 0 else None
            ws_b[f"F{r}"] = None
            ws_b[f"G{r}"] = None

        if "Owner Account" in self.wb.sheetnames:
            for r in range(5, 21):
                for c in ("A", "B", "C", "D", "E"):
                    self.wb["Owner Account"][f"{c}{r}"] = None
        if "Chrtr Account" in self.wb.sheetnames:
            for r in range(5, 22):
                for c in ("A", "B", "C", "D", "E"):
                    self.wb["Chrtr Account"][f"{c}{r}"] = None

        ws_p = self.wb[" PROVISION"]
        for r, _desc, rq, ra in closing["prov_closing"]:
            ws_p[f"F{r}"] = round(rq, 4) if rq > 0 else 0
            ws_p[f"G{r}"] = round(ra, 4) if rq > 0 else 0
            ws_p[f"O{r}"] = None
            ws_p[f"Q{r}"] = None
            ws_p[f"K{r}"] = round(rq, 4) if rq > 0 else 0

        if "MCA OWNER" in self.wb.sheetnames:
            self.wb["MCA OWNER"]["D6"] = round(closing["mca_owner_rob"], 2)
            for r in (7, 8, 11, 12, 13, 14):
                for c in ("A", "B", "C", "D", "E"):
                    self.wb["MCA OWNER"][f"{c}{r}"] = None
        if "MCA VIRDHI" in self.wb.sheetnames:
            self.wb["MCA VIRDHI"]["D6"] = round(closing["mca_vridhi_rob"], 2)
            for r in range(7, 14):
                for c in ("A", "B", "C", "D", "E"):
                    self.wb["MCA VIRDHI"][f"{c}{r}"] = None
        if "CLUB ACCOUNT (2)" in self.wb.sheetnames:
            self.wb["CLUB ACCOUNT (2)"]["D6"] = round(closing["club_rob"], 2)
            for r in (8, 9, 12, 13, 14):
                for c in ("A", "B", "C", "D", "E"):
                    self.wb["CLUB ACCOUNT (2)"][f"{c}{r}"] = None

        self.save(new_path)
        # Clear any stale PDF history sidecar for the freshly created rollover file
        self._save_pdf_import_history([])
        self.reload(new_path)
        return arch_path, new_path, backup_existing

    def sync_opening_balances_to_existing_next_month(self, next_month_path: str, archive_dir: str) -> dict:
        """
        Switch to an EXISTING next-month workbook and update ONLY its Opening Balance cells
        from the current month's closing balances — keeping 100% of next month's purchases,
        PDF imports, crew payroll, cash advances, WiFi, and consumption untouched!
        """
        if not self.can_rollover():
            raise RuntimeError("This workbook does not match the MV QUEEN BAY template.")
        target_abs = os.path.abspath(next_month_path)
        if not os.path.exists(target_abs):
            raise FileNotFoundError(f"Next month workbook not found:\n{target_abs}")

        # 1. Save current month first & capture its latest closing balances
        if self.dirty:
            try:
                self.save(self.filepath)
            except Exception:
                pass
        closing = self._collect_closing_balances()

        # 2. Backup target next-month file before modifying opening balances
        os.makedirs(archive_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(archive_dir, f"BACKUP_BEFORE_SYNC_{ts}_{os.path.basename(target_abs)}")
        import shutil as _shutil
        _shutil.copy2(target_abs, backup_path)

        # 3. Switch active workbook to the existing next-month file (preserving ALL its data!)
        self.reload(target_abs)

        bond_synced = 0
        if "Bond Store Summary" in self.wb.sheetnames:
            ws_b = self.wb["Bond Store Summary"]
            for r, bq, uc in closing["bond_closing"]:
                if not self.is_formula("Bond Store Summary", r, 3):
                    val_q = round(bq, 4) if bq > 0 else None
                    ws_b.cell(r, 3).value = val_q
                    if val_q is None:
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 3), None)
                    else:
                        self.evaluator.raw_values[("Bond Store Summary", r, 3)] = val_q
                if not self.is_formula("Bond Store Summary", r, 4):
                    val_u = round(uc, 6) if bq > 0 else None
                    ws_b.cell(r, 4).value = val_u
                    if val_u is None:
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 4), None)
                    else:
                        self.evaluator.raw_values[("Bond Store Summary", r, 4)] = val_u
                bond_synced += 1

        prov_synced = 0
        if " PROVISION" in self.wb.sheetnames:
            ws_p = self.wb[" PROVISION"]
            target_fwd = self.get_provision_fwd_row()
            # Map target Provision items by normalized name so expanded rows still align accurately!
            name_to_row = {}
            for tr in range(8, target_fwd):
                nm = str(self.evaluator.get_value(" PROVISION", tr, 2) or "").strip().upper()
                if nm and nm not in name_to_row:
                    name_to_row[nm] = tr

            for src_r, src_desc, rq, ra in closing["prov_closing"]:
                tgt_r = name_to_row.get(src_desc.upper()) if src_desc else None
                if tgt_r is None and src_r < target_fwd:
                    tgt_r = src_r
                if tgt_r is None or tgt_r >= target_fwd:
                    continue
                if not self.is_formula(" PROVISION", tgt_r, 6):
                    v_q = round(rq, 4) if rq > 0 else 0
                    ws_p.cell(tgt_r, 6).value = v_q
                    self.evaluator.raw_values[(" PROVISION", tgt_r, 6)] = v_q
                if not self.is_formula(" PROVISION", tgt_r, 7):
                    v_a = round(ra, 4) if rq > 0 else 0
                    ws_p.cell(tgt_r, 7).value = v_a
                    self.evaluator.raw_values[(" PROVISION", tgt_r, 7)] = v_a
                prov_synced += 1

        if "MCA OWNER" in self.wb.sheetnames and not self.is_formula("MCA OWNER", 6, 4):
            v = round(closing["mca_owner_rob"], 2)
            self.wb["MCA OWNER"].cell(6, 4).value = v
            self.evaluator.raw_values[("MCA OWNER", 6, 4)] = v
        if "MCA VIRDHI" in self.wb.sheetnames and not self.is_formula("MCA VIRDHI", 6, 4):
            v = round(closing["mca_vridhi_rob"], 2)
            self.wb["MCA VIRDHI"].cell(6, 4).value = v
            self.evaluator.raw_values[("MCA VIRDHI", 6, 4)] = v
        if "CLUB ACCOUNT (2)" in self.wb.sheetnames and not self.is_formula("CLUB ACCOUNT (2)", 6, 4):
            v = round(closing["club_rob"], 2)
            self.wb["CLUB ACCOUNT (2)"].cell(6, 4).value = v
            self.evaluator.raw_values[("CLUB ACCOUNT (2)", 6, 4)] = v

        self.evaluator.recalculate_all()
        self.save(target_abs)
        return {
            "target_path": target_abs,
            "backup_path": backup_path,
            "bond_synced": bond_synced,
            "prov_synced": prov_synced,
        }

    # =========================================================================
    # PREVIOUS & NEXT MONTH NAVIGATION (NO DATA LOSS!)
    # =========================================================================
    def get_current_month_date(self) -> datetime.date:
        if "Portage Bill" in self.wb.sheetnames:
            dt = self.evaluator.get_value("Portage Bill", 5, 2)
            if isinstance(dt, datetime.datetime):
                return dt.date()
            if isinstance(dt, datetime.date):
                return dt
        return datetime.date.today()

    @staticmethod
    def compute_prev_month_end(dt: datetime.date) -> datetime.datetime:
        py = dt.year - (1 if dt.month == 1 else 0)
        pm = 12 if dt.month == 1 else dt.month - 1
        pd = calendar.monthrange(py, pm)[1]
        return datetime.datetime(py, pm, pd)

    def _scan_month_files(self, work_dir: str, target_dt: datetime.datetime):
        """
        Scan work_dir for .xlsx files matching target_dt (e.g., DEC_2026 or NOV_2026).
        Ranks LIVE monthly files (non-ARCHIVE / non-BACKUP) first, followed by ARCHIVE/BACKUP snapshots.
        """
        tag = target_dt.strftime("%b_%Y").upper()
        tag_space = target_dt.strftime("%b %Y").upper()

        primary_matches = []
        archive_matches = []
        other_files = []

        if os.path.isdir(work_dir):
            cur_abs = os.path.abspath(self.filepath).lower()
            entries = []
            for fn in os.listdir(work_dir):
                if not fn.lower().endswith(".xlsx") or fn.startswith("~$"):
                    continue
                fp = os.path.abspath(os.path.join(work_dir, fn))
                if fp.lower() == cur_abs:
                    continue
                try:
                    mtime = os.path.getmtime(fp)
                except OSError:
                    mtime = 0
                entries.append((mtime, fn, fp))
            entries.sort(key=lambda x: x[0], reverse=True)

            for mtime, fn, fp in entries:
                up = fn.upper()
                is_snap = up.startswith("ARCHIVE_") or up.startswith("BACKUP_")
                if tag in up or tag_space in up:
                    if is_snap:
                        archive_matches.append((fn, fp, mtime))
                    else:
                        primary_matches.append((fn, fp, mtime))
                else:
                    other_files.append((fn, fp, mtime))

        return primary_matches + archive_matches, primary_matches, other_files

    def find_previous_month_files(self, work_dir: str):
        cur_dt = self.get_current_month_date()
        prev_dt = self.compute_prev_month_end(cur_dt)
        exact_matches, primary_matches, other_files = self._scan_month_files(work_dir, prev_dt)
        return {
            "cur_dt": cur_dt,
            "prev_dt": prev_dt,
            "prev_tag": prev_dt.strftime("%b_%Y").upper(),
            "primary_matches": primary_matches,
            "exact_matches": exact_matches,
            "other_files": other_files,
        }

    def find_next_month_files(self, work_dir: str):
        cur_dt = self.get_current_month_date()
        next_dt = self.compute_next_month_end(cur_dt)
        next_tag = next_dt.strftime("%b_%Y").upper()
        default_next_path = os.path.abspath(os.path.join(work_dir, f"PORTAGE_BILL_MV_QUEEN_BAY_{next_tag}.xlsx"))
        exact_matches, primary_matches, other_files = self._scan_month_files(work_dir, next_dt)
        return {
            "cur_dt": cur_dt,
            "next_dt": next_dt,
            "next_tag": next_tag,
            "default_next_path": default_next_path,
            "primary_matches": primary_matches,
            "exact_matches": exact_matches,
            "other_files": other_files,
        }

    def step_to_previous_month_date(self):
        """
        Step the active workbook date (Portage Bill!B5) back by 1 month end
        and synchronize monthly date fields across Portage Bill, MANDAYS, and HRA.
        """
        if "Portage Bill" not in self.wb.sheetnames:
            raise RuntimeError("Active workbook does not contain a 'Portage Bill' sheet.")
        cur_dt = self.get_current_month_date()
        cur_last_day = calendar.monthrange(cur_dt.year, cur_dt.month)[1]
        prev_dt = self.compute_prev_month_end(cur_dt)
        py, pm, pd = prev_dt.year, prev_dt.month, prev_dt.day

        ws_pb = self.wb["Portage Bill"]
        self.evaluator.set_raw_value("Portage Bill", 5, 2, prev_dt)

        start_str = f"0000 LT/   01-{pm:02d}-{py}"
        for idx in range(22):
            pr = 9 + idx
            # Adjust TO day if it was set to old month's last day or exceeds new month's days
            cur_to = ws_pb[f"F{pr}"].value
            if isinstance(cur_to, (int, float)):
                if int(cur_to) == cur_last_day or int(cur_to) > pd:
                    self.evaluator.set_raw_value("Portage Bill", pr, 6, pd)
            if "HRA 22 CREW " in self.wb.sheetnames:
                if not self.is_formula("HRA 22 CREW ", 10 + idx, 5):
                    self.evaluator.set_raw_value("HRA 22 CREW ", 10 + idx, 5, start_str)
            if "MANDAYS" in self.wb.sheetnames:
                mr = 7 + idx
                fm_val = ws_pb[f"E{pr}"].value
                to_val = ws_pb[f"F{pr}"].value
                fm_d = max(1, min(pd, int(fm_val) if isinstance(fm_val, (int, float)) else 1))
                to_d = max(fm_d, min(pd, int(to_val) if isinstance(to_val, (int, float)) else pd))
                if not self.is_formula("MANDAYS", mr, 3):
                    self.evaluator.set_raw_value("MANDAYS", mr, 3, datetime.datetime(py, pm, fm_d))
                if not self.is_formula("MANDAYS", mr, 4):
                    self.evaluator.set_raw_value("MANDAYS", mr, 4, datetime.datetime(py, pm, to_d))

        self.evaluator.recalculate_all()
        self.dirty = True
        return prev_dt

    # =========================================================================
    # INPUT DATA FROM EXTERNAL EXCEL FILE (STRICT FORMULA PROTECTION!)
    # =========================================================================
    def inspect_external_excel(self, src_xlsx: str):
        """Read sheet names from an external .xlsx and match against active workbook sheets."""
        wb_src = openpyxl.load_workbook(src_xlsx, read_only=True, data_only=True)
        try:
            src_sheets = list(wb_src.sheetnames)
        finally:
            wb_src.close()

        target_norm = {s.strip().lower(): s for s in self.wb.sheetnames}
        matched_pairs = []
        for s in src_sheets:
            key = s.strip().lower()
            if key in target_norm:
                matched_pairs.append((s, target_norm[key]))
        return src_sheets, matched_pairs

    def import_data_from_excel(
        self,
        src_xlsx: str,
        sheet_mappings: list,
        non_empty_only: bool = True,
        read_calculated_values: bool = True,
    ):
        """
        Import raw data values from external Excel file into non-formula cells ONLY.
        - Strictly protects every formula cell and merged slave cell in target workbook.
        - Batch-updates raw values and invalidates formula cache once for instant speed.
        """
        wb_val = openpyxl.load_workbook(src_xlsx, data_only=True, read_only=True)
        wb_raw = openpyxl.load_workbook(src_xlsx, data_only=False, read_only=True)

        imported_cells = 0
        skipped_formulas = 0
        sheets_updated = []
        excel_errors = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}

        try:
            for src_sn, tgt_sn in sheet_mappings:
                if src_sn not in wb_val.sheetnames or tgt_sn not in self.wb.sheetnames:
                    continue
                ws_v = wb_val[src_sn]
                ws_r = wb_raw[src_sn]
                ws_tgt = self.wb[tgt_sn]
                meta = self.get_sheet_meta(tgt_sn)

                sheet_imported = 0
                iter_v = ws_v.iter_rows(values_only=True)
                iter_r = ws_r.iter_rows(values_only=True)

                for r_idx, (row_v, row_r) in enumerate(zip(iter_v, iter_r), start=1):
                    if r_idx > meta.max_row:
                        break
                    max_c = min(len(row_v), meta.max_col)
                    for c_idx in range(1, max_c + 1):
                        key = (tgt_sn, r_idx, c_idx)
                        # STRICT PROTECTION: Never overwrite formula cells or merged slave cells!
                        if key in self.evaluator.formula_map or (r_idx, c_idx) in meta.merged_slaves:
                            skipped_formulas += 1
                            continue

                        v_calc = row_v[c_idx - 1]
                        v_raw = row_r[c_idx - 1] if c_idx - 1 < len(row_r) else None

                        if read_calculated_values:
                            if v_calc is not None:
                                val = v_calc
                            elif isinstance(v_raw, str) and v_raw.startswith("="):
                                # Uncached formula in source file -> skip safely
                                continue
                            else:
                                val = v_raw
                        else:
                            if isinstance(v_raw, str) and v_raw.startswith("="):
                                val = v_calc
                            else:
                                val = v_raw

                        # Never import broken Excel error tokens
                        if isinstance(val, str) and val in excel_errors:
                            continue

                        if non_empty_only and (val is None or (isinstance(val, str) and val == "")):
                            continue

                        ws_tgt.cell(r_idx, c_idx).value = val
                        if val is None or val == "":
                            self.evaluator.raw_values.pop(key, None)
                        else:
                            self.evaluator.raw_values[key] = val
                        imported_cells += 1
                        sheet_imported += 1

                if sheet_imported > 0:
                    sheets_updated.append((tgt_sn.strip(), sheet_imported))
        finally:
            wb_val.close()
            wb_raw.close()

        if imported_cells > 0:
            self.evaluator.recalculate_all()
            self.dirty = True

        return {
            "imported_cells": imported_cells,
            "skipped_formulas": skipped_formulas,
            "sheets_updated": sheets_updated,
        }


    # =========================================================================
    # PDF PURCHASE IMPORT -> BOND STORE SUMMARY & PROVISION STOCK
    # =========================================================================
    def get_bond_catalog(self):
        """Return list of (row, item_name) for Bond Store Summary rows 20..39."""
        if "Bond Store Summary" not in self.wb.sheetnames:
            return []
        res = []
        for r in range(20, 40):
            val = self.evaluator.get_value("Bond Store Summary", r, 2)
            name = str(val).strip() if val is not None else ""
            res.append((r, name))
        return res

    def get_provision_fwd_row(self) -> int:
        """Locate the 'FWD FROM BOND' row dynamically on PROVISION (default 380)."""
        if " PROVISION" not in self.wb.sheetnames:
            return 380
        ws = self.wb[" PROVISION"]
        for r in range(ws.max_row, 7, -1):
            v = ws.cell(r, 2).value
            if isinstance(v, str) and "FWD FROM BOND" in v.upper():
                return r
        return 380

    def get_provision_catalog(self):
        """Return list of (row, item_name) for PROVISION rows 8..(fwd_row-1)."""
        if " PROVISION" not in self.wb.sheetnames:
            return []
        fwd_r = self.get_provision_fwd_row()
        res = []
        for r in range(8, fwd_r):
            val = self.evaluator.get_value(" PROVISION", r, 2)
            name = str(val).strip() if val is not None else ""
            res.append((r, name))
        return res

    def expand_provision_rows(self, extra_rows: int) -> list:
        """
        Safely insert `extra_rows` clean formatted Provision rows right BEFORE 'FWD FROM BOND',
        shifting FWD FROM BOND, TOTAL, signatures, merges, print_area, and VICT STATEMENT links!
        Returns list of newly created empty row indices.
        """
        if extra_rows <= 0 or " PROVISION" not in self.wb.sheetnames:
            return []

        ws = self.wb[" PROVISION"]
        old_fwd = self.get_provision_fwd_row()
        old_total = old_fwd + 1
        new_fwd = old_fwd + extra_rows
        new_total = old_total + extra_rows
        template_r = max(8, old_fwd - 1)

        # 1. Remember & unmerge any merged ranges at or below old_fwd
        shifted_merges = []
        to_unmerge = []
        for rng in list(ws.merged_cells.ranges):
            if rng.min_row >= old_fwd:
                to_unmerge.append(str(rng))
                shifted_merges.append((rng.min_row + extra_rows, rng.min_col, rng.max_row + extra_rows, rng.max_col))
        for ref in to_unmerge:
            ws.unmerge_cells(ref)

        # 2. Insert rows right before old_fwd
        ws.insert_rows(old_fwd, amount=extra_rows)

        # 3. Restore shifted merges
        for r1, c1, r2, c2 in shifted_merges:
            ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)

        # 4. Initialize newly inserted rows with exact styles & row formulas matching template_r
        new_row_indices = list(range(old_fwd, old_fwd + extra_rows))
        for r in new_row_indices:
            for c in range(1, 24):
                src_cell = ws.cell(template_r, c)
                dst_cell = ws.cell(r, c)
                if src_cell.has_style:
                    dst_cell.font = copy(src_cell.font)
                    dst_cell.fill = copy(src_cell.fill)
                    dst_cell.border = copy(src_cell.border)
                    dst_cell.alignment = copy(src_cell.alignment)
                    dst_cell.number_format = src_cell.number_format
            ws.cell(r, 1).value = r - 7  # Serial number
            ws.cell(r, 2).value = None
            ws.cell(r, 3).value = "KG"
            ws.cell(r, 4).value = f"=V{r}"
            ws.cell(r, 5).value = f"=W{r}"
            ws.cell(r, 6).value = 0
            ws.cell(r, 7).value = 0
            ws.cell(r, 8).value = f"=F{r}+D{r}"
            ws.cell(r, 9).value = f"=G{r}+E{r}"
            ws.cell(r, 10).value = f"=IFERROR(I{r}/H{r},0)"
            ws.cell(r, 11).value = 0
            ws.cell(r, 12).value = f"=K{r}*J{r}"
            ws.cell(r, 13).value = f"=H{r}-K{r}"
            ws.cell(r, 14).value = f"=M{r}*J{r}"
            ws.cell(r, 15).value = None
            ws.cell(r, 16).value = f"=IF(O{r}=0,,Q{r}/O{r})"
            ws.cell(r, 17).value = None
            ws.cell(r, 22).value = f"=O{r}"
            ws.cell(r, 23).value = f"=Q{r}"

        # 5. Update shifted 'FWD FROM BOND' row formulas at new_fwd
        ws.cell(new_fwd, 1).value = new_fwd - 7
        ws.cell(new_fwd, 4).value = f"=V{new_fwd}"
        ws.cell(new_fwd, 5).value = f"=W{new_fwd}"
        ws.cell(new_fwd, 8).value = f"=F{new_fwd}+D{new_fwd}"
        ws.cell(new_fwd, 9).value = f"=G{new_fwd}+E{new_fwd}"
        ws.cell(new_fwd, 10).value = f"=IFERROR(I{new_fwd}/H{new_fwd},0)"
        ws.cell(new_fwd, 12).value = f"=K{new_fwd}*J{new_fwd}"
        ws.cell(new_fwd, 13).value = f"=H{new_fwd}-K{new_fwd}"
        ws.cell(new_fwd, 14).value = f"=M{new_fwd}*J{new_fwd}"
        ws.cell(new_fwd, 16).value = f"=IF(O{new_fwd}=0,,Q{new_fwd}/O{new_fwd})"
        ws.cell(new_fwd, 19).value = "=SUM('Crew Account'!D36:W36)"
        ws.cell(new_fwd, 20).value = f"=IF(S{new_fwd}=0,0,U{new_fwd}/S{new_fwd})"
        ws.cell(new_fwd, 21).value = "='Bond Store Summary'!F12"
        ws.cell(new_fwd, 22).value = f"=S{new_fwd}"
        ws.cell(new_fwd, 23).value = f"=U{new_fwd}"

        # 6. Update shifted TOTAL row SUM formulas at new_total
        for col_l in ("E", "G", "I", "L", "N", "Q", "R", "S", "T", "U", "V", "W"):
            ws[f"{col_l}{new_total}"] = f"=SUM({col_l}8:{col_l}{new_fwd})"

        # 7. Update VICT STATEMENT cross-sheet links to point to new_total!
        if "VICT STATEMENT" in self.wb.sheetnames:
            ws_v = self.wb["VICT STATEMENT"]
            ws_v["F7"] = f"=' PROVISION'!G{new_total}"
            ws_v["L7"] = f"=' PROVISION'!N{new_total}"
            ws_v["F11"] = f"=' PROVISION'!W{new_total}"
            ws_v["L22"] = f"=' PROVISION'!L{new_total}"

        # 8. Update PROVISION print_area to include expanded rows
        ws.print_area = f"' PROVISION'!$A$1:$W${new_total + 5}"

        # 9. Rebuild formula index & invalidate PROVISION metadata
        self.evaluator.rebuild_index()
        self.sheet_meta.pop(" PROVISION", None)
        self.dirty = True
        return new_row_indices

    def _pdf_history_path(self) -> str:
        """Sidecar JSON storing exact PDF import history for the active workbook."""
        return self.filepath + ".pdf_imports.json"

    def get_pdf_import_history(self) -> list:
        """Load persisted PDF import batches for the active workbook (newest last)."""
        hp = self._pdf_history_path()
        if not os.path.exists(hp):
            return []
        try:
            with open(hp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _save_pdf_import_history(self, batches: list):
        hp = self._pdf_history_path()
        try:
            if not batches:
                if os.path.exists(hp):
                    os.remove(hp)
            else:
                with open(hp, "w", encoding="utf-8") as f:
                    json.dump(batches, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def shrink_provision_rows(self, start_row: int, count: int) -> int:
        """
        Safely delete `count` previously expanded Provision rows starting at `start_row`
        (strictly above FWD FROM BOND), restoring FWD FROM BOND, TOTAL, signatures, merges,
        print_area, and VICT STATEMENT cross-sheet links cleanly.
        """
        if count <= 0 or " PROVISION" not in self.wb.sheetnames:
            return 0

        ws = self.wb[" PROVISION"]
        old_fwd = self.get_provision_fwd_row()
        if start_row < 8 or start_row + count > old_fwd:
            return 0

        old_total = old_fwd + 1
        new_fwd = old_fwd - count
        new_total = old_total - count

        # 1. Remember & unmerge merged ranges at or below start_row
        shifted_merges = []
        to_unmerge = []
        for rng in list(ws.merged_cells.ranges):
            if rng.min_row >= start_row:
                to_unmerge.append(str(rng))
                if rng.min_row >= start_row + count:
                    shifted_merges.append((rng.min_row - count, rng.min_col, rng.max_row - count, rng.max_col))
        for ref in to_unmerge:
            ws.unmerge_cells(ref)

        # 2. Delete the rows
        ws.delete_rows(start_row, amount=count)

        # 3. Restore shifted merges
        for r1, c1, r2, c2 in shifted_merges:
            ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)

        # 4. Re-index formulas & serial numbers for all Provision rows from start_row .. new_fwd - 1
        for r in range(start_row, new_fwd):
            ws.cell(r, 1).value = r - 7
            ws.cell(r, 4).value = f"=V{r}"
            ws.cell(r, 5).value = f"=W{r}"
            ws.cell(r, 8).value = f"=F{r}+D{r}"
            ws.cell(r, 9).value = f"=G{r}+E{r}"
            ws.cell(r, 10).value = f"=IFERROR(I{r}/H{r},0)"
            ws.cell(r, 12).value = f"=K{r}*J{r}"
            ws.cell(r, 13).value = f"=H{r}-K{r}"
            ws.cell(r, 14).value = f"=M{r}*J{r}"
            ws.cell(r, 16).value = f"=IF(O{r}=0,,Q{r}/O{r})"
            ws.cell(r, 22).value = f"=O{r}"
            ws.cell(r, 23).value = f"=Q{r}"

        # 5. Update shifted FWD FROM BOND row at new_fwd
        ws.cell(new_fwd, 1).value = new_fwd - 7
        ws.cell(new_fwd, 4).value = f"=V{new_fwd}"
        ws.cell(new_fwd, 5).value = f"=W{new_fwd}"
        ws.cell(new_fwd, 8).value = f"=F{new_fwd}+D{new_fwd}"
        ws.cell(new_fwd, 9).value = f"=G{new_fwd}+E{new_fwd}"
        ws.cell(new_fwd, 10).value = f"=IFERROR(I{new_fwd}/H{new_fwd},0)"
        ws.cell(new_fwd, 12).value = f"=K{new_fwd}*J{new_fwd}"
        ws.cell(new_fwd, 13).value = f"=H{new_fwd}-K{new_fwd}"
        ws.cell(new_fwd, 14).value = f"=M{new_fwd}*J{new_fwd}"
        ws.cell(new_fwd, 16).value = f"=IF(O{new_fwd}=0,,Q{new_fwd}/O{new_fwd})"
        ws.cell(new_fwd, 19).value = "=SUM('Crew Account'!D36:W36)"
        ws.cell(new_fwd, 20).value = f"=IF(S{new_fwd}=0,0,U{new_fwd}/S{new_fwd})"
        ws.cell(new_fwd, 21).value = "='Bond Store Summary'!F12"
        ws.cell(new_fwd, 22).value = f"=S{new_fwd}"
        ws.cell(new_fwd, 23).value = f"=U{new_fwd}"

        # 6. Update shifted TOTAL row SUM formulas at new_total
        for col_l in ("E", "G", "I", "L", "N", "Q", "R", "S", "T", "U", "V", "W"):
            ws[f"{col_l}{new_total}"] = f"=SUM({col_l}8:{col_l}{new_fwd})"

        # 7. Update VICT STATEMENT cross-sheet links to new_total
        if "VICT STATEMENT" in self.wb.sheetnames:
            ws_v = self.wb["VICT STATEMENT"]
            ws_v["F7"] = f"=' PROVISION'!G{new_total}"
            ws_v["L7"] = f"=' PROVISION'!N{new_total}"
            ws_v["F11"] = f"=' PROVISION'!W{new_total}"
            ws_v["L22"] = f"=' PROVISION'!L{new_total}"

        # 8. Update print_area
        ws.print_area = f"' PROVISION'!$A$1:$W${new_total + 5}"

        # 9. Rebuild formula index & drop cached metadata
        self.evaluator.rebuild_index()
        self.sheet_meta.pop(" PROVISION", None)
        self.dirty = True
        return count

    def apply_pdf_purchases(
        self,
        entries: list,
        add_mode: bool = True,
        bond_discount_mode: str = "1.0",
        prov_discount_factor: float = 1.0,
        source_pdf_name: str = "PDF Invoice",
    ):
        """
        Apply reviewed PDF invoice entries into Bond Store Summary & PROVISION non-formula cells ONLY.
        - Automatically expands PROVISION rows if more new items exist than blank slots (0 items dropped!).
        - Records a persistent per-PDF transaction batch so clicking 'Delete PDF' cleanly removes ALL
          data from that PDF (including reversing added Qty/USD, clearing new slots, and removing
          auto-expanded rows).
        """
        bond_updated = []
        prov_updated = []
        skipped = []
        prov_expanded_rows = []

        empty_bond_rows = [r for r, nm in self.get_bond_catalog() if not nm]
        empty_prov_rows = [r for r, nm in self.get_provision_catalog() if not nm]
        needed_new_prov = sum(
            1 for e in entries
            if e.get("target_sheet") == " PROVISION" and e.get("row") is None and float(e.get("qty") or 0) > 0
        )
        if needed_new_prov > len(empty_prov_rows):
            extra = needed_new_prov - len(empty_prov_rows)
            added_rows = self.expand_provision_rows(extra)
            empty_prov_rows.extend(added_rows)
            prov_expanded_rows = list(added_rows)

        expanded_row_set = set(prov_expanded_rows)
        fwd_row = self.get_provision_fwd_row()
        touched_bond_rows = set()
        touched_prov_rows = set()

        # Per-row consolidated change trackers for exact rollback on Delete PDF
        bond_change_map = {}  # row -> dict
        prov_change_map = {}  # row -> dict

        def _num(v) -> float:
            try:
                if v is None or v == "":
                    return 0.0
                return float(v)
            except Exception:
                return 0.0

        for ent in entries:
            tgt = ent.get("target_sheet")
            qty = _num(ent.get("qty"))
            uprice = _num(ent.get("unit_price"))
            total_usd = _num(ent.get("total_usd"))
            desc = str(ent.get("description") or "").strip()
            unit = str(ent.get("unit") or "PCS").strip().upper()
            row = ent.get("row")

            if qty <= 0 or tgt not in ("Bond Store Summary", " PROVISION"):
                skipped.append(desc or "(invalid)")
                continue
            if total_usd <= 0 and uprice > 0:
                total_usd = qty * uprice
            if uprice <= 0 and total_usd > 0:
                uprice = total_usd / qty

            if tgt == "Bond Store Summary":
                if "Bond Store Summary" not in self.wb.sheetnames:
                    skipped.append(desc)
                    continue
                is_new_slot = False
                if row is None:
                    if not empty_bond_rows:
                        skipped.append(f"{desc} (no empty Bond slot)")
                        continue
                    row = empty_bond_rows.pop(0)
                    is_new_slot = True
                elif row in empty_bond_rows:
                    empty_bond_rows.remove(row)
                    is_new_slot = True

                if any(self.is_formula("Bond Store Summary", row, c) for c in (6, 7, 8)):
                    skipped.append(f"{desc} (Row {row} formula locked)")
                    continue

                raw_old_name = self.evaluator.raw_values.get(("Bond Store Summary", row, 2))
                raw_old_qty = self.evaluator.raw_values.get(("Bond Store Summary", row, 6))
                raw_old_uprice = self.evaluator.raw_values.get(("Bond Store Summary", row, 7))
                raw_old_disc = self.evaluator.raw_values.get(("Bond Store Summary", row, 8))

                old_qty = _num(raw_old_qty)
                old_uprice = _num(raw_old_uprice)
                old_disc = _num(raw_old_disc) or 0.9

                if row not in bond_change_map:
                    bond_change_map[row] = {
                        "row": row,
                        "was_new_slot": is_new_slot,
                        "old_name": raw_old_name,
                        "old_qty": raw_old_qty,
                        "old_uprice": raw_old_uprice,
                        "old_disc": raw_old_disc,
                        "added_qty": 0.0,
                        "added_net_usd": 0.0,
                    }

                if is_new_slot and desc and not self.is_formula("Bond Store Summary", row, 2):
                    self.wb["Bond Store Summary"].cell(row, 2).value = desc
                    self.evaluator.raw_values[("Bond Store Summary", row, 2)] = desc

                if bond_discount_mode == "1.0":
                    new_disc = 1.0
                elif bond_discount_mode == "0.9":
                    new_disc = 0.9
                else:
                    new_disc = old_disc

                # Derive exact unit cost from total_usd so Software Col I == EXACT PDF Price (no rounding drift!)
                exact_uprice = (total_usd / qty) if (total_usd > 0 and qty > 0) else uprice
                add_net = round(total_usd * new_disc, 4) if total_usd > 0 else round(qty * exact_uprice * new_disc, 4)
                should_add = (add_mode or (row in touched_bond_rows))
                if should_add and old_qty > 0:
                    new_qty = round(old_qty + qty, 4)
                    old_net = old_qty * old_uprice * old_disc
                    new_uprice = round(((old_net + add_net) / (new_qty * new_disc)) if (new_qty * new_disc) > 0 else exact_uprice, 6)
                else:
                    new_qty = round(qty, 4)
                    new_uprice = round(exact_uprice, 6)

                ws_b = self.wb["Bond Store Summary"]
                ws_b.cell(row, 6).value = new_qty
                ws_b.cell(row, 7).value = new_uprice
                ws_b.cell(row, 8).value = new_disc
                self.evaluator.raw_values[("Bond Store Summary", row, 6)] = new_qty
                self.evaluator.raw_values[("Bond Store Summary", row, 7)] = new_uprice
                self.evaluator.raw_values[("Bond Store Summary", row, 8)] = new_disc
                touched_bond_rows.add(row)

                rec = bond_change_map[row]
                rec["added_qty"] = round(rec["added_qty"] + qty, 4)
                rec["added_net_usd"] = round(rec["added_net_usd"] + add_net, 4)
                rec["new_name"] = str(self.evaluator.raw_values.get(("Bond Store Summary", row, 2)) or desc)
                rec["new_qty"] = new_qty
                rec["new_uprice"] = new_uprice
                rec["new_disc"] = new_disc
                rec["new_net_usd"] = round(new_qty * new_uprice * new_disc, 4)

                bond_updated.append((row, rec["new_name"], new_qty, round(new_qty * new_uprice * new_disc, 2)))

            elif tgt == " PROVISION":
                if " PROVISION" not in self.wb.sheetnames:
                    skipped.append(desc)
                    continue
                is_new_slot = False
                if row is None:
                    if not empty_prov_rows:
                        skipped.append(f"{desc} (no blank Provision slot)")
                        continue
                    row = empty_prov_rows.pop(0)
                    is_new_slot = True
                elif row in empty_prov_rows:
                    empty_prov_rows.remove(row)
                    is_new_slot = True

                if row == fwd_row or any(self.is_formula(" PROVISION", row, c) for c in (15, 17)):
                    skipped.append(f"{desc} (Row {row} formula locked)")
                    continue

                raw_old_name = self.evaluator.raw_values.get((" PROVISION", row, 2))
                raw_old_unit = self.evaluator.raw_values.get((" PROVISION", row, 3))
                raw_old_qty = self.evaluator.raw_values.get((" PROVISION", row, 15))
                raw_old_usd = self.evaluator.raw_values.get((" PROVISION", row, 17))

                old_qty = _num(raw_old_qty)
                old_usd = _num(raw_old_usd)

                if row not in prov_change_map:
                    prov_change_map[row] = {
                        "row": row,
                        "was_new_slot": is_new_slot,
                        "was_expanded_row": (row in expanded_row_set),
                        "old_name": raw_old_name,
                        "old_unit": raw_old_unit,
                        "old_qty": raw_old_qty,
                        "old_usd": raw_old_usd,
                        "added_qty": 0.0,
                        "added_usd": 0.0,
                    }

                if is_new_slot and desc:
                    if not self.is_formula(" PROVISION", row, 2):
                        self.wb[" PROVISION"].cell(row, 2).value = desc.upper()
                        self.evaluator.raw_values[(" PROVISION", row, 2)] = desc.upper()
                    if not self.is_formula(" PROVISION", row, 3):
                        self.wb[" PROVISION"].cell(row, 3).value = unit
                        self.evaluator.raw_values[(" PROVISION", row, 3)] = unit

                eff_total = round(total_usd * prov_discount_factor, 2)
                should_add = (add_mode or (row in touched_prov_rows))
                if should_add and old_qty > 0:
                    new_qty = round(old_qty + qty, 4)
                    new_usd = round(old_usd + eff_total, 2)
                else:
                    new_qty = round(qty, 4)
                    new_usd = round(eff_total, 2)

                ws_p = self.wb[" PROVISION"]
                ws_p.cell(row, 15).value = new_qty
                ws_p.cell(row, 17).value = new_usd
                self.evaluator.raw_values[(" PROVISION", row, 15)] = new_qty
                self.evaluator.raw_values[(" PROVISION", row, 17)] = new_usd
                touched_prov_rows.add(row)

                rec = prov_change_map[row]
                rec["added_qty"] = round(rec["added_qty"] + qty, 4)
                rec["added_usd"] = round(rec["added_usd"] + eff_total, 2)
                rec["new_name"] = str(self.evaluator.raw_values.get((" PROVISION", row, 2)) or desc)
                rec["new_qty"] = new_qty
                rec["new_usd"] = new_usd

                prov_updated.append((row, rec["new_name"], new_qty, new_usd))

        batch_id = None
        if bond_updated or prov_updated:
            self.evaluator.recalculate_all()
            self.dirty = True
            # Persist transaction record to sidecar JSON so Delete PDF works even after restarting the app!
            batch_id = f"pdf_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:19]}"
            batch = {
                "id": batch_id,
                "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "pdf_name": os.path.basename(source_pdf_name or "PDF Invoice"),
                "add_mode": bool(add_mode),
                "bond_changes": list(bond_change_map.values()),
                "prov_changes": list(prov_change_map.values()),
                "prov_expanded_rows": sorted(prov_expanded_rows),
                "total_bond_usd": round(sum(c["added_net_usd"] for c in bond_change_map.values()), 2),
                "total_prov_usd": round(sum(c["added_usd"] for c in prov_change_map.values()), 2),
            }
            history = self.get_pdf_import_history()
            history.append(batch)
            self._save_pdf_import_history(history)

        return {
            "batch_id": batch_id,
            "bond_updated": bond_updated,
            "prov_updated": prov_updated,
            "skipped": skipped,
            "prov_expanded_count": len(prov_expanded_rows),
        }

    def delete_pdf_import_batch(self, batch_id: str) -> dict:
        """
        Completely remove ALL data contributed by a specific imported PDF batch:
        - Reverses Bond Store & Provision quantities/prices (restoring exact pre-import values or
          subtracting this batch's contribution if another PDF later added to the same row).
        - Clears newly filled Bond Store slots (rows 37-39) and Provision blank slots.
        - Removes dynamically expanded Provision rows added by this batch and shifts any later
          batches' stored row numbers down cleanly.
        """
        history = self.get_pdf_import_history()
        idx_target = next((i for i, b in enumerate(history) if b.get("id") == batch_id), None)
        if idx_target is None:
            raise ValueError("Selected PDF import record was not found.")

        batch = history[idx_target]
        later_batches = history[idx_target + 1:]
        later_bond_rows = {c["row"] for b in later_batches for c in b.get("bond_changes", [])}
        later_prov_rows = {c["row"] for b in later_batches for c in b.get("prov_changes", [])}

        bond_reverted = 0
        prov_reverted = 0
        prov_rows_removed = 0

        def _num(v) -> float:
            try:
                if v is None or v == "":
                    return 0.0
                return float(v)
            except Exception:
                return 0.0

        # 1. Revert Bond Store Summary changes (order-independent & exact!)
        if "Bond Store Summary" in self.wb.sheetnames:
            ws_b = self.wb["Bond Store Summary"]
            for ch in batch.get("bond_changes", []):
                r = ch["row"]
                if any(self.is_formula("Bond Store Summary", r, c) for c in (6, 7, 8)):
                    continue
                cur_q = _num(self.evaluator.raw_values.get(("Bond Store Summary", r, 6)))
                cur_p = _num(self.evaluator.raw_values.get(("Bond Store Summary", r, 7)))
                cur_d = _num(self.evaluator.raw_values.get(("Bond Store Summary", r, 8))) or 0.9
                cur_net = round(cur_q * cur_p * cur_d, 4)
                rec_new_q = _num(ch.get("new_qty"))
                rec_new_net = _num(ch.get("new_net_usd")) or round(rec_new_q * _num(ch.get("new_uprice")) * (_num(ch.get("new_disc")) or 0.9), 4)

                # If current cell STILL exactly matches the post-import state of this batch AND no later batch touched it,
                # restore exact pre-import snapshot (preserves original Col H discount & Col G unit cost cleanly).
                exact_snapshot_match = (
                    r not in later_bond_rows
                    and abs(cur_q - rec_new_q) < 1e-4
                    and abs(cur_net - rec_new_net) < 0.02
                )
                if exact_snapshot_match or not batch.get("add_mode", True):
                    old_q = ch.get("old_qty")
                    old_p = ch.get("old_uprice")
                    old_d = ch.get("old_disc")
                    ws_b.cell(r, 6).value = old_q
                    ws_b.cell(r, 7).value = old_p
                    if old_d is not None:
                        ws_b.cell(r, 8).value = old_d
                        self.evaluator.raw_values[("Bond Store Summary", r, 8)] = old_d
                    if old_q is None:
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 6), None)
                    else:
                        self.evaluator.raw_values[("Bond Store Summary", r, 6)] = old_q
                    if old_p is None:
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 7), None)
                    else:
                        self.evaluator.raw_values[("Bond Store Summary", r, 7)] = old_p
                    if ch.get("was_new_slot") and not self.is_formula("Bond Store Summary", r, 2):
                        old_nm = ch.get("old_name")
                        ws_b.cell(r, 2).value = old_nm
                        if old_nm is None:
                            self.evaluator.raw_values.pop(("Bond Store Summary", r, 2), None)
                        else:
                            self.evaluator.raw_values[("Bond Store Summary", r, 2)] = old_nm
                else:
                    # Commutative subtraction: works in ANY deletion order (PDF #1 before #2, etc.)
                    rem_q = round(cur_q - _num(ch.get("added_qty")), 4)
                    rem_net = round(cur_net - _num(ch.get("added_net_usd")), 4)
                    if rem_q <= 1e-6 or rem_net <= 1e-6:
                        ws_b.cell(r, 6).value = None
                        ws_b.cell(r, 7).value = None
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 6), None)
                        self.evaluator.raw_values.pop(("Bond Store Summary", r, 7), None)
                        if ch.get("was_new_slot") and r not in later_bond_rows and not self.is_formula("Bond Store Summary", r, 2):
                            old_nm = ch.get("old_name")
                            ws_b.cell(r, 2).value = old_nm
                            if old_nm is None:
                                self.evaluator.raw_values.pop(("Bond Store Summary", r, 2), None)
                            else:
                                self.evaluator.raw_values[("Bond Store Summary", r, 2)] = old_nm
                    else:
                        rem_p = round(rem_net / (rem_q * cur_d), 6)
                        ws_b.cell(r, 6).value = rem_q
                        ws_b.cell(r, 7).value = rem_p
                        self.evaluator.raw_values[("Bond Store Summary", r, 6)] = rem_q
                        self.evaluator.raw_values[("Bond Store Summary", r, 7)] = rem_p
                bond_reverted += 1

        # 2. Revert PROVISION changes (order-independent & exact!)
        if " PROVISION" in self.wb.sheetnames:
            ws_p = self.wb[" PROVISION"]
            fwd_r = self.get_provision_fwd_row()
            for ch in batch.get("prov_changes", []):
                r = ch["row"]
                if r >= fwd_r or any(self.is_formula(" PROVISION", r, c) for c in (15, 17)):
                    continue
                cur_q = _num(self.evaluator.raw_values.get((" PROVISION", r, 15)))
                cur_u = _num(self.evaluator.raw_values.get((" PROVISION", r, 17)))
                rec_new_q = _num(ch.get("new_qty"))
                rec_new_u = _num(ch.get("new_usd"))

                exact_snapshot_match = (
                    r not in later_prov_rows
                    and abs(cur_q - rec_new_q) < 1e-4
                    and abs(cur_u - rec_new_u) < 0.02
                )
                if exact_snapshot_match or not batch.get("add_mode", True):
                    old_q = ch.get("old_qty")
                    old_u = ch.get("old_usd")
                    ws_p.cell(r, 15).value = old_q
                    ws_p.cell(r, 17).value = old_u
                    if old_q is None:
                        self.evaluator.raw_values.pop((" PROVISION", r, 15), None)
                    else:
                        self.evaluator.raw_values[(" PROVISION", r, 15)] = old_q
                    if old_u is None:
                        self.evaluator.raw_values.pop((" PROVISION", r, 17), None)
                    else:
                        self.evaluator.raw_values[(" PROVISION", r, 17)] = old_u
                    if ch.get("was_new_slot"):
                        old_nm = ch.get("old_name")
                        old_un = ch.get("old_unit")
                        ws_p.cell(r, 2).value = old_nm
                        ws_p.cell(r, 3).value = old_un if old_un is not None else "KG"
                        if old_nm is None:
                            self.evaluator.raw_values.pop((" PROVISION", r, 2), None)
                        else:
                            self.evaluator.raw_values[(" PROVISION", r, 2)] = old_nm
                else:
                    rem_q = round(cur_q - _num(ch.get("added_qty")), 4)
                    rem_u = round(cur_u - _num(ch.get("added_usd")), 2)
                    if rem_q <= 1e-6 or rem_u <= 1e-6:
                        ws_p.cell(r, 15).value = None
                        ws_p.cell(r, 17).value = None
                        self.evaluator.raw_values.pop((" PROVISION", r, 15), None)
                        self.evaluator.raw_values.pop((" PROVISION", r, 17), None)
                        if ch.get("was_new_slot") and r not in later_prov_rows:
                            old_nm = ch.get("old_name")
                            old_un = ch.get("old_unit")
                            ws_p.cell(r, 2).value = old_nm
                            ws_p.cell(r, 3).value = old_un if old_un is not None else "KG"
                            if old_nm is None:
                                self.evaluator.raw_values.pop((" PROVISION", r, 2), None)
                            else:
                                self.evaluator.raw_values[(" PROVISION", r, 2)] = old_nm
                    else:
                        ws_p.cell(r, 15).value = rem_q
                        ws_p.cell(r, 17).value = rem_u
                        self.evaluator.raw_values[(" PROVISION", r, 15)] = rem_q
                        self.evaluator.raw_values[(" PROVISION", r, 17)] = rem_u
                prov_reverted += 1

            # 3. Remove any expanded Provision rows created by this batch (if untouched by later batches)
            exp_rows = sorted(batch.get("prov_expanded_rows", []))
            if exp_rows and not any(r in later_prov_rows for r in exp_rows):
                start_r = exp_rows[0]
                cnt = len(exp_rows)
                if exp_rows == list(range(start_r, start_r + cnt)):
                    prov_rows_removed = self.shrink_provision_rows(start_r, cnt)
                    # Shift row indices in any remaining later batches down by `cnt`
                    if prov_rows_removed > 0:
                        for lb in later_batches:
                            for ch2 in lb.get("prov_changes", []):
                                if ch2["row"] > start_r:
                                    ch2["row"] -= prov_rows_removed
                            lb["prov_expanded_rows"] = [
                                (rr - prov_rows_removed if rr > start_r else rr)
                                for rr in lb.get("prov_expanded_rows", [])
                            ]

        # Remove this batch from persisted history
        del history[idx_target]
        self._save_pdf_import_history(history)

        self.evaluator.recalculate_all()
        self.dirty = True
        return {
            "pdf_name": batch.get("pdf_name", ""),
            "bond_reverted": bond_reverted,
            "prov_reverted": prov_reverted,
            "prov_rows_removed": prov_rows_removed,
        }

    def delete_all_pdf_imports(self) -> dict:
        """Delete ALL tracked PDF import batches in reverse chronological order (complete clean wipe)."""
        history = self.get_pdf_import_history()
        total_batches = len(history)
        tot_bond = 0
        tot_prov = 0
        tot_rows_removed = 0
        for batch in reversed(list(history)):
            res = self.delete_pdf_import_batch(batch["id"])
            tot_bond += res["bond_reverted"]
            tot_prov += res["prov_reverted"]
            tot_rows_removed += res["prov_rows_removed"]
        return {
            "batches_deleted": total_batches,
            "bond_reverted": tot_bond,
            "prov_reverted": tot_prov,
            "prov_rows_removed": tot_rows_removed,
        }

    def clear_all_monthly_purchases(
        self,
        clear_provision: bool = True,
        clear_bond: bool = True,
        remove_extra_prov_rows: bool = True,
    ) -> dict:
        """
        Reset all monthly purchase columns (PROVISION O & Q, Bond Store F & G) cleanly to blank.
        Ideal for clearing untracked PDF imports from earlier versions while preserving
        Opening Stock, Remaining Stock, Crew Data, and ALL Excel formulas.
        """
        prov_cleared = 0
        bond_cleared = 0
        prov_rows_removed = 0

        if clear_provision and " PROVISION" in self.wb.sheetnames:
            ws_p = self.wb[" PROVISION"]
            fwd_r = self.get_provision_fwd_row()
            for r in range(8, fwd_r):
                if any(self.is_formula(" PROVISION", r, c) for c in (15, 17)):
                    continue
                if self.evaluator.raw_values.get((" PROVISION", r, 15)) is not None or self.evaluator.raw_values.get((" PROVISION", r, 17)) is not None:
                    ws_p.cell(r, 15).value = None
                    ws_p.cell(r, 17).value = None
                    self.evaluator.raw_values.pop((" PROVISION", r, 15), None)
                    self.evaluator.raw_values.pop((" PROVISION", r, 17), None)
                    prov_cleared += 1
            # Remove any dynamically expanded rows beyond the original 372 catalog items (row 380)
            if remove_extra_prov_rows and fwd_r > 380:
                extra_cnt = fwd_r - 380
                prov_rows_removed = self.shrink_provision_rows(380, extra_cnt)

        if clear_bond and "Bond Store Summary" in self.wb.sheetnames:
            ws_b = self.wb["Bond Store Summary"]
            for r in range(20, 40):
                if any(self.is_formula("Bond Store Summary", r, c) for c in (6, 7)):
                    continue
                if self.evaluator.raw_values.get(("Bond Store Summary", r, 6)) is not None or self.evaluator.raw_values.get(("Bond Store Summary", r, 7)) is not None:
                    ws_b.cell(r, 6).value = None
                    ws_b.cell(r, 7).value = None
                    self.evaluator.raw_values.pop(("Bond Store Summary", r, 6), None)
                    self.evaluator.raw_values.pop(("Bond Store Summary", r, 7), None)
                    bond_cleared += 1

        # Clear persisted PDF history when both are cleared, or filter history accordingly
        if clear_provision and clear_bond:
            self._save_pdf_import_history([])
        elif clear_provision or clear_bond:
            hist = self.get_pdf_import_history()
            new_hist = []
            for b in hist:
                if clear_provision:
                    b["prov_changes"] = []
                    b["prov_expanded_rows"] = []
                    b["total_prov_usd"] = 0.0
                if clear_bond:
                    b["bond_changes"] = []
                    b["total_bond_usd"] = 0.0
                if b.get("bond_changes") or b.get("prov_changes"):
                    new_hist.append(b)
            self._save_pdf_import_history(new_hist)

        self.evaluator.recalculate_all()
        self.dirty = True
        return {
            "prov_cleared": prov_cleared,
            "bond_cleared": bond_cleared,
            "prov_rows_removed": prov_rows_removed,
        }

    # =========================================================================
    # EXPORT EXCEL (.xlsx) & PDF (.pdf)
    # =========================================================================
    def export_excel(self, dest_xlsx: str, recalc_with_excel: bool = True):
        dest_abs = os.path.abspath(dest_xlsx)
        os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
        with self._save_lock:
            self._refresh_image_streams()
            self.wb._external_links = []
            self.wb.save(dest_abs)

        did_com = False
        if recalc_with_excel and sys.platform.startswith("win"):
            try:
                import pythoncom
                import win32com.client as win32
                pythoncom.CoInitialize()
                excel = win32.DispatchEx("Excel.Application")
                excel.Visible = False
                excel.DisplayAlerts = False
                try:
                    wb_com = excel.Workbooks.Open(dest_abs, UpdateLinks=0, ReadOnly=False)
                    excel.CalculateFullRebuild()
                    wb_com.Save()
                    wb_com.Close(SaveChanges=True)
                    did_com = True
                finally:
                    excel.Quit()
                    pythoncom.CoUninitialize()
            except Exception:
                did_com = False
        return dest_abs, did_com

    def export_pdf(self, dest_path: str, sheet_names: list, separate_files: bool = False):
        self.save(self.filepath)
        valid_sheets = [s for s in sheet_names if s in self.wb.sheetnames]
        if not valid_sheets:
            valid_sheets = [self.wb.sheetnames[0]]

        if sys.platform.startswith("win"):
            try:
                return self._export_pdf_excel_com(self.filepath, dest_path, valid_sheets, separate_files)
            except Exception as com_err:
                files = self._export_pdf_reportlab(dest_path, valid_sheets, separate_files)
                return files, f"Built-in PDF Engine (Excel COM unavailable: {com_err})"
        files = self._export_pdf_reportlab(dest_path, valid_sheets, separate_files)
        return files, "Built-in ReportLab PDF Engine"

    def _export_pdf_excel_com(self, xlsx_abs: str, dest_path: str, valid_sheets: list, separate_files: bool):
        import pythoncom
        import win32com.client as win32

        pythoncom.CoInitialize()
        excel = win32.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        generated = []
        try:
            wb_com = excel.Workbooks.Open(xlsx_abs, UpdateLinks=0, ReadOnly=False)
            excel.CalculateFullRebuild()
            wb_com.Save()
            if separate_files:
                os.makedirs(dest_path, exist_ok=True)
                tag = self.get_workbook_tag()
                for idx, sn in enumerate(valid_sheets, start=1):
                    safe = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in sn).strip().replace(" ", "_")
                    out_pdf = os.path.abspath(os.path.join(dest_path, f"{idx:02d}_{safe}_{tag}.pdf"))
                    wb_com.Worksheets(sn).ExportAsFixedFormat(0, out_pdf)
                    generated.append(out_pdf)
            else:
                out_pdf = os.path.abspath(dest_path)
                os.makedirs(os.path.dirname(out_pdf), exist_ok=True)
                wb_com.Worksheets(valid_sheets).Select()
                wb_com.ActiveSheet.ExportAsFixedFormat(0, out_pdf)
                generated.append(out_pdf)
            wb_com.Close(SaveChanges=False)
        finally:
            excel.Quit()
            pythoncom.CoUninitialize()
        return generated, "Microsoft Excel Native PDF Engine"

    def _export_pdf_reportlab(self, dest_path: str, valid_sheets: list, separate_files: bool):
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, PageBreak
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

        styles = getSampleStyleSheet()
        hdr_style = ParagraphStyle("SH", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#0F2942"), spaceAfter=6)
        cell_style = ParagraphStyle("CL", parent=styles["Normal"], fontSize=6.5, leading=8)

        def build_sheet_elements(sn: str):
            meta = self.get_sheet_meta(sn)
            elems = [Paragraph(f"Sheet: {sn.strip()}", hdr_style)]
            rows_data = []
            max_cols = min(meta.max_col, 24)
            for r in range(1, min(meta.max_row, 400) + 1):
                row_txt = [self.get_display_value(sn, r, c) for c in range(1, max_cols + 1)]
                if any(x != "" for x in row_txt):
                    rows_data.append([Paragraph(x[:60].replace("&", "&amp;").replace("<", "&lt;"), cell_style) for x in row_txt])
            if rows_data:
                col_w = (landscape(A4)[0] - 40) / max_cols
                t = Table(rows_data, colWidths=[col_w] * max_cols, repeatRows=1)
                t.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF5")),
                ]))
                elems.append(t)
            return elems

        generated = []
        if separate_files:
            os.makedirs(dest_path, exist_ok=True)
            tag = self.get_workbook_tag()
            for idx, sn in enumerate(valid_sheets, start=1):
                safe = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in sn).strip().replace(" ", "_")
                out_pdf = os.path.abspath(os.path.join(dest_path, f"{idx:02d}_{safe}_{tag}.pdf"))
                doc = SimpleDocTemplate(out_pdf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=20, bottomMargin=20)
                doc.build(build_sheet_elements(sn))
                generated.append(out_pdf)
        else:
            out_pdf = os.path.abspath(dest_path)
            os.makedirs(os.path.dirname(out_pdf), exist_ok=True)
            doc = SimpleDocTemplate(out_pdf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=20, bottomMargin=20)
            story = []
            for idx, sn in enumerate(valid_sheets):
                if idx > 0:
                    story.append(PageBreak())
                story.extend(build_sheet_elements(sn))
            doc.build(story)
            generated.append(out_pdf)
        return generated
