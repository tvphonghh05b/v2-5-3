import hashlib
import json
import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.rag_kb import LocalKnowledgeBase, chunk_segments
from core.storage import APP_VERSION, get_data_dir


BUILTIN_MARITIME_QA_RULES: List[Tuple[str, str, str]] = [
    (
        "Có nên ghi tiêu đề 'WITHOUT PREJUDICE' đứng độc lập trên đầu Letter of Protest (LOP) không?",
        "KHÔNG. Theo Luật Anh (English Law), nhãn 'WITHOUT PREJUDICE' đứng độc lập dành cho đàm phán hòa giải bảo mật và có thể khiến LOP không được tòa án/trọng tài chấp nhận làm chứng cứ đương thời. Thay vào đó luôn dùng điều khoản bảo lưu quyền lợi chuẩn ở cuối thư: 'All rights of the Vessel, Master, Owners, and Principals under the governing Charter Party and applicable law are expressly reserved, including the right to extend this protest at a time and place convenient.'",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Cách ký nhận Letter of Protest do bên thứ ba (Giám định viên, Cảng, Chủ hàng) đưa cho Thuyền trưởng?",
        "Luôn ghi rõ bên dưới chữ ký của Tàu: 'For Receipt Only — Contents & Liability Not Admitted — All Owners' Rights Expressly Reserved' kèm ngày giờ nhận để xác nhận đã tiếp nhận văn bản mà không thừa nhận nội dung hay lỗi.",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Khi công nhân bờ dùng cẩu tàu bất cẩn làm hỏng cáp cẩu (crane wire), cần lập LOP theo quy chuẩn nào và đòi bồi thường những gì?",
        "Lập LOP dẫn chiếu Notice Regarding Safe Operation of Ship's Cranes đã ký trước khi làm hàng, SOLAS Reg. II-1/3-13 và IMO MSC.1/Circ.1663; dừng ngay cẩu bị hư hỏng vì lý do an toàn; mời đại diện/giám định viên tham dự giám định chung trước khi tàu rời cảng; bảo lưu yêu cầu Stevedores/Terminal/Charterers bồi thường toàn bộ chi phí cáp dự phòng, kỹ thuật viên/sửa chữa, phí đăng kiểm Class, thời gian ngừng cẩu (downtime), laytime/off-hire và detention.",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Quy định chứng thư TML và Độ ẩm (Moisture Content) cho hàng rời nhóm A theo IMSBC Code mới nhất?",
        "Theo SOLAS Ch. VI Reg. 2 và IMSBC Code (Amdt. 08-25, Res. MSC.575(110)) Sec. 4.2–4.3 & Sec. 8: Chứng thư TML phải được cấp trong vòng 6 tháng trước khi xếp hàng; Chứng thư Độ ẩm (MC) phải lấy mẫu & thử nghiệm trong vòng 7 ngày trước khi xếp (và phải thử lại nếu gặp mưa lớn). Nếu Can Test có nước tự do/bùn lỏng, Thuyền trưởng có quyền dừng xếp ngay để tránh hóa lỏng (liquefaction).",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Ngưỡng dung sai Draft Survey chuẩn P&I là bao nhiêu và xử lý khi chênh lệch vượt ngưỡng?",
        "Dung sai thương mại thông thường của Draft Survey là 0.5%. Nếu chênh lệch giữa số liệu Draft Survey của tàu và cân bờ / B/L vượt quá 0.5%, phải lập Letter of Protest (Form 3.03 / 3.04 / 3.05), kiểm tra lại mớn nước/tỷ trọng/dằn và liên hệ ngay Chủ tàu (Owners) cùng Hội P&I trước khi ký phát hành Vận đơn (B/L).",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Quy chuẩn nhiên liệu tàu biển ISO 8217:2024 và MARPOL Annex VI mới nhất cần lưu ý khi Bunkering?",
        "Giới hạn lưu huỳnh toàn cầu là 0.50% m/m và 0.10% m/m trong vùng ECA (bao gồm Địa Trung Hải từ 01/05/2025 theo MEPC.361(79), và vùng Bắc Cực Canada / Biển Na Uy theo MEPC.392(82)). Điểm chớp cháy (Flashpoint) theo SOLAS II-2 Reg. 4 bắt buộc >= 60°C. Lấy mẫu dầu đại diện bắt buộc bằng phương pháp nhỏ giọt liên tục (continuous drip sampling) tại manifold tàu theo MARPOL Annex VI Reg. 18.8.1 & MEPC.182(59).",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Quy chuẩn mới về Thang hoa tiêu (Pilot Transfer) theo SOLAS V/23?",
        "Theo sửa đổi SOLAS Reg. V/23 và Nghị quyết IMO MSC.572(110), MSC.576(110) & MSC.1/Circ.1428/Rev.1, tàu phải bảo đảm bố trí thang hoa tiêu, dây vịn (manropes), chứng chỉ thang và chiếu sáng đúng chuẩn. Nếu tàu hoa tiêu tiếp cận mất an toàn hoặc đâm va làm hỏng thang hoa tiêu, lập ngay LOP lưu giữ ảnh chụp, VDR và nhật ký boong.",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
    (
        "Quy chuẩn san gạt & ổn định hàng hạt rời theo Bộ luật Hàng hạt Quốc tế mới nhất?",
        "Theo SOLAS Ch. VI Part C và International Grain Code sửa đổi bởi Nghị quyết IMO MSC.552(108) (hiệu lực 01/01/2026), mọi khoang đầy (filled) phải san gạt sát vách/góc, khoang vơi (partially filled) phải san phẳng hoặc chằng/phủ bao (saucering/overstowing/strapping) để bảo đảm góc nghiêng do xô lệch <= 12°, diện tích ổn định động dư và GM0 đạt chuẩn.",
        "Hỏi - Đáp chuẩn (Q&A)",
    ),
]


def _sync_meta_path() -> str:
    return str(get_data_dir() / "ai_data_sync_state.json")


def _load_sync_meta() -> Dict[str, Any]:
    fp = _sync_meta_path()
    if os.path.exists(fp):
        try:
            d = json.loads(open(fp, "r", encoding="utf-8").read())
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {"version": "", "hashes": {}, "last_synced_at": ""}


def _save_sync_meta(meta: Dict[str, Any]) -> None:
    fp = _sync_meta_path()
    try:
        tmp = fp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False)
        os.replace(tmp, fp)
    except Exception:
        pass


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def _upsert_system_doc(
    kb: LocalKnowledgeBase,
    meta_hashes: Dict[str, str],
    unique_key: str,
    title: str,
    content: str,
    category: str,
    force: bool = False,
) -> Tuple[bool, int]:
    """Upsert a system-managed document into LocalKnowledgeBase only if its content changed."""
    clean = (content or "").strip()
    if not clean:
        return False, 0
    h = _text_hash(clean)
    if not force and meta_hashes.get(unique_key) == h:
        with kb._connect() as conn:
            row = conn.execute("SELECT id FROM documents WHERE filepath = ?", (unique_key,)).fetchone()
            if row is not None:
                return False, 0

    chunks = chunk_segments([(title, clean)], chunk_size=1300, overlap=160)
    if not chunks:
        return False, 0
    kb._upsert_document(
        filename=title,
        unique_key=unique_key,
        fhash=h,
        ext=".sys",
        size_bytes=len(clean.encode("utf-8")),
        chunks=chunks,
        category=category,
        source_type="system",
    )
    meta_hashes[unique_key] = h
    return True, len(chunks)


