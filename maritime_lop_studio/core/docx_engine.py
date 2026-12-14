import copy
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt, RGBColor

from maritime_lop_studio.core.custom_form_builder import build_standardized_form_docx
from maritime_lop_studio.core.storage import (
    delete_custom_form_record,
    get_custom_form_docx_path,
    get_custom_forms_dir,
    get_updated_master_path,
    has_updated_master,
    load_custom_forms_manifest,
    resource_path,
    save_custom_forms_manifest,
)


MASTER_TEMPLATE_REL = os.path.join("templates", "Maritime_LOP_Blank_Forms_68_Final-v16.docx")

GROUPS = {
    1: ("PRE-CARGO OPERATIONS", "Nhóm 1: Tàu trước khi làm hàng"),
    2: ("DURING CARGO OPERATIONS", "Nhóm 2: Tàu trong khi làm hàng"),
    3: ("POST-CARGO OPERATIONS", "Nhóm 3: Tàu sau khi làm hàng"),
    4: ("AT SEA & VOYAGE OPERATIONS", "Nhóm 4: Tàu chạy trên biển"),
    5: ("BUNKERING OPERATIONS", "Nhóm 5: Quá trình nhận dầu (Bunkering)"),
}

BLANK_RE = re.compile(r"_{3,}")


@dataclass
class FormSummary:
    code: str
    group_num: int
    group_en: str
    group_vn: str
    title_en: str
    title_vn: str
    issuer: str
    start_idx: int
    end_idx: int
    is_custom: bool = False
    custom_docx_path: str = ""
    custom_meta: Optional[Dict[str, Any]] = None


@dataclass
class FieldSpec:
    """Represents a single editable field inside a form."""
    key: str
    section: str  # "Letterhead", "Header Details", "Body & Options", "Data Tables", "Signatures & Receipt"
    label: str
    kind: str  # "text", "date", "time", "dropdown", "combobox", "checkbox", "table_cell"
    default: Any = ""
    options: List[str] = field(default_factory=list)
    autofill_key: str = ""
    # Addressing inside the form's XML element list:
    block_idx: int = 0
    cell_rc: Optional[Tuple[int, int]] = None
    para_idx: int = 0
    target_type: str = ""  # "sdt", "blank_run", "checkbox_run", "empty_cell"
    target_index: int = 0  # index of SDT / run in paragraph
    placeholder: str = ""
    table_meta: Optional[Dict[str, Any]] = None


def _node_text(el) -> str:
    return "".join(t.text or "" for t in el.findall(f".//{qn('w:t')}"))


def _clean_context_label(before: str, after: str, fallback: str) -> str:
    b = re.sub(r"\s+", " ", before).strip()
    a = re.sub(r"\s+", " ", after).strip()

    # Check common maritime context cues right before the blank
    b_low = b.lower()
    if "master of m/v" in b_low[-18:] or "master of m/t" in b_low[-18:]:
        return "Vessel Name (Signature)"
    if b_low.endswith("m/v") or b_low.endswith("m/t"):
        return "Vessel Name"
    if "imo no.:" in b_low[-15:] or "imo:" in b_low[-10:]:
        return "IMO No."
    if "flag:" in b_low[-12:]:
        return "Flag"
    if "call sign:" in b_low[-15:]:
        return "Call Sign"
    if "official / imo no." in b_low[-25:]:
        return "Official / IMO No."
    if "official no.:" in b_low[-18:]:
        return "Official No."
    if re.search(r"\bgt:\s*$", b_low):
        return "Gross Tonnage (GT)"
    if re.search(r"\bnt:\s*$", b_low):
        return "Net Tonnage (NT)"
    if "at position" in b_low[-18:] or "vessel position" in b_low[-22:] or b_low.endswith("position:") or b_low.endswith("position"):
        return "Vessel Position"
    if "choose arrival location" in b_low[-32:] or "port of" in b_low[-14:] or "port:" in b_low[-10:] or "arrived at" in b_low[-18:] or "berthing at" in b_low[-18:] or "lying at the port of" in b_low[-25:] or "orders at" in b_low[-16:] or "anchorage at" in b_low[-18:] or b_low.endswith(" at"):
        return "Port / Location"
    if "company name:" in b_low[-18:]:
        return "Company Name"
    if "survey company:" in b_low[-20:]:
        return "Survey Company"
    if "tel/email:" in b_low[-15:]:
        return "Tel / Email"
    if "hook:" in b_low[-10:] or "hook mode" in b_low[-14:]:
        return "Hook SWL (MT)"
    if "grab:" in b_low[-10:] or "grab mode" in b_low[-14:]:
        return "Grab SWL (MT)"
    if "c/o:" in b_low[-8:]:
        return "Chief Officer Name"
    if "cargo of" in b_low[-14:] or "loading of" in b_low[-15:]:
        return "Cargo Name"
    if a.lower().startswith("mt"):
        return "Cargo Quantity (MT)"
    if "hold(s) no." in b_low[-18:] or "hold no." in b_low[-15:]:
        return "Hold No(s)."
    if "master of m/v" in b_low[-20:] or "master of m/t" in b_low[-20:]:
        return "Vessel Name (Signature)"
    if "on behalf of:" in b_low[-18:]:
        return "Receiver / On Behalf Of"
    if "name & title:" in b_low[-18:]:
        return "Receiver Name & Title"
    if "name:" in b_low[-10:]:
        if "ship's stamp" in a.lower():
            return "Master Name"
        return "Name"
    if "remarks:" in b_low[-14:]:
        return "Remarks"
    if "tugboat(s)" in b_low[-16:] or "tug:" in b_low[-8:]:
        return "Tugboat Name(s)"
    if "barge:" in b_low[-10:] or "bunker barge" in b_low[-18:]:
        return "Bunker Barge Name"
    if "bdn" in b_low[-10:]:
        return "BDN No."
    if "grade:" in b_low[-10:]:
        return "Fuel Grade"
    if "lighter no." in b_low[-16:]:
        return "Lighter No."
    if "voy:" in b_low[-8:]:
        return "Voyage No."
    if "pass" in b_low[-16:] and "no." in b_low[-8:]:
        return "Passport / ID No."

    # Generic fallback: take last few meaningful words before blank
    words = [w for w in re.split(r"[\s|]+", b) if w and not BLANK_RE.fullmatch(w)]
    if words:
        snippet = " ".join(words[-4:]).strip(":,;(- ")
        if snippet:
            return snippet[:38]
    if a:
        a_words = [w for w in re.split(r"[\s|]+", a) if w and not BLANK_RE.fullmatch(w)]
        if a_words:
            return ("Before: " + " ".join(a_words[:3]))[:38]
    return fallback


