import json
import os
import shutil
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.oxml.ns import qn

from maritime_lop_studio.core.storage import (
    get_updated_master_path,
    has_updated_master,
    load_external_imo_rules,
    load_imo_update_log,
    reset_master_template_to_bundled,
    save_external_imo_rules,
    save_imo_update_log,
)


# Verified IMO Convention & Code Amendments (current through 2026-2028)
BUILTIN_IMO_RULES: List[Dict[str, Any]] = [
    {
        "id": "IMO-IMSBC-08-25",
        "convention": "IMSBC Code (SOLAS Ch. VI)",
        "resolution": "MSC.575(110) — Amdt. 08-25",
        "effective_date": "01/Jan/27 (Voluntary 01/Jan/26)",
        "affected_forms": ["1.07", "2.01", "2.03", "3.01", "4.03"],
        "summary": (
            "Updates IMSBC Code citations to Amendment 08-25 (Res. MSC.575(110), succeeding 07-23 MSC.539(107)): "
            "12 new bulk cargo schedules, revised Group A/B criteria, stricter cargo declaration & self-heating limits."
        ),
        "replacements": [
            {
                "forms": ["1.07"],
                "old": "SOLAS Chapter VI, Reg. 2 and IMSBC Code Sections 4.2 & 4.3:",
                "new": "SOLAS Chapter VI, Reg. 2 and IMSBC Code (as amended by Res. MSC.575(110), Amdt. 08-25) Sections 4.2 & 4.3:",
            },
            {
                "forms": ["2.01"],
                "old": "Can Test conducted per IMSBC Code Section 8",
                "new": "Can Test conducted per IMSBC Code (Amdt. 08-25, Res. MSC.575(110)) Section 8",
            },
            {
                "forms": ["2.03"],
                "old": "(exceeding safe IMSBC Code limit)",
                "new": "(exceeding safe IMSBC Code Amdt. 08-25 / MSC.575(110) limit)",
            },
            {
                "forms": ["3.01"],
                "old": "SOLAS Chapter VI, IMSBC Code Section 5, and good seamanship",
                "new": "SOLAS Chapter VI, IMSBC Code (Amdt. 08-25, Res. MSC.575(110)) Section 5, and good seamanship",
            },
            {
                "forms": ["4.03"],
                "old": "IMSBC Code Precautions Implemented:",
                "new": "IMSBC Code (Amdt. 08-25, Res. MSC.575(110)) Precautions Implemented:",
            },
        ],
    },
    {
        "id": "IMO-SOLAS-LIFT-2026",
        "convention": "SOLAS Ch. II-1 Reg. 3-13",
        "resolution": "MSC.532(107) & MSC.1/Circ.1663",
        "effective_date": "01/Jan/26 (Mandatory)",
        "affected_forms": ["1.09"],
        "summary": (
            "New mandatory SOLAS Reg. II-1/3-13 for onboard lifting appliances & loose gear: "
            "cites SOLAS Reg. II-1/3-13, MSC.1/Circ.1663 SWL marking, Register of Lifting Appliances, and inoperative gear rules."
        ),
        "replacements": [
            {
                "forms": ["1.09"],
                "old": "the following mandatory requirements for safe operation of M/V",
                "new": "the following mandatory requirements (pursuant to SOLAS Reg. II-1/3-13, Res. MSC.532(107) & MSC.1/Circ.1663) for safe operation of M/V",
            },
        ],
    },
    {
        "id": "IMO-GRAIN-2026",
        "convention": "International Grain Code",
        "resolution": "MSC.552(108)",
        "effective_date": "01/Jan/26 (Mandatory)",
        "affected_forms": ["3.01"],
        "summary": (
            "Amendments to the International Code for the Safe Carriage of Grain in Bulk (Res. MSC.552(108), "
            "new class of specially suitable partially filled compartments) effective 1 January 2026."
        ),
        "replacements": [
            {
                "forms": ["3.01"],
                "old": "to prevent cargo shifting at sea.",
                "new": "and the International Grain Code (as amended by Res. MSC.552(108), where applicable) to prevent cargo shifting at sea.",
            },
        ],
        "recommended_blueprint": "grain_stability_trimming",
    },
    {
        "id": "IMO-MARPOL-VI-ECA-2026",
        "convention": "MARPOL Annex VI (ECAs)",
        "resolution": "MEPC.361(79) & MEPC.392(82)",
        "effective_date": "01/May/25 – 01/Mar/27",
        "affected_forms": ["5.06"],
        "summary": (
            "Updates MARPOL Annex VI 0.10% SOx ECA checklist to reflect Mediterranean Sea SOx ECA (eff. 1 May 2025, MEPC.361(79)) "
            "and Canadian Arctic & Norwegian Sea NOx/SOx ECAs (MEPC.392(82), NOx 1 Mar 2026 / SOx 1 Mar 2027)."
        ),
        "replacements": [
            {
                "forms": ["5.06"],
                "old": "0.10% ECA)",
                "new": "0.10% ECA — incl. Med Sea / Canadian Arctic / Norwegian Sea)",
            },
        ],
    },
    {
        "id": "IMO-ISO8217-2024-BDN",
        "convention": "MARPOL Annex VI Reg. 18 & ISO 8217",
        "resolution": "ISO 8217:2024 & MEPC.182(59)",
        "effective_date": "2024 / Active 2026",
        "affected_forms": ["5.01", "5.06", "5.07"],
        "summary": (
            "Upgrades fuel oil specification references from generic ISO 8217 to ISO 8217:2024 (covering VLSFO, "
            "bio-blends/FAME, and flashpoint <60°C SOLAS II-2/4 compliance) and aligns BDN/sampling citations."
        ),
        "replacements": [
            {
                "forms": ["5.01"],
                "old": "ISO 8217 Grade / Max S%",
                "new": "ISO 8217:2024 Grade / Max S%",
            },
            {
                "forms": ["5.06"],
                "old": "does not conform to ordered ISO 8217 grade",
                "new": "does not conform to ordered ISO 8217:2024 grade / SOLAS II-2 Reg. 4",
            },
            {
                "forms": ["5.06"],
                "old": "Accredited ISO 8217 Lab Results)",
                "new": "Accredited ISO 8217:2024 Lab Results)",
            },
            {
                "forms": ["5.07"],
                "old": "MARPOL Annex VI Reg. 18.8.1 and IMO Resolution MEPC.182(59) sampling guidelines:",
                "new": "MARPOL Annex VI Reg. 18.8.1, ISO 8217:2024, and IMO Resolution MEPC.182(59) sampling guidelines:",
            },
        ],
    },
    {
        "id": "IMO-SOLAS-PILOT-V23",
        "convention": "SOLAS Ch. V Reg. 23",
        "resolution": "MSC.572(110) & MSC.576(110)",
        "effective_date": "Adopted Jun 2025 / Eff. 01/Jan/28",
        "affected_forms": ["1.02"],
        "summary": (
            "Revised SOLAS Reg. V/23 and new mandatory performance standards (Res. MSC.576(110) & MSC.1/Circ.1428/Rev.1, "
            "replacing A.1045(27)). Also offers 1-click generation of a dedicated Pilot Transfer / Pilot Boat LOP form."
        ),
        "replacements": [
            {
                "forms": ["1.02"],
                "old": "Non-availability or delay of Pilot and/or Harbour Tugs",
                "new": "Non-availability, delay, or unsafe pilot transfer/boat of Pilot and/or Harbour Tugs (SOLAS V/23)",
            },
        ],
        "recommended_blueprint": "pilot_transfer_defect",
    },
    {
        "id": "IMO-BLU-SOLAS-XII",
        "convention": "SOLAS Ch. VI/7, Ch. XII & BLU Code",
        "resolution": "Res. A.862(20), as amended",
        "effective_date": "Mandatory (Active)",
        "affected_forms": ["2.06", "2.07"],
        "summary": (
            "Explicitly aligns Loading/Discharging Plan & Hull Stress protests with IMO BLU Code (Res. A.862(20), as amended) "
            "and SOLAS Reg. VI/7 & Chapter XII."
        ),
        "replacements": [
            {
                "forms": ["2.06"],
                "old": "(SOLAS Reg. VI/7 & BLU Code)",
                "new": "(SOLAS Reg. VI/7 & IMO BLU Code, Res. A.862(20) as amended)",
            },
            {
                "forms": ["2.07"],
                "old": "pursuant to SOLAS Reg. VI/7 and the BLU Code:",
                "new": "pursuant to SOLAS Reg. VI/7 and the IMO BLU Code (Res. A.862(20), as amended):",
            },
        ],
    },
    {
        "id": "IMO-ISM-OVER-AUTH",
        "convention": "ISM Code & SOLAS Ch. V",
        "resolution": "ISM Code Sec. 5.2 & SOLAS Reg. V/34-1",
        "effective_date": "Mandatory (Active)",
        "affected_forms": ["1.04", "2.14"],
        "summary": (
            "Strengthens Unsafe Berth (1.04) and Shipboard Safety Breach (2.14) protests by explicitly citing "
            "ISM Code Section 5.2 & SOLAS Regulation V/34-1 (Master's overriding authority for safety)."
        ),
        "replacements": [
            {
                "forms": ["1.04"],
                "old": "Master's overriding authority for safety under the ISM Code,",
                "new": "Master's overriding authority for safety under ISM Code Section 5.2 and SOLAS Reg. V/34-1,",
            },
            {
                "forms": ["2.14"],
                "old": "Under the ISM Code and Master's overriding authority for safety,",
                "new": "Under ISM Code Section 5.2, SOLAS Reg. V/34-1, and the Master's overriding authority for safety,",
            },
        ],
    },
    {
        "id": "IMO-MARPOL-VI-CII-SEEMP",
        "convention": "MARPOL Annex VI Reg. 26–28 (CII/SEEMP)",
        "resolution": "MEPC.400(83) & MEPC.401(83)",
        "effective_date": "2025 / Active 2026",
        "affected_forms": ["4.05"],
        "summary": (
            "Updates Voyage Delay / Speed Claim Protection (4.05) to reference MARPOL Annex VI Reg. 26–28 "
            "CII / EEXI / SEEMP compliance (MEPC.400(83) & MEPC.401(83))."
        ),
        "replacements": [
            {
                "forms": ["4.05"],
                "old": "Charterers' slow-steaming, drifting, waiting, or amended voyage orders",
                "new": "Charterers' slow-steaming, CII/EEXI compliance (MARPOL Annex VI Reg. 26–28), drifting, waiting, or amended voyage orders",
            },
        ],
        "recommended_blueprint": "cii_eexi_speed_dispute",
    },
]