def _build_imo_rules_text() -> str:
    try:
        from maritime_lop_studio.core.imo_rules import get_all_imo_rules
        rules = get_all_imo_rules()
    except Exception:
        return ""
    lines = [
        f"IMO REGULATORY RULES & AMENDMENTS DATABASE (Personal AI Studio v{APP_VERSION})",
        "=" * 70,
    ]
    for r in rules:
        lines.append(
            f"\n[{r.get('id')}] {r.get('convention')} — {r.get('resolution')} (Effective: {r.get('effective_date')})\n"
            f"Affected LOP Forms: {', '.join(r.get('affected_forms') or [])}\n"
            f"Summary: {r.get('summary')}"
        )
    return "\n".join(lines)


def _build_blueprints_text() -> str:
    try:
        from maritime_lop_studio.core.auto_form_generator import MARITIME_BLUEPRINTS
    except Exception:
        return ""
    lines = [
        f"MARITIME LOP & P&I LEGAL BLUEPRINTS LIBRARY ({len(MARITIME_BLUEPRINTS)} STANDARDIZED TEMPLATES)",
        "=" * 70,
    ]
    for key, bp in MARITIME_BLUEPRINTS.items():
        lines.append(
            f"\n### Blueprint [{key}] (Group {bp.get('group_num')}): {bp.get('name')}\n"
            f"Title EN: {bp.get('title_en')}\n"
            f"Title VN: {bp.get('title_vn')}\n"
            f"Issuer: {bp.get('issuer')} ({bp.get('issuer_type')})\n"
            f"Keywords: {', '.join(bp.get('keywords') or [])}\n"
            f"Standard Legal Body:\n{bp.get('body_text')}"
        )
    return "\n".join(lines)