def _detect_autofill_key(label: str, before: str, section: str) -> str:
    lbl = label.lower().strip()
    b_low = before.lower()
    if section == "Signatures & Receipt":
        if "vessel name" in lbl or "master of m/v" in b_low or "master of m/t" in b_low:
            return "vessel_name"
        if "chief officer" in lbl or "c/o:" in b_low:
            return "chief_officer_name"
        if "chief engineer" in lbl:
            return "chief_engineer_name"
        if lbl in ("master name", "name") and ("ship's stamp" in b_low or "master" in b_low or "name:" in b_low):
            return "master_name"
        if lbl == "port / location" or b_low.endswith("port:") or "at the port of" in b_low or b_low.endswith("place:"):
            return "default_port"
        return ""
    if section == "Header Details":
        if lbl in ("to", "tendered to", "to (agents)", "to (stevedores)"):
            return "default_to"
        if lbl == "cc":
            return "default_cc"
        if lbl in ("ref no.", "ref no", "voyage / ref no."):
            return "auto_ref_no"
        if "registry" in lbl and "port" in lbl:
            return "port_of_registry"
    if "vessel name" in lbl or b_low.endswith("m/v") or b_low.endswith("m/t"):
        return "vessel_name"
    if "imo" in lbl:
        return "imo_no"
    if lbl == "flag" or "under the flag of" in b_low:
        return "flag"
    if "call sign" in lbl:
        return "call_sign"
    if "voyage" in lbl and "per b/l" not in lbl:
        return "default_voyage"
    if "position" in lbl and "cargo" not in lbl:
        return "default_position"
    if lbl in ("port / location", "port / anchorage", "port & berth", "port & terminal", "load port", "current port", "port of noting", "place"):
        return "default_port"
    if lbl in ("cargo", "cargo name", "intended cargo", "cargo discharged"):
        return "default_cargo"
    if "gross tonnage" in lbl:
        return "gt"
    if "net tonnage" in lbl:
        return "nt"
    if "chief officer" in lbl:
        return "chief_officer_name"
    if "chief engineer" in lbl:
        return "chief_engineer_name"
    if "undersigned" in b_low and "master" in lbl:
        return "master_name"
    return ""


def _is_signature_draw_line(p_el, run_idx: int, runs: list) -> bool:
    """Detect visual signature drawing lines (to leave blank for wet ink signature)."""
    p_txt = _node_text(p_el).strip()
    run_txt = _node_text(runs[run_idx]).strip()
    # Standalone underline paragraph (e.g., "__________________________________")
    if p_txt == run_txt and len(run_txt) >= 12:
        return True
    # Underline right before "Name, Signature" / "Signature & Stamp" / "Master & Ship's Stamp"
    after_txt = "".join(_node_text(r) for r in runs[run_idx + 1:]).lower()
    before_txt = "".join(_node_text(r) for r in runs[:run_idx]).lower()
    if before_txt.strip().endswith("signature & stamp:") or before_txt.strip().endswith("signature:"):
        return True
    if any(k in after_txt for k in ["name, signature", "name & signature", "signature & ship's stamp", "master & ship's stamp", "official seal & date", "agent name & stamp"]):
        if not before_txt.strip() or before_txt.strip().endswith("acknowledged:") or before_txt.strip().endswith("correct:") or before_txt.strip().endswith("before me:") or before_txt.strip().endswith("company:"):
            return True
    return False