def get_all_imo_rules() -> List[Dict[str, Any]]:
    """Return built-in verified IMO rules merged with any user-imported external IMO rules."""
    merged: Dict[str, Dict[str, Any]] = {r["id"]: dict(r) for r in BUILTIN_IMO_RULES}
    for ext in load_external_imo_rules():
        rid = str(ext.get("id", "")).strip()
        if rid:
            merged[rid] = dict(ext)
    return list(merged.values())


def _get_form_plain_text(engine, code: str) -> str:
    if code not in engine._forms_by_code:
        return ""
    blocks = engine._get_form_blocks(code)
    parts = []
    for b in blocks:
        parts.append("".join(t.text or "" for t in b.findall(f".//{qn('w:t')}")))
    return "\n".join(parts)


def audit_forms_against_imo_rules(engine, rules: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """
    Scan all active forms in `engine` against each IMO rule and return live status rows.
    """
    all_rules = rules if rules is not None else get_all_imo_rules()
    results: List[Dict[str, Any]] = []

    for rule in all_rules:
        reps = rule.get("replacements") or []
        pending_forms: List[str] = []
        up_to_date_forms: List[str] = []

        for rep in reps:
            old_s = str(rep.get("old", ""))
            new_s = str(rep.get("new", ""))
            for code in rep.get("forms", []):
                if code not in engine._forms_by_code:
                    continue
                txt = _get_form_plain_text(engine, code)
                if new_s and new_s in txt:
                    if code not in up_to_date_forms:
                        up_to_date_forms.append(code)
                elif old_s and old_s in txt:
                    if code not in pending_forms:
                        pending_forms.append(code)

        # Also check custom forms for global string upgrades (e.g. generic ISO 8217 -> ISO 8217:2024)
        for fs in engine.forms:
            if not fs.is_custom:
                continue
            txt = _get_form_plain_text(engine, fs.code)
            for rep in reps:
                old_s = str(rep.get("old", ""))
                new_s = str(rep.get("new", ""))
                if old_s and old_s in txt and new_s not in txt:
                    if fs.code not in pending_forms:
                        pending_forms.append(fs.code)

        if pending_forms:
            status = "Needs Update"
        elif up_to_date_forms:
            status = "Up to Date"
        else:
            status = "No Match"

        results.append({
            "id": rule["id"],
            "convention": rule.get("convention", ""),
            "resolution": rule.get("resolution", ""),
            "effective_date": rule.get("effective_date", ""),
            "affected_forms": list(rule.get("affected_forms", [])),
            "pending_forms": pending_forms,
            "up_to_date_forms": up_to_date_forms,
            "status": status,
            "summary": rule.get("summary", ""),
            "recommended_blueprint": rule.get("recommended_blueprint", ""),
            "rule": rule,
        })

    return results


def _replace_text_in_paragraph_xml(p_el, old_str: str, new_str: str) -> bool:
    """
    Replace `old_str` with `new_str` inside a <w:p> element while preserving every <w:sdt>,
    formatting run property (<w:rPr>), and layout untouched.
    """
    if not old_str or old_str == new_str:
        return False

    # Fast path: single <w:r>/<w:t> directly contains old_str
    for ch in p_el:
        if ch.tag == qn("w:r"):
            for sub in ch:
                if sub.tag == qn("w:t") and sub.text and old_str in sub.text:
                    sub.text = sub.text.replace(old_str, new_str)
                    if sub.text.startswith(" ") or sub.text.endswith(" ") or "  " in sub.text:
                        sub.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    return True

    # Cross-run path: contiguous non-SDT <w:r>/<w:t> segments
    seg: List[Any] = []

    def try_flush_seg() -> bool:
        if not seg:
            return False
        joined = "".join(t.text or "" for t in seg)
        pos = joined.find(old_str)
        if pos < 0:
            return False
        end_pos = pos + len(old_str)

        # Map character positions back to <w:t> nodes
        cur = 0
        for t_node in seg:
            txt = t_node.text or ""
            t_start = cur
            t_end = cur + len(txt)
            cur = t_end

            if t_end <= pos or t_start >= end_pos:
                continue
            local_s = max(0, pos - t_start)
            local_e = min(len(txt), end_pos - t_start)
            if t_start <= pos:
                # Put entire replacement in the first overlapping run
                t_node.text = txt[:local_s] + new_str + txt[local_e:]
            else:
                # Strip overlapped suffix/prefix in subsequent runs
                t_node.text = txt[:local_s] + txt[local_e:]
            if t_node.text.startswith(" ") or t_node.text.endswith(" ") or "  " in t_node.text:
                t_node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return True

    for ch in p_el:
        if ch.tag == qn("w:r"):
            for sub in ch:
                if sub.tag == qn("w:t"):
                    seg.append(sub)
                elif sub.tag == qn("w:br"):
                    if try_flush_seg():
                        return True
                    seg = []
        else:
            if try_flush_seg():
                return True
            seg = []
    if try_flush_seg():
        return True
    return False


def _apply_replacement_to_elements(elements: List[Any], old_str: str, new_str: str) -> int:
    hits = 0
    for el in elements:
        if el.tag == qn("w:p"):
            if _replace_text_in_paragraph_xml(el, old_str, new_str):
                hits += 1
        elif el.tag == qn("w:tbl"):
            for p_el in el.findall(f".//{qn('w:p')}"):
                if _replace_text_in_paragraph_xml(p_el, old_str, new_str):
                    hits += 1
    return hits


def apply_imo_updates(engine, rule_ids: List[str]) -> Dict[str, Any]:
    """
    Apply selected IMO regulatory amendments to all affected built-in forms (stored safely in
    writable `%APPDATA%\\MaritimeLOPManager\\master_library_updated.docx`) and any matching custom forms.
    """
    all_rules = {r["id"]: r for r in get_all_imo_rules()}
    selected = [all_rules[rid] for rid in rule_ids if rid in all_rules]
    if not selected:
        return {"rules_applied": 0, "forms_updated": [], "replacements_made": 0}

    # Prepare writable master copy if not created yet
    target_master = get_updated_master_path()
    if not has_updated_master():
        shutil.copy2(engine.bundled_template_path, target_master)

    mdoc = Document(str(target_master))
    m_body = list(mdoc.element.body)

    # Map built-in form code -> [start, end) slice in mdoc
    builtin_slices: Dict[str, Tuple[int, int]] = {
        fs.code: (fs.start_idx, fs.end_idx) for fs in engine._builtin_forms
    }

    forms_touched = set()
    total_hits = 0
    rules_applied_ids = []

    for rule in selected:
        rule_hits = 0
        for rep in rule.get("replacements") or []:
            old_s = str(rep.get("old", ""))
            new_s = str(rep.get("new", ""))
            if not old_s or not new_s:
                continue

            # 1. Update target built-in forms inside writable master
            for code in rep.get("forms", []):
                if code in builtin_slices:
                    st, en = builtin_slices[code]
                    slice_els = m_body[st:en]
                    # Skip if already updated
                    slice_txt = "".join("".join(t.text or "" for t in el.findall(f".//{qn('w:t')}")) for el in slice_els)
                    if new_s in slice_txt:
                        continue
                    h = _apply_replacement_to_elements(slice_els, old_s, new_s)
                    if h:
                        forms_touched.add(code)
                        rule_hits += h

            # 2. Update any custom forms matching old_s
            for fs in engine.forms:
                if not fs.is_custom or not os.path.exists(fs.custom_docx_path):
                    continue
                cdoc = Document(fs.custom_docx_path)
                c_els = [el for el in cdoc.element.body if el.tag != qn("w:sectPr")]
                c_txt = "".join("".join(t.text or "" for t in el.findall(f".//{qn('w:t')}")) for el in c_els)
                if new_s in c_txt:
                    continue
                h = _apply_replacement_to_elements(c_els, old_s, new_s)
                if h:
                    cdoc.save(fs.custom_docx_path)
                    forms_touched.add(fs.code)
                    rule_hits += h

        if rule_hits > 0:
            total_hits += rule_hits
            rules_applied_ids.append(rule["id"])

    if total_hits > 0:
        mdoc.save(str(target_master))
        engine.reload_all()

    now_str = datetime.now().strftime("%d/%b/%y %H:%M")
    log_data = load_imo_update_log()
    applied_map = log_data.setdefault("applied_rules", {})
    for rid in rules_applied_ids:
        applied_map[rid] = now_str
    log_data["last_updated"] = now_str
    log_data["last_checked"] = now_str
    save_imo_update_log(log_data)

    return {
        "rules_applied": len(rules_applied_ids),
        "forms_updated": sorted(forms_touched),
        "replacements_made": total_hits,
    }


def rollback_imo_master_updates(engine) -> bool:
    """Restore original bundled 68-form master library and reload engine."""
    removed = reset_master_template_to_bundled()
    log_data = load_imo_update_log()
    log_data["applied_rules"] = {}
    log_data["last_updated"] = "Restored original bundled library"
    save_imo_update_log(log_data)
    engine.reload_all()
    return removed


def import_imo_rules_pack_json(raw_json_text: str) -> int:
    """Validate and save an external IMO Rules Pack (.json) for future 2027/2028+ amendments."""
    parsed = json.loads(raw_json_text)
    if isinstance(parsed, dict) and isinstance(parsed.get("rules"), list):
        items = parsed["rules"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise ValueError("Invalid IMO Rules Pack JSON format. Expected a list of rules or {\"rules\": [...]}.")

    valid = []
    for r in items:
        if not isinstance(r, dict) or not r.get("id") or not r.get("replacements"):
            continue
        valid.append(r)

    if not valid:
        raise ValueError("No valid IMO rule entries found in the JSON pack.")

    existing = {r["id"]: r for r in load_external_imo_rules()}
    for r in valid:
        existing[r["id"]] = r
    save_external_imo_rules(list(existing.values()))
    return len(valid)


def fetch_imo_rules_pack_from_url(url: str, timeout: int = 12) -> int:
    """Download a JSON IMO Rules Pack over HTTPS (e.g. GitHub raw URL) when online."""
    u = (url or "").strip()
    if not (u.startswith("https://") or u.startswith("http://")):
        raise ValueError("Please enter a valid http:// or https:// URL to an IMO Rules Pack (.json).")
    req = urllib.request.Request(u, headers={"User-Agent": "MaritimeLOPManager/2.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return import_imo_rules_pack_json(raw)