def _build_lop_catalog_and_custom_text(lop_engine=None) -> Tuple[str, str]:
    eng = lop_engine
    if eng is None:
        try:
            from maritime_lop_studio.core.docx_engine import MaritimeFormEngine
            eng = MaritimeFormEngine()
        except Exception:
            return "", ""

    builtin_lines = [
        f"MARITIME LOP & NOR STANDARD LIBRARY INDEX ({sum(1 for f in eng.forms if not f.is_custom)} BUILT-IN FORMS)",
        "=" * 70,
    ]
    custom_lines = [
        "SHIPBOARD CUSTOM & AI-GENERATED LOP FORMS (USER LIBRARY)",
        "=" * 70,
    ]
    custom_count = 0
    for fs in eng.forms:
        if fs.is_custom:
            custom_count += 1
            meta = fs.custom_meta or {}
            custom_lines.append(
                f"\nForm {fs.code} (Group {fs.group_num} — {fs.group_en}): {fs.title_en}\n"
                f"Vietnamese: {fs.title_vn} | Issuer: {fs.issuer}\n"
                f"Body:\n{meta.get('body_text', '')}"
            )
        else:
            builtin_lines.append(
                f"Form {fs.code} [{fs.group_en} / {fs.group_vn}] — {fs.title_en} | {fs.title_vn} (Issuer: {fs.issuer})"
            )

    return "\n".join(builtin_lines), ("\n".join(custom_lines) if custom_count > 0 else "")


def _build_ship_profile_text(lop_profile: Optional[Dict[str, Any]] = None) -> str:
    prof = lop_profile
    if prof is None:
        try:
            from maritime_lop_studio.core.storage import load_profile
            prof = load_profile()
        except Exception:
            return ""
    if not isinstance(prof, dict):
        return ""
    fields = [
        ("Vessel Name", prof.get("vessel_name")),
        ("IMO No.", prof.get("imo_no")),
        ("Flag", prof.get("flag")),
        ("Call Sign", prof.get("call_sign")),
        ("Port of Registry", prof.get("port_of_registry")),
        ("GT / NT", f"{prof.get('gt', '')} / {prof.get('nt', '')}".strip(" /")),
        ("Master", prof.get("master_name")),
        ("Chief Officer", prof.get("chief_officer_name")),
        ("Chief Engineer", prof.get("chief_engineer_name")),
        ("Current Port / Anchorage", prof.get("default_port")),
        ("Current Position", prof.get("default_position")),
        ("Current Voyage", prof.get("default_voyage")),
        ("Current Cargo", prof.get("default_cargo")),
        ("Ship Time Zone", prof.get("ship_tz_offset")),
    ]
    non_empty = [(k, str(v).strip()) for k, v in fields if str(v or "").strip()]
    if not non_empty:
        return ""
    lines = ["ACTIVE SHIP PARTICULARS & VOYAGE PROFILE (AUTO-SYNCED)", "=" * 55]
    for k, v in non_empty:
        lines.append(f"- {k}: {v}")
    return "\n".join(lines)


def _build_portage_bill_text(portage_mgr=None) -> str:
    if portage_mgr is None:
        return ""
    try:
        kpi = portage_mgr.get_live_kpi_summary()
        bond_cat = portage_mgr.get_bond_catalog()
        prov_cat = portage_mgr.get_provision_catalog()
    except Exception:
        return ""
    lines = [
        "MV QUEEN BAY — PORTAGE BILL STUDIO LIVE FINANCIAL & INVENTORY SUMMARY",
        "=" * 65,
        f"Active File: {os.path.basename(getattr(portage_mgr, 'filepath', '') or '')}",
        f"Accounting Period: {kpi.get('period', 'N/A')}",
        f"Total Crew Earnings: USD {float(kpi.get('total_earnings', 0) or 0):,.2f}",
        f"Total Home Allotment: USD {float(kpi.get('home_allotment', 0) or 0):,.2f}",
        f"Bond Store Closing ROB: USD {float(kpi.get('bond_rob', 0) or 0):,.2f}",
        f"Victualling Rate / Man-Day: USD {float(kpi.get('vict_rate', 0) or 0):.2f}",
        f"MCA Vridhi Closing ROB: USD {float(kpi.get('mca_vridhi', 0) or 0):,.2f}",
        f"Sheets ({len(portage_mgr.wb.sheetnames)}): {', '.join(s.strip() for s in portage_mgr.wb.sheetnames)}",
    ]
    bond_items = [f"Row {r}: {nm}" for r, nm in bond_cat if str(nm or "").strip()]
    if bond_items:
        lines.append("\nBond Store Catalog Items:\n" + ", ".join(bond_items[:40]))
    prov_items = [f"Row {r}: {nm}" for r, nm in prov_cat if str(nm or "").strip()]
    if prov_items:
        lines.append("\nProvision Stock Items:\n" + ", ".join(prov_items[:80]))
    return "\n".join(lines)