class MaritimeFormEngine:
    """Loads the 68-form finalized DOCX master template, parses fields, and exports single DOCX files."""

    def __init__(self, template_path: Optional[str] = None):
        self.bundled_template_path = template_path or resource_path(MASTER_TEMPLATE_REL)
        if not os.path.exists(self.bundled_template_path):
            raise FileNotFoundError(f"Master template not found: {self.bundled_template_path}")
        self._custom_template_override = template_path is not None
        self.template_path = self.bundled_template_path
        self._doc = None
        self._body_children: List[Any] = []
        self._builtin_forms: List[FormSummary] = []
        self.forms: List[FormSummary] = []
        self._forms_by_code: Dict[str, FormSummary] = {}
        self.reload_all()

    def reload_all(self) -> None:
        """Reload master library (using IMO-updated copy if present) plus all user custom forms."""
        if not self._custom_template_override and has_updated_master():
            self.template_path = str(get_updated_master_path())
        else:
            self.template_path = self.bundled_template_path
        self._doc = Document(self.template_path)
        self._body_children = list(self._doc.element.body)
        self._builtin_forms = []
        self.forms = []
        self._forms_by_code = {}
        self._index_forms()
        self.reload_custom_forms()

    def _index_forms(self) -> None:
        # 1. Read Master Index metadata (code, title_en, title_vn, issuer)
        meta_rows: List[Tuple[str, str, str, str]] = []
        for t in self._doc.tables:
            if len(t.columns) == 4 and t.cell(0, 0).text.strip() == "Mã":
                for ri in range(1, len(t.rows)):
                    meta_rows.append((
                        t.cell(ri, 0).text.strip(),
                        t.cell(ri, 1).text.strip(),
                        t.cell(ri, 2).text.strip(),
                        t.cell(ri, 3).text.strip(),
                    ))

        # 2. Find letterhead starts and section divider tables in body XML
        starts: List[int] = []
        dividers: List[int] = []
        for idx, el in enumerate(self._body_children):
            if el.tag == qn("w:tbl"):
                txt = _node_text(el)
                if any(k in txt for k in ["IMO No.:", "REQUESTOR / COMPANY LETTERHEAD", "SURVEY COMPANY / INSPECTOR LETTERHEAD"]):
                    starts.append(idx)
                elif "SECTION 0" in txt and "BLANK FORMS" in txt:
                    dividers.append(idx)

        if len(starts) != len(meta_rows):
            raise RuntimeError(f"Template mismatch: found {len(starts)} forms vs {len(meta_rows)} index rows.")

        for i, st in enumerate(starts):
            code, title_en, title_vn, issuer = meta_rows[i]
            next_limit = starts[i + 1] if i + 1 < len(starts) else len(self._body_children) - 1
            for d in dividers:
                if st < d < next_limit:
                    next_limit = d
                    break
            end = next_limit
            while end > st:
                prev = self._body_children[end - 1]
                if prev.tag == qn("w:p"):
                    txt = _node_text(prev).strip()
                    has_br = prev.find(f".//{qn('w:br')}[@{qn('w:type')}='page']") is not None
                    if txt == "" or has_br:
                        end -= 1
                        continue
                break
            g_num = int(code.split(".")[0])
            g_en, g_vn = GROUPS.get(g_num, ("MARITIME FORMS", "Biểu mẫu hàng hải"))
            fs = FormSummary(
                code=code,
                group_num=g_num,
                group_en=g_en,
                group_vn=g_vn,
                title_en=title_en,
                title_vn=title_vn,
                issuer=issuer,
                start_idx=st,
                end_idx=end,
            )
            self._builtin_forms.append(fs)

    @staticmethod
    def _code_sort_key(fs: FormSummary) -> Tuple[int, int, str]:
        parts = fs.code.split(".")
        try:
            g = int(parts[0])
            num = int(re.sub(r"[^0-9]", "", parts[1])) if len(parts) > 1 else 0
        except Exception:
            g, num = fs.group_num, 999
        return (g, num, fs.code)

    def reload_custom_forms(self) -> None:
        """Load user-added custom LOP forms and sync them into the active form catalog."""
        combined: List[FormSummary] = list(self._builtin_forms)
        custom_dir = get_custom_forms_dir()
        for entry in load_custom_forms_manifest():
            code = str(entry.get("code", "")).strip()
            docx_name = str(entry.get("docx_filename", "")).strip()
            docx_path = str(custom_dir / docx_name) if docx_name else str(get_custom_form_docx_path(code))
            if not code or not os.path.exists(docx_path):
                continue
            g_num = int(entry.get("group_num", 1) or 1)
            g_en, g_vn = GROUPS.get(g_num, ("MARITIME FORMS", "Biểu mẫu hàng hải"))
            fs = FormSummary(
                code=code,
                group_num=g_num,
                group_en=g_en,
                group_vn=g_vn,
                title_en=str(entry.get("title_en", "CUSTOM LETTER OF PROTEST")).strip(),
                title_vn=str(entry.get("title_vn", "Biểu mẫu tùy chỉnh của tàu")).strip(),
                issuer=str(entry.get("issuer", "Master")).strip(),
                start_idx=-1,
                end_idx=-1,
                is_custom=True,
                custom_docx_path=docx_path,
                custom_meta=entry,
            )
            combined.append(fs)

        combined.sort(key=self._code_sort_key)
        self.forms = combined
        self._forms_by_code = {fs.code: fs for fs in self.forms}

    def is_builtin_code(self, code: str) -> bool:
        return any(fs.code == code for fs in self._builtin_forms)

    def suggest_next_code(self, group_num: int) -> str:
        max_n = 0
        for fs in self.forms:
            if fs.group_num == group_num:
                parts = fs.code.split(".")
                if len(parts) >= 2:
                    digits = re.sub(r"[^0-9]", "", parts[1])
                    if digits:
                        max_n = max(max_n, int(digits))
        return f"{group_num}.{max_n + 1:02d}"

    def add_or_update_custom_form(self, spec: Dict[str, Any], old_code: str = "") -> FormSummary:
        """Build standardized DOCX for a new/edited custom LOP form and sync it into the app."""
        code = str(spec.get("code", "")).strip()
        if not code:
            raise ValueError("Form Code is required.")
        if self.is_builtin_code(code):
            raise ValueError(f"Form code '{code}' belongs to a built-in form. Please choose another code.")

        if old_code and old_code != code:
            delete_custom_form_record(old_code)

        docx_path = get_custom_form_docx_path(code)
        build_standardized_form_docx(spec, str(docx_path))

        entry = dict(spec)
        entry["code"] = code
        entry["docx_filename"] = docx_path.name

        manifest = [e for e in load_custom_forms_manifest() if e.get("code") != code]
        manifest.append(entry)
        save_custom_forms_manifest(manifest)

        self.reload_custom_forms()
        return self._forms_by_code[code]

    def remove_custom_form(self, code: str) -> None:
        if self.is_builtin_code(code):
            raise ValueError("Built-in forms cannot be deleted.")
        delete_custom_form_record(code)
        self.reload_custom_forms()

    def get_form(self, code: str) -> FormSummary:
        return self._forms_by_code[code]

    def _get_form_blocks(self, code: str) -> List[Any]:
        fs = self._forms_by_code[code]
        if fs.is_custom and fs.custom_docx_path and os.path.exists(fs.custom_docx_path):
            cdoc = Document(fs.custom_docx_path)
            return [
                copy.deepcopy(el)
                for el in cdoc.element.body
                if el.tag != qn("w:sectPr")
            ]
        return [copy.deepcopy(el) for el in self._body_children[fs.start_idx:fs.end_idx]]

    def export_full_master_with_custom(self, output_path: str) -> str:
        """Export the complete 68-form master DOCX plus any user-added custom forms appended cleanly."""
        custom_forms = [fs for fs in self.forms if fs.is_custom and os.path.exists(fs.custom_docx_path)]
        if not custom_forms:
            import shutil
            shutil.copy2(self.template_path, output_path)
            return output_path

        out_doc = Document(self.template_path)
        body = out_doc.element.body
        sectPr = body.find(qn("w:sectPr"))

        for fs in custom_forms:
            # Page break before each appended custom form
            p_brk = OxmlElement("w:p")
            r_brk = OxmlElement("w:r")
            br = OxmlElement("w:br")
            br.set(qn("w:type"), "page")
            r_brk.append(br)
            p_brk.append(r_brk)
            body.insert(body.index(sectPr), p_brk)

            for blk in self._get_form_blocks(fs.code):
                body.insert(body.index(sectPr), blk)

        out_doc.save(output_path)
        return output_path

    def parse_form_fields(self, code: str) -> Tuple[List[FieldSpec], List[Dict[str, Any]]]:
        """
        Inspect the form's XML slice and return:
        - fields: ordered list of FieldSpec (Letterhead, Header Details, Body & Options, Signatures)
        - data_tables: list of structured editable data tables in the body (if any)
        """
        blocks = self._get_form_blocks(code)
        fields: List[FieldSpec] = []
        data_tables: List[Dict[str, Any]] = []

        # Identify roles of tables inside this form slice:
        # - block 0: Letterhead table
        # - first 1x1 banner table: Form Title (read-only)
        # - first 4-col table with ":" labels: Header Metadata Grid
        # - last table in slice: Signature / Receipt Block
        # - any tables strictly between Metadata Grid and Signature Block: Data Tables
        tbl_indices = [bi for bi, b in enumerate(blocks) if b.tag == qn("w:tbl")]
        letterhead_bi = tbl_indices[0] if len(tbl_indices) >= 1 else -1
        title_bi = tbl_indices[1] if len(tbl_indices) >= 2 else -1
        meta_bi = tbl_indices[2] if len(tbl_indices) >= 3 else -1
        sig_bi = tbl_indices[-1] if len(tbl_indices) >= 4 else -1

        def scan_paragraph(p_el, section: str, block_idx: int, cell_rc: Optional[Tuple[int, int]], para_idx: int, label_prefix: str = ""):
            children = list(p_el)
            # Track non-pPr children in order
            sdt_counter = 0
            run_counter = 0
            blank_counter = 0
            chk_counter = 0

            # Precompute visible text for context labels
            child_texts = [_node_text(ch) for ch in children]

            for ci, ch in enumerate(children):
                if ch.tag == qn("w:sdt"):
                    sdtPr = ch.find(qn("w:sdtPr"))
                    alias_el = sdtPr.find(qn("w:alias")) if sdtPr is not None else None
                    tag_el = sdtPr.find(qn("w:tag")) if sdtPr is not None else None
                    alias = alias_el.get(qn("w:val")) if alias_el is not None else "Option"
                    tag = tag_el.get(qn("w:val")) if tag_el is not None else ""
                    placeholder = _node_text(ch).strip()

                    before_ctx = "".join(child_texts[:ci])
                    after_ctx = "".join(child_texts[ci + 1:])

                    if sdtPr is not None and sdtPr.find(qn("w:date")) is not None:
                        if label_prefix:
                            lbl = label_prefix
                        elif "lat & long" in before_ctx[-30:].lower() or "position" in before_ctx[-30:].lower():
                            lbl = "Date"
                        elif "hrs lt" in before_ctx[-18:].lower() and "utc" in after_ctx[:25].lower():
                            lbl = "Date"
                        elif "lt:" in before_ctx[-10:].lower():
                            lbl = "Tendered Date"
                        elif "utc:" in before_ctx[-10:].lower():
                            lbl = "Tendered Date"
                        else:
                            lbl = _clean_context_label(before_ctx, after_ctx, "Date")
                            lbl_low = lbl.lower()
                            if (
                                "▼" in lbl
                                or "hh:mm" in lbl_low
                                or lbl_low in ("on", "at", "dated", "from", "to", "date")
                                or lbl_low.endswith(" on")
                                or lbl_low.endswith(" from")
                                or lbl_low.endswith(" to")
                                or lbl_low.endswith(" of")
                                or "advised" in lbl_low
                                or "occurred" in lbl_low
                                or "completed" in lbl_low
                                or "operations" in lbl_low
                                or "sailed" in lbl_low
                                or "arrived" in lbl_low
                            ):
                                lbl = "Date"
                        if "utc" in after_ctx[:25].lower() or "utc:" in before_ctx[-15:].lower():
                            if "utc" not in lbl.lower():
                                lbl = f"{lbl} (UTC)"
                        elif "lt" in after_ctx[:25].lower() or "lt:" in before_ctx[-15:].lower():
                            if "lt" not in lbl.lower():
                                lbl = f"{lbl} (LT)"
                        fields.append(FieldSpec(
                            key=f"b{block_idx}_c{cell_rc}_p{para_idx}_sdt{sdt_counter}",
                            section=section,
                            label=lbl,
                            kind="date",
                            default="",
                            block_idx=block_idx,
                            cell_rc=cell_rc,
                            para_idx=para_idx,
                            target_type="sdt",
                            target_index=sdt_counter,
                            placeholder=placeholder,
                        ))
                    elif tag == "Time_Picker":
                        lbl = label_prefix or "Time (HH:MM)"
                        if "utc" in after_ctx[:20].lower() or "utc" in before_ctx[-30:].lower():
                            lbl = f"{lbl} (UTC)" if "utc" not in lbl.lower() else lbl
                        elif "lt" in after_ctx[:20].lower() or "lt:" in before_ctx[-30:].lower():
                            lbl = f"{lbl} (LT)" if "lt" not in lbl.lower() else lbl
                        opts = [li.get(qn("w:displayText")) for li in sdtPr.findall(f".//{qn('w:listItem')}")]
                        fields.append(FieldSpec(
                            key=f"b{block_idx}_c{cell_rc}_p{para_idx}_sdt{sdt_counter}",
                            section=section,
                            label=lbl,
                            kind="time",
                            default="",
                            options=opts,
                            block_idx=block_idx,
                            cell_rc=cell_rc,
                            para_idx=para_idx,
                            target_type="sdt",
                            target_index=sdt_counter,
                            placeholder=placeholder,
                        ))
                    elif sdtPr is not None and sdtPr.find(qn("w:dropDownList")) is not None:
                        opts = [li.get(qn("w:displayText")) for li in sdtPr.findall(f".//{qn('w:listItem')}")]
                        fields.append(FieldSpec(
                            key=f"b{block_idx}_c{cell_rc}_p{para_idx}_sdt{sdt_counter}",
                            section=section,
                            label=label_prefix or alias,
                            kind="dropdown",
                            default=opts[0] if opts else "",
                            options=opts,
                            block_idx=block_idx,
                            cell_rc=cell_rc,
                            para_idx=para_idx,
                            target_type="sdt",
                            target_index=sdt_counter,
                            placeholder=placeholder,
                        ))
                    elif sdtPr is not None and sdtPr.find(qn("w:comboBox")) is not None:
                        opts = [li.get(qn("w:displayText")) for li in sdtPr.findall(f".//{qn('w:listItem')}")]
                        c_lbl = label_prefix or alias
                        c_af = "default_position" if "position" in c_lbl.lower() else ""
                        fields.append(FieldSpec(
                            key=f"b{block_idx}_c{cell_rc}_p{para_idx}_sdt{sdt_counter}",
                            section=section,
                            label=c_lbl,
                            kind="combobox",
                            default=opts[0] if opts else "",
                            options=opts,
                            autofill_key=c_af,
                            block_idx=block_idx,
                            cell_rc=cell_rc,
                            para_idx=para_idx,
                            target_type="sdt",
                            target_index=sdt_counter,
                            placeholder=placeholder,
                        ))
                    sdt_counter += 1

                elif ch.tag == qn("w:r"):
                    r_txt = _node_text(ch)
                    if r_txt.strip() == "[  ]":
                        after_txt = "".join(child_texts[ci + 1:])
                        # Cut at next checkbox or pipe or newline
                        after_clean = re.split(r"\[\s{2}\]|\||$", after_txt)[0].strip()
                        lbl = after_clean[:68] if after_clean else f"Option {chk_counter + 1}"
                        if label_prefix:
                            lbl = f"{label_prefix}: {lbl}"
                        fields.append(FieldSpec(
                            key=f"b{block_idx}_c{cell_rc}_p{para_idx}_chk{run_counter}",
                            section=section,
                            label=lbl,
                            kind="checkbox",
                            default=False,
                            block_idx=block_idx,
                            cell_rc=cell_rc,
                            para_idx=para_idx,
                            target_type="checkbox_run",
                            target_index=run_counter,
                            placeholder="[  ]",
                        ))
                        chk_counter += 1
                    elif BLANK_RE.fullmatch(r_txt.strip()):
                        all_runs = [x for x in children if x.tag == qn("w:r")]
                        if not _is_signature_draw_line(p_el, run_counter, all_runs):
                            before_ctx = "".join(child_texts[:ci])
                            after_ctx = "".join(child_texts[ci + 1:])
                            # For Remarks second blank line inside Receipt box
                            if section == "Signatures & Receipt" and not before_ctx.strip() and not after_ctx.strip():
                                lbl = "Remarks (Line 2)"
                            else:
                                lbl = _clean_context_label(before_ctx, after_ctx, label_prefix or f"Field {blank_counter + 1}")
                                if label_prefix and label_prefix.lower() not in lbl.lower():
                                    lbl = f"{label_prefix} — {lbl}"
                            af_key = _detect_autofill_key(lbl, before_ctx, section)
                            fields.append(FieldSpec(
                                key=f"b{block_idx}_c{cell_rc}_p{para_idx}_blk{run_counter}",
                                section=section,
                                label=lbl,
                                kind="text",
                                default="",
                                autofill_key=af_key,
                                block_idx=block_idx,
                                cell_rc=cell_rc,
                                para_idx=para_idx,
                                target_type="blank_run",
                                target_index=run_counter,
                                placeholder=r_txt,
                            ))
                            blank_counter += 1
                    run_counter += 1

        for bi, b in enumerate(blocks):
            if b.tag == qn("w:tbl"):
                rows = b.findall(qn("w:tr"))
                if bi == letterhead_bi:
                    # Letterhead table (1x1)
                    tc = rows[0].findall(qn("w:tc"))[0]
                    for pi, p_el in enumerate(tc.findall(qn("w:p"))):
                        scan_paragraph(p_el, "Letterhead", bi, (0, 0), pi)
                elif bi == title_bi:
                    continue
                elif bi == meta_bi:
                    # 4-col Header Metadata Grid (Col 0/1 and Col 2/3)
                    for ri, tr in enumerate(rows):
                        tcs = tr.findall(qn("w:tc"))
                        if len(tcs) == 4:
                            for lbl_ci, val_ci in [(0, 1), (2, 3)]:
                                lbl_txt = _node_text(tcs[lbl_ci]).strip().rstrip(":")
                                val_tc = tcs[val_ci]
                                val_txt = _node_text(val_tc).strip()
                                val_ps = val_tc.findall(qn("w:p"))
                                if not val_txt:
                                    af_key = _detect_autofill_key(lbl_txt, "", "Header Details")
                                    fields.append(FieldSpec(
                                        key=f"b{bi}_c({ri}, {val_ci})_empty",
                                        section="Header Details",
                                        label=lbl_txt,
                                        kind="text",
                                        default="",
                                        autofill_key=af_key,
                                        block_idx=bi,
                                        cell_rc=(ri, val_ci),
                                        para_idx=0,
                                        target_type="empty_cell",
                                        target_index=0,
                                    ))
                                else:
                                    for pi, p_el in enumerate(val_ps):
                                        scan_paragraph(p_el, "Header Details", bi, (ri, val_ci), pi, label_prefix=lbl_txt)
                elif bi == sig_bi:
                    # Signature / Receipt block
                    for ri, tr in enumerate(rows):
                        for ci, tc in enumerate(tr.findall(qn("w:tc"))):
                            col_hdr = _node_text(tc.findall(qn("w:p"))[0]).strip() if tc.findall(qn("w:p")) else ""
                            for pi, p_el in enumerate(tc.findall(qn("w:p"))):
                                if pi == 0 and col_hdr.isupper() and "____" not in col_hdr:
                                    continue
                                scan_paragraph(p_el, "Signatures & Receipt", bi, (ri, ci), pi)
                else:
                    # Body Data Table! Extract full table grid for interactive editing
                    headers = [_node_text(tc).strip() for tc in rows[0].findall(qn("w:tc"))]
                    grid_rows = []
                    for ri, tr in enumerate(rows[1:], start=1):
                        r_cells = []
                        for ci, tc in enumerate(tr.findall(qn("w:tc"))):
                            # Preserve line breaks between paragraphs / <w:br/>
                            parts = []
                            for p_el in tc.findall(qn("w:p")):
                                p_buf = []
                                for el in p_el.iter():
                                    if el.tag == qn("w:t") and el.text:
                                        p_buf.append(el.text)
                                    elif el.tag == qn("w:br"):
                                        p_buf.append("\n")
                                parts.append("".join(p_buf))
                            cell_str = "\n".join(parts)
                            r_cells.append(cell_str)
                        grid_rows.append(r_cells)
                    data_tables.append({
                        "key": f"table_b{bi}",
                        "block_idx": bi,
                        "headers": headers,
                        "rows": grid_rows,
                    })
            elif b.tag == qn("w:p"):
                txt = _node_text(b).strip()
                if txt and txt not in ("Dear Sirs,", "Dear Sir,", "Gentlemen,", "To Whom It May Concern,"):
                    scan_paragraph(b, "Body & Options", bi, None, 0)

        return fields, data_tables

    def _apply_edits_to_blocks(
        self,
        code: str,
        field_values: Dict[str, Any],
        table_values: Dict[str, List[List[str]]],
        clean_print_mode: bool = True,
        stamp_image_path: str = "",
    ) -> List[Any]:
        blocks = self._get_form_blocks(code)
        fields, data_tables = self.parse_form_fields(code)

        # Group field edits by (block_idx, cell_rc, para_idx)
        by_para: Dict[Tuple[int, Optional[Tuple[int, int]], int], List[FieldSpec]] = {}
        empty_cells: List[FieldSpec] = []
        for fs in fields:
            if fs.target_type == "empty_cell":
                empty_cells.append(fs)
            else:
                by_para.setdefault((fs.block_idx, fs.cell_rc, fs.para_idx), []).append(fs)

        def get_tc(block_idx: int, rc: Tuple[int, int]):
            tr = blocks[block_idx].findall(qn("w:tr"))[rc[0]]
            return tr.findall(qn("w:tc"))[rc[1]]

        def get_para(block_idx: int, rc: Optional[Tuple[int, int]], para_idx: int):
            if rc is None:
                return blocks[block_idx]
            tc = get_tc(block_idx, rc)
            return tc.findall(qn("w:p"))[para_idx]

        # 1. Fill empty Header Metadata cells
        for fs in empty_cells:
            val = str(field_values.get(fs.key, "") or "").strip()
            if not val:
                continue
            p_el = get_para(fs.block_idx, fs.cell_rc, fs.para_idx)
            r = OxmlElement("w:r")
            rPr = parse_xml(f'<w:rPr {nsdecls("w")}><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:color w:val="1E293B"/><w:sz w:val="16"/></w:rPr>')
            r.append(rPr)
            t = OxmlElement("w:t")
            t.text = val
            r.append(t)
            p_el.append(r)

        # 2. Apply edits inside paragraphs (runs & SDTs)
        for (bi, rc, pi), spec_list in by_para.items():
            p_el = get_para(bi, rc, pi)
            sdts = [ch for ch in p_el if ch.tag == qn("w:sdt")]
            runs = [ch for ch in p_el if ch.tag == qn("w:r")]

            # First handle run edits (checkboxes and blank runs)
            for fs in spec_list:
                if fs.target_type == "checkbox_run":
                    checked = bool(field_values.get(fs.key, False))
                    r_el = runs[fs.target_index]
                    t_el = r_el.find(qn("w:t"))
                    if t_el is not None:
                        t_el.text = "[X]" if checked else "[  ]"
                elif fs.target_type == "blank_run":
                    val = str(field_values.get(fs.key, "") or "").strip()
                    if val:
                        r_el = runs[fs.target_index]
                        # Prevent duplicate "M/V MV ..." or "M/T MT ..." when user types vessel prefix
                        prev_txt = "".join(_node_text(x) for x in runs[:fs.target_index]).strip()
                        if re.search(r"M/[VT]$", prev_txt, re.IGNORECASE):
                            val = re.sub(r"^(M/[VT]|M[VT])\.?\s+", "", val, flags=re.IGNORECASE).strip()
                        t_el = r_el.find(qn("w:t"))
                        if t_el is not None:
                            t_el.text = val
                        # Switch color from subtle gray placeholder to crisp dark charcoal
                        rPr = r_el.find(qn("w:rPr"))
                        if rPr is not None:
                            col = rPr.find(qn("w:color"))
                            if col is not None:
                                col.set(qn("w:val"), "1E293B")

            # Next handle SDT edits
            for fs in spec_list:
                if fs.target_type != "sdt":
                    continue
                sdt_el = sdts[fs.target_index]
                val = str(field_values.get(fs.key, "") or "").strip()
                if not val:
                    continue

                sdtPr = sdt_el.find(qn("w:sdtPr"))
                sdtContent = sdt_el.find(qn("w:sdtContent"))
                clean_rPr = sdtPr.find(qn("w:rPr")) if sdtPr is not None else None

                if clean_print_mode:
                    # Replace the entire <w:sdt> node with a crisp plain <w:r> matching surrounding text!
                    new_r = OxmlElement("w:r")
                    if clean_rPr is not None:
                        new_r.append(copy.deepcopy(clean_rPr))
                    else:
                        new_r.append(parse_xml(f'<w:rPr {nsdecls("w")}><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:color w:val="1E293B"/><w:sz w:val="18"/></w:rPr>'))
                    new_t = OxmlElement("w:t")
                    new_t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    new_t.text = val
                    new_r.append(new_t)
                    p_el.replace(sdt_el, new_r)
                else:
                    # Keep Word Content Control interactive, remove placeholder flag & box styling
                    if sdtPr is not None:
                        plc = sdtPr.find(qn("w:showingPlcHdr"))
                        if plc is not None:
                            sdtPr.remove(plc)
                    if sdtContent is not None:
                        for ch in list(sdtContent):
                            sdtContent.remove(ch)
                        new_r = OxmlElement("w:r")
                        if clean_rPr is not None:
                            new_r.append(copy.deepcopy(clean_rPr))
                        new_t = OxmlElement("w:t")
                        new_t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        new_t.text = val
                        new_r.append(new_t)
                        sdtContent.append(new_r)

        # 3. Apply Data Table cell edits
        for dt_spec in data_tables:
            t_key = dt_spec["key"]
            if t_key not in table_values:
                continue
            new_grid = table_values[t_key]
            orig_grid = dt_spec["rows"]
            tbl_el = blocks[dt_spec["block_idx"]]
            trs = tbl_el.findall(qn("w:tr"))[1:]  # skip header row
            for ri, tr in enumerate(trs):
                if ri >= len(new_grid):
                    break
                tcs = tr.findall(qn("w:tc"))
                for ci, tc in enumerate(tcs):
                    if ci >= len(new_grid[ri]):
                        break
                    new_val = str(new_grid[ri][ci])
                    orig_val = orig_grid[ri][ci] if (ri < len(orig_grid) and ci < len(orig_grid[ri])) else ""
                    if new_val == orig_val:
                        continue
                    # Preserve paragraph alignment & font size, update text cleanly
                    ps = tc.findall(qn("w:p"))
                    p0 = ps[0]
                    pPr = copy.deepcopy(p0.find(qn("w:pPr"))) if p0.find(qn("w:pPr")) is not None else None
                    # Remove all existing paragraphs in cell
                    for old_p in ps:
                        tc.remove(old_p)
                    for line_idx, line in enumerate(new_val.split("\n")):
                        np = OxmlElement("w:p")
                        if pPr is not None:
                            np.append(copy.deepcopy(pPr))
                        nr = OxmlElement("w:r")
                        is_bold = line.startswith("**") and line.endswith("**")
                        clean_line = line[2:-2] if is_bold else line
                        b_xml = "<w:b/>" if is_bold else ""
                        col_hex = "1B365D" if clean_line.strip() in ("[  ]", "[X]") else "1E293B"
                        nr.append(parse_xml(f'<w:rPr {nsdecls("w")}><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>{b_xml}<w:color w:val="{col_hex}"/><w:sz w:val="16"/></w:rPr>'))
                        nt = OxmlElement("w:t")
                        nt.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        nt.text = clean_line
                        nr.append(nt)
                        np.append(nr)
                        tc.append(np)

        return blocks

    def render_plain_preview(
        self,
        code: str,
        field_values: Dict[str, Any],
        table_values: Dict[str, List[List[str]]],
    ) -> str:
        """Render a clean text preview of the filled form."""
        blocks = self._apply_edits_to_blocks(code, field_values, table_values, clean_print_mode=True)
        out: List[str] = []
        for b in blocks:
            if b.tag == qn("w:p"):
                txt = _node_text(b).strip()
                if txt:
                    out.append(txt)
            elif b.tag == qn("w:tbl"):
                rows = b.findall(qn("w:tr"))
                for tr in rows:
                    cells = []
                    for tc in tr.findall(qn("w:tc")):
                        lines = []
                        for p in tc.findall(qn("w:p")):
                            pt = _node_text(p).strip()
                            if pt:
                                lines.append(pt)
                        cells.append(" / ".join(lines))
                    out.append("  |  ".join(cells))
                out.append("")
        return "\n\n".join(x for x in out if x is not None)

    def export_docx(
        self,
        code: str,
        output_path: str,
        field_values: Dict[str, Any],
        table_values: Dict[str, List[List[str]]],
        clean_print_mode: bool = True,
        stamp_image_path: str = "",
    ) -> str:
        """Export the single filled form as an exact 1-page A4 Word (.docx) document."""
        blocks = self._apply_edits_to_blocks(
            code,
            field_values,
            table_values,
            clean_print_mode=clean_print_mode,
            stamp_image_path=stamp_image_path,
        )

        out_doc = Document()
        for sec in out_doc.sections:
            sec.page_width = Mm(210)
            sec.page_height = Mm(297)
            sec.top_margin = Mm(13)
            sec.bottom_margin = Mm(13)
            sec.left_margin = Mm(16)
            sec.right_margin = Mm(16)

        normal = out_doc.styles["Normal"]
        normal.font.name = "Arial"
        normal.font.size = Pt(9.0)
        normal.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

        body = out_doc.element.body
        sectPr = body.find(qn("w:sectPr"))
        # Remove default initial empty paragraph
        for child in list(body):
            if child is not sectPr:
                body.remove(child)

        for b in blocks:
            body.insert(body.index(sectPr), b)

        # Optional: embed Ship's Stamp PNG inside Master's signature cell if provided
        if stamp_image_path and os.path.exists(stamp_image_path) and len(out_doc.tables) >= 4:
            sig_tbl = out_doc.tables[-1]
            for row in sig_tbl.rows:
                for cell in row.cells:
                    if "Ship's Stamp" in cell.text and "RECEIPT ACKNOWLEDGED" not in cell.text and "NOR RECEIVED" not in cell.text:
                        p_img = cell.add_paragraph()
                        p_img.paragraph_format.space_before = Pt(2)
                        p_img.paragraph_format.space_after = Pt(0)
                        run_img = p_img.add_run()
                        try:
                            run_img.add_picture(stamp_image_path, width=Mm(26))
                        except Exception:
                            pass
                        break

        out_doc.save(output_path)
        return output_path