def _build_glossary_text() -> str:
    try:
        from core.dictionary_data import BUILTIN_DICTIONARY_ENTRIES
    except Exception:
        return ""
    lines = [
        f"BUILT-IN BILINGUAL MARITIME, MACHINERY & SOFTWARE GLOSSARY ({len(BUILTIN_DICTIONARY_ENTRIES)} TERMS)",
        "=" * 70,
    ]
    for en, pos, cat, vi, ex in BUILTIN_DICTIONARY_ENTRIES:
        if "Hàng hải" in cat or "Kỹ thuật" in cat:
            lines.append(f"- {en} ({pos}) [{cat}]: {vi}" + (f" | {ex}" if ex else ""))
    return "\n".join(lines)


def _build_studio_release_text() -> str:
    return (
        f"PERSONAL AI STUDIO v{APP_VERSION} — SYSTEM CAPABILITIES & UPGRADE LOG\n"
        + "=" * 65 + "\n"
        "- Multi-AI Streaming Studio: Gemini, Claude, OpenAI/DeepSeek, Embedded Offline Ollama & HTTP Proxy.\n"
        "- Embedded Ollama Manager: One-click download/USB ZIP install, saved download checkpoints & 5-second auto-resume on weak/shipboard networks.\n"
        "- Embedded Maritime LOP & NOR Manager: 68 standardized A4 LOP/NOR/LOI forms + 30 IMO/P&I Legal Blueprints (incl. Ship's Crane Wire Damage SOLAS II-1/3-13, Hold Structural Damage, Fresh Water Salinity, Cargo Lashing CSS Code, Infestation, Bunker Temp) + Hybrid Cloud/Ollama AI LOP Drafter + IMO Rules Update Center.\n"
        "- Embedded MV QUEEN BAY Portage Bill Studio v6.8: 20-sheet linked payroll (22 crew), Salary Slips, Bond Store, Provision Stock, PDF Supplier Invoice Importer with batch rollback, Excel/PDF Export.\n"
        "- Auto-Sync AI Data Hub (SQLite FTS5 RAG): Automatically indexes all software upgrades, IMO rules, 68 built-in LOP forms, 30 IMO blueprints, custom LOPs, Ship Particulars, Portage Bill summary, Maritime Glossary, and verified P&I Q&A rules into AI Data.\n"
        "- Software Self-Updater: Automatic GitHub Releases checker + pre-upgrade data backup (%APPDATA%\\PersonalAIStudio\\update_backups\\).\n"
    )


def sync_builtin_and_app_data_to_kb(
    kb: LocalKnowledgeBase,
    lop_engine=None,
    lop_profile: Optional[Dict[str, Any]] = None,
    portage_mgr=None,
    force: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> Dict[str, Any]:
    """
    Automatically synchronize all software upgrades, IMO regulatory rules, 30 IMO LOP blueprints,
    68+ built-in & custom LOP forms, Ship Particulars, Portage Bill summary, Maritime Glossary,
    and verified P&I Q&A pairs into the AI Data (LocalKnowledgeBase SQLite FTS5).
    """
    meta = _load_sync_meta()
    hashes: Dict[str, str] = dict(meta.get("hashes") or {})
    version_changed = (meta.get("version") != APP_VERSION)
    effective_force = bool(force or version_changed)

    updated_docs: List[str] = []
    total_chunks_added = 0
    qa_synced = 0

    tasks: List[Tuple[str, str, str, Callable[[], str]]] = [
        ("sys://app_release_notes", f"[System v{APP_VERSION}] Personal AI Studio Upgrades & Architecture", "Lập trình & Mã nguồn", _build_studio_release_text),
        ("sys://imo_rules", f"[System v{APP_VERSION}] IMO Regulatory Rules & Amendments (SOLAS/IMSBC/MARPOL/Grain)", "Hàng hải & IMO / LOP", _build_imo_rules_text),
        ("sys://lop_blueprints_30", f"[System v{APP_VERSION}] 30 IMO & P&I Legal LOP Blueprints (Full Text)", "Hàng hải & IMO / LOP", _build_blueprints_text),
        ("sys://ship_profile", "[Auto-Sync] Active Ship Particulars & Voyage Profile", "Hàng hải & IMO / LOP", lambda: _build_ship_profile_text(lop_profile)),
        ("sys://portage_bill_summary", "[Auto-Sync] MV QUEEN BAY Portage Bill & Inventory Summary", "Tài liệu Công ty / Quy trình", lambda: _build_portage_bill_text(portage_mgr)),
        ("sys://dictionary_maritime_glossary", f"[System v{APP_VERSION}] Maritime & Machinery Bilingual Glossary (EN↔VI)", "Kỹ thuật & Máy móc", _build_glossary_text),
    ]

    total_steps = len(tasks) + 3
    step = 0

    for ukey, title, cat, builder in tasks:
        step += 1
        if progress_cb:
            progress_cb(step, total_steps, f"Đồng bộ: {title}")
        try:
            body = builder()
            if body:
                changed, n_ch = _upsert_system_doc(kb, hashes, ukey, title, body, cat, force=effective_force)
                if changed:
                    updated_docs.append(title)
                    total_chunks_added += n_ch
        except Exception:
            continue

    step += 1
    if progress_cb:
        progress_cb(step, total_steps, "Đồng bộ Thư viện 68+ biểu mẫu LOP & Custom Forms...")
    try:
        builtin_txt, custom_txt = _build_lop_catalog_and_custom_text(lop_engine)
        if builtin_txt:
            ch, n_ch = _upsert_system_doc(
                kb, hashes, "sys://lop_library_68",
                f"[System v{APP_VERSION}] 68 Standardized Maritime LOP & NOR Catalog",
                builtin_txt, "Hàng hải & IMO / LOP", force=effective_force,
            )
            if ch:
                updated_docs.append("68 Standardized Maritime LOP & NOR Catalog")
                total_chunks_added += n_ch
        if custom_txt:
            ch, n_ch = _upsert_system_doc(
                kb, hashes, "sys://lop_custom_forms",
                "[Auto-Sync] User Custom & AI-Generated LOP Forms",
                custom_txt, "Hàng hải & IMO / LOP", force=effective_force,
            )
            if ch:
                updated_docs.append("User Custom & AI-Generated LOP Forms")
                total_chunks_added += n_ch
    except Exception:
        pass

    step += 1
    if progress_cb:
        progress_cb(step, total_steps, "Đồng bộ bộ Hỏi–Đáp chuẩn Hàng hải & P&I (Q&A)...")
    qa_sig = _text_hash(json.dumps(BUILTIN_MARITIME_QA_RULES, ensure_ascii=False))
    need_qa_sync = effective_force or (hashes.get("sys://builtin_qa_bundle") != qa_sig)
    if not need_qa_sync:
        with kb._connect() as conn:
            qa_cnt = int(conn.execute("SELECT COUNT(*) FROM qa_pairs").fetchone()[0])
            if qa_cnt < len(BUILTIN_MARITIME_QA_RULES):
                need_qa_sync = True

    if need_qa_sync:
        for q, a, cat in BUILTIN_MARITIME_QA_RULES:
            try:
                kb.ingest_qa_pair(q, a, category=cat)
                qa_synced += 1
            except Exception:
                continue
        hashes["sys://builtin_qa_bundle"] = qa_sig
        if qa_synced:
            updated_docs.append(f"{qa_synced} Verified Maritime/P&I Q&A Rules")
            total_chunks_added += qa_synced

    step += 1
    if progress_cb:
        progress_cb(step, total_steps, "Hoàn tất đồng bộ AI Data!")

    meta["version"] = APP_VERSION
    meta["hashes"] = hashes
    meta["last_synced_at"] = datetime.now().strftime("%d/%b/%y %H:%M:%S")
    _save_sync_meta(meta)

    return {
        "version": APP_VERSION,
        "updated_count": len(updated_docs),
        "updated_docs": updated_docs,
        "chunks_synced": total_chunks_added,
        "qa_synced": qa_synced,
        "stats": kb.get_stats(),
    }
