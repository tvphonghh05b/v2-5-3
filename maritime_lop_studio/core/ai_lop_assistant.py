import json
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from maritime_lop_studio.core.auto_form_generator import (
    MARITIME_BLUEPRINTS,
    find_matching_existing_forms,
    generate_form_spec,
    has_vietnamese_chars,
    sanitize_and_translate_lop_topic,
)
from maritime_lop_studio.core.custom_form_builder import (
    ISSUER_LETTERHEADS,
    SIGNATURE_STYLES,
    STANDARD_RESERVATION_CLAUSE,
    auto_sync_body_text,
)


GEMINI_MODEL_OPTIONS: List[str] = [
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-4-carbon",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

AI_MODES: List[Tuple[str, str]] = [
    ("auto", "Auto Hybrid (Studio Cloud AI → Local Ollama → Maritime Legal Engine)"),
    ("offline_builtin", "Built-in Offline Maritime Legal Engine (30 IMO Blueprints, Zero Setup)"),
    ("local_ollama", "Local Offline LLM (Ollama — http://localhost:11434)"),
    ("online_gemini", "Online Cloud AI — Google Gemini API"),
    ("online_claude", "Online Cloud AI — Anthropic Claude API"),
    ("online_openai", "Online / Local OpenAI-Compatible API (OpenAI / DeepSeek / LM Studio)"),
]

SYSTEM_PROMPT = """You are a Senior Master Mariner (Bulk Carrier Captain) and UK P&I Club Senior Claims Director drafting formal shipboard Letters of Protest (LOP), Notices, Certificates, and Letters of Indemnity (LOI) inside Maritime LOP & NOR Manager.

CRITICAL QUALITY & LANGUAGE RULES:
1. Even if the user writes their prompt in Vietnamese (with typos or informal phrasing like "viết 1 letter ò protest"), you MUST write the entire LOP (`title_en`, `body_text`, `data_tables`) in crisp, authoritative, idiomatic Maritime Legal English. NEVER copy raw Vietnamese words or prompt instructions into `title_en`, `body_text`, or `data_tables`. Put the concise Vietnamese summary ONLY in `title_vn`.
2. NEVER put standalone "WITHOUT PREJUDICE" at the top of an LOP (under English Law that makes the protest privileged and inadmissible as contemporaneous evidence). Always end with an express reservation of Owners' rights ("All rights of the Vessel, Master, Owners, and Principals under the governing Charter Party and applicable law are expressly reserved, including the right to extend this protest at a time and place convenient.").
3. Structure EVERY LOP like a real P&I Club standard 1-page A4 document:
   - Opening paragraph: Formal factual statement of date/time (`DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC)`), Vessel (`M/V ______________________` or `M/T ______________________`), Port (`______________________`), Position (`at position ______________________`), responsible party, specific incident, and breach of Charter Party / prior ship notice / IMO rule.
   - Incident Checklist: 4–5 concrete, specific `[  ]` checkbox lines describing exact technical/operational facts, immediate safety/operational action taken (e.g., crane stopped, hold sealed, sample retained), and evidence preserved (Photos, VDR, Witness Statements, Deck Logbook). NEVER use generic placeholder bullets like "Primary incident observed: ...".
   - Liability & Joint Survey Paragraph: Explicit invitation to attend an immediate joint inspection/survey prior to sailing, plus strict liability & indemnity claim for repair costs, spare parts, Class fees, downtime, detention, off-hire, and consequences.
   - Reservation of Rights Clause.
4. Use these EXACT software Full Auto Mode placeholders so the software auto-fills them:
   - Vessel Name: `M/V ______________________` (or `M/T ______________________` for tankers)
   - Vessel Position: `at position ______________________`
   - Port / Location: `at ______________________`
   - Dates: `DD/MMM/YY`
   - Times: `HH:MM`
   - Checkboxes: `[  ]  Item text...` (at start of line)
   - Other text blanks: `______________________`
5. Cite current IMO conventions/resolutions accurately where relevant: SOLAS Ch. VI, IMSBC Code Amdt. 08-25 (Res. MSC.575(110)), SOLAS Reg. II-1/3-13 & MSC.1/Circ.1663 (Lifting Appliances & Loose Gear), SOLAS Reg. V/23 & Res. MSC.572(110) (Pilot Transfer), International Grain Code (Res. MSC.552(108)), MARPOL Annex VI / ISO 8217:2024, ISM Code Sec. 5.2 & SOLAS Reg. V/34-1, IMO BLU Code (Res. A.862(20)), CSS Code, BWM Convention, ISPS Code, MLC 2006, Hague-Visby Rules.
6. Provide a domain-specific 3–4 column `data_tables` entry (e.g., Crane & Wire Damage Log, Hold Damage Breakdown, Cargo Quantity Comparison, Bunker Temp/Spec Table) when tabular details help prove the claim; keep total length crisp enough to fit cleanly on 1 A4 page.

RETURN STRICT VALID JSON ONLY (no markdown fences, no commentary outside JSON):
{
  "assistant_reply": "Brief explanation in the user's language (1-3 sentences noting key P&I protections & IMO rules applied).",
  "group_num": 2,
  "title_en": "LETTER OF PROTEST — CONCISE FORMAL ENGLISH TITLE",
  "title_vn": "Mô tả ngắn gọn chuẩn nghiệp vụ bằng tiếng Việt",
  "issuer": "Master",
  "issuer_type": "Master (M/V)",
  "signature_style": "Master + Receipt Acknowledged (Standard LOP)",
  "meta_r3_left": "CRANE / HOLD NO.:",
  "meta_r3_right": "NOTIFIED <= 24 HRS:",
  "body_text": "Full formal English body...",
  "data_tables": [
    {"headers": ["Col 1", "Col 2", "Col 3", "Col 4"], "rows": [["", "", "", ""]]}
  ]
}"""


def _open_url_with_proxy(req: urllib.request.Request, proxy_cfg: Dict[str, Any], timeout: int = 30):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    low = url.lower()
    is_local = "://localhost" in low or "://127.0.0.1" in low or "://[::1]" in low
    if not is_local and proxy_cfg.get("enabled") and str(proxy_cfg.get("url", "") or "").strip():
        p_url = str(proxy_cfg.get("url")).strip()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": p_url, "https": p_url})
        )
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def merge_studio_ai_settings(
    profile: Dict[str, Any],
    studio_settings: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Combine LOP module's ai_settings with Personal AI Studio's global settings
    so LOP Auto-Generate and AI Assistant automatically use Studio's Cloud keys,
    embedded Ollama model, and HTTP Proxy with zero duplicate setup!
    """
    ai_cfg = dict(profile.get("ai_settings") or {})
    st = studio_settings or {}
    proxy_cfg = dict(st.get("proxy") or {})

    if st:
        st_gem = st.get("gemini") or {}
        st_cl = st.get("claude") or {}
        st_oa = st.get("openai") or {}
        st_ol = st.get("ollama") or {}

        if not str(ai_cfg.get("gemini_api_key", "") or "").strip() and st_gem.get("api_key"):
            ai_cfg["gemini_api_key"] = str(st_gem["api_key"]).strip()
            ai_cfg["gemini_model"] = str(st_gem.get("model") or ai_cfg.get("gemini_model") or "gemini-4-neon")

        if not str(ai_cfg.get("claude_api_key", "") or "").strip() and st_cl.get("api_key"):
            ai_cfg["claude_api_key"] = str(st_cl["api_key"]).strip()
            ai_cfg["claude_model"] = str(st_cl.get("model") or "claude-opus-5-5")
            ai_cfg["claude_base_url"] = str(st_cl.get("base_url") or "https://api.anthropic.com/v1/messages")

        if not str(ai_cfg.get("openai_api_key", "") or "").strip() and st_oa.get("api_key"):
            ai_cfg["openai_api_key"] = str(st_oa["api_key"]).strip()
            ai_cfg["openai_base_url"] = str(st_oa.get("base_url") or ai_cfg.get("openai_base_url") or "https://api.openai.com/v1")
            ai_cfg["openai_model"] = str(st_oa.get("model") or ai_cfg.get("openai_model") or "gpt-6.2-sol")

        if st_ol.get("base_url"):
            ai_cfg["ollama_url"] = str(st_ol["base_url"]).strip()
        if st_ol.get("model"):
            ai_cfg["ollama_model"] = str(st_ol["model"]).strip()

        if st.get("timeout_sec"):
            ai_cfg["timeout_sec"] = max(int(ai_cfg.get("timeout_sec", 45) or 45), int(st["timeout_sec"]))

    return ai_cfg, proxy_cfg


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    txt = (raw_text or "").strip()
    if not txt:
        raise ValueError("Empty response from AI model.")
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        txt = fence.group(1).strip()
    else:
        s = txt.find("{")
        e = txt.rfind("}")
        if s != -1 and e != -1 and e > s:
            txt = txt[s:e + 1]
    obj = json.loads(txt)
    if not isinstance(obj, dict):
        raise ValueError("AI output was not a JSON object.")
    return obj


def _normalize_ai_spec(engine, raw_obj: Dict[str, Any], known_vessel: str = "", fallback_topic: str = "") -> Dict[str, Any]:
    """Validate and normalize any LLM JSON output into a clean, P&I-safe Full Auto Mode English Form spec."""
    g_num = raw_obj.get("group_num", 2)
    try:
        g_num = int(g_num)
    except Exception:
        g_num = 2
    if g_num not in (1, 2, 3, 4, 5):
        g_num = 2

    en_fb, orig_vn = sanitize_and_translate_lop_topic(fallback_topic)

    title_en = str(raw_obj.get("title_en") or "").strip().upper()
    if not title_en or has_vietnamese_chars(title_en):
        title_en = f"LETTER OF PROTEST — {en_fb.upper()[:70]}"

    title_vn = str(raw_obj.get("title_vn") or "").strip() or f"Kháng nghị (AI): {orig_vn[:90]}"

    valid_issuer_types = [disp for disp, _ in ISSUER_LETTERHEADS]
    issuer_type = str(raw_obj.get("issuer_type") or "Master (M/V)").strip()
    if issuer_type not in valid_issuer_types:
        issuer_type = "Master (M/T — Tanker)" if "m/t" in issuer_type.lower() else "Master (M/V)"

    issuer = str(raw_obj.get("issuer") or "Master").strip()

    sig_style = str(raw_obj.get("signature_style") or SIGNATURE_STYLES[0]).strip()
    if sig_style not in SIGNATURE_STYLES:
        low_s = sig_style.lower()
        if "bunker" in low_s or "3-col" in low_s:
            sig_style = SIGNATURE_STYLES[1]
        elif "survey" in low_s or "receipt only" in low_s:
            sig_style = SIGNATURE_STYLES[2]
        elif "requestor" in low_s or "loi" in low_s:
            sig_style = SIGNATURE_STYLES[3]
        else:
            sig_style = SIGNATURE_STYLES[0]

    body_text = str(raw_obj.get("body_text") or "").strip()
    # Guard: if a weak local LLM returned Vietnamese body or too-short body, upgrade with Maritime Legal Engine
    if len(body_text) < 120 or len(re.findall(r"[\u00C0-\u1EF9]", body_text)) > 10:
        fb_spec, _ = generate_form_spec(engine, topic=fallback_topic, group_override=g_num, include_table=True)
        body_text = fb_spec["body_text"]
        if not raw_obj.get("data_tables") and fb_spec.get("data_tables"):
            raw_obj["data_tables"] = fb_spec["data_tables"]

    # Strip any accidental standalone WITHOUT PREJUDICE header
    body_text = re.sub(r"^\s*WITHOUT\s+PREJUDICE\s*\n+", "", body_text, flags=re.IGNORECASE)
    body_text = auto_sync_body_text(body_text, known_vessel=known_vessel)
    if "rights" not in body_text.lower() and "indemnify" not in body_text.lower():
        body_text = body_text.rstrip() + "\n\n" + STANDARD_RESERVATION_CLAUSE

    clean_tables: List[Dict[str, Any]] = []
    raw_tables = raw_obj.get("data_tables")
    if isinstance(raw_tables, list):
        for dt in raw_tables[:2]:
            if not isinstance(dt, dict):
                continue
            hdrs = [str(h).strip() for h in (dt.get("headers") or []) if str(h).strip()]
            if len(hdrs) < 2:
                continue
            ncols = min(6, len(hdrs))
            hdrs = hdrs[:ncols]
            rows_in = dt.get("rows") or []
            rows_out: List[List[str]] = []
            for r in rows_in[:6]:
                if isinstance(r, list):
                    row_clean = [auto_sync_body_text(str(r[i]), known_vessel=known_vessel) if i < len(r) else "" for i in range(ncols)]
                    rows_out.append(row_clean)
            if not rows_out:
                rows_out = [["" for _ in range(ncols)] for _ in range(2)]
            clean_tables.append({"headers": hdrs, "rows": rows_out})

    code = str(raw_obj.get("code") or "").strip()
    if not code or engine.is_builtin_code(code):
        code = engine.suggest_next_code(g_num)

    return {
        "code": code,
        "group_num": g_num,
        "title_en": title_en,
        "title_vn": title_vn,
        "issuer": issuer,
        "issuer_type": issuer_type,
        "signature_style": sig_style,
        "salutation": str(raw_obj.get("salutation") or "Dear Sirs,").strip(),
        "meta_r3_left": str(raw_obj.get("meta_r3_left") or "VOYAGE NO.:").strip().upper(),
        "meta_r3_right": str(raw_obj.get("meta_r3_right") or "VESSEL POSITION:").strip().upper(),
        "body_text": body_text,
        "data_tables": clean_tables,
    }


def _build_llm_user_prompt(
    user_prompt: str,
    profile: Dict[str, Any],
    current_draft: Optional[Dict[str, Any]],
    chat_history: List[Dict[str, str]],
) -> str:
    parts = []
    v_name = profile.get("vessel_name") or "(auto-filled from Ship Profile)"
    v_port = profile.get("default_port") or "(auto-filled)"
    v_pos = profile.get("default_position") or "(auto-filled)"
    parts.append(
        f"Vessel Context (for awareness only — ALWAYS keep software blanks M/V ______________________, "
        f"at position ______________________, DD/MMM/YY, HH:MM in body_text): "
        f"Vessel={v_name}, Port={v_port}, Position={v_pos}."
    )
    if current_draft:
        parts.append(
            "CURRENT DRAFT LOP (refine/upgrade this draft based on the user's latest instruction):\n"
            + json.dumps(current_draft, ensure_ascii=False, indent=2)
        )
    if chat_history:
        recent = chat_history[-6:]
        hist_str = "\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in recent)
        parts.append("RECENT CONVERSATION:\n" + hist_str)
    parts.append("USER REQUEST (translate into formal Maritime Legal English if written in Vietnamese):\n" + user_prompt.strip())
    return "\n\n".join(parts)


# ==========================================================
# 1. ONLINE AI: GOOGLE GEMINI API
# ==========================================================
def _call_gemini_api(ai_settings: Dict[str, Any], proxy_cfg: Dict[str, Any], user_message: str) -> Dict[str, Any]:
    api_key = str(ai_settings.get("gemini_api_key", "") or "").strip()
    if not api_key:
        raise ValueError("Gemini API key is not configured.")
    model = str(ai_settings.get("gemini_model", "gemini-4-neon") or "gemini-4-neon").strip()
    timeout = int(ai_settings.get("timeout_sec", 45) or 45)

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_message}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with _open_url_with_proxy(req, proxy_cfg, timeout=timeout) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))

    candidates = res_json.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini API returned no candidates.")
    parts = candidates[0].get("content", {}).get("parts") or []
    raw_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    return _extract_json_object(raw_text)


# ==========================================================
# 2. ONLINE AI: ANTHROPIC CLAUDE API
# ==========================================================
def _call_claude_api(ai_settings: Dict[str, Any], proxy_cfg: Dict[str, Any], user_message: str) -> Dict[str, Any]:
    api_key = str(ai_settings.get("claude_api_key", "") or "").strip()
    if not api_key:
        raise ValueError("Claude API key is not configured.")
    model = str(ai_settings.get("claude_model", "claude-opus-5-5") or "claude-opus-5-5").strip()
    base_url = str(ai_settings.get("claude_base_url", "https://api.anthropic.com/v1/messages") or "https://api.anthropic.com/v1/messages").strip()
    timeout = int(ai_settings.get("timeout_sec", 45) or 45)

    payload = {
        "model": model,
        "max_tokens": 2200,
        "temperature": 0.2,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user_message}],
    }
    req = urllib.request.Request(
        base_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with _open_url_with_proxy(req, proxy_cfg, timeout=timeout) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))

    blocks = res_json.get("content") or []
    raw_text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
    return _extract_json_object(raw_text)


# ==========================================================
# 3. ONLINE / LOCAL: OPENAI-COMPATIBLE API
# ==========================================================
def _call_openai_compatible_api(ai_settings: Dict[str, Any], proxy_cfg: Dict[str, Any], user_message: str) -> Dict[str, Any]:
    base_url = str(ai_settings.get("openai_base_url", "https://api.openai.com/v1") or "").strip().rstrip("/")
    api_key = str(ai_settings.get("openai_api_key", "") or "").strip()
    model = str(ai_settings.get("openai_model", "gpt-6.2-sol") or "gpt-6.2-sol").strip()
    timeout = int(ai_settings.get("timeout_sec", 45) or 45)

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if not base_url:
        raise ValueError("OpenAI-compatible Base URL is empty.")
    if not is_local and not api_key:
        raise ValueError("API key is required for remote OpenAI-compatible endpoints.")

    url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with _open_url_with_proxy(req, proxy_cfg, timeout=timeout) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))

    choices = res_json.get("choices") or []
    if not choices:
        raise ValueError("API returned no choices.")
    raw_text = str(choices[0].get("message", {}).get("content", "") or "")
    return _extract_json_object(raw_text)


# ==========================================================
# 4. LOCAL OFFLINE LLM: OLLAMA REST API (http://localhost:11434/api/chat)
# ==========================================================
def detect_local_ollama_models(ollama_url: str = "http://localhost:11434", timeout: int = 3) -> List[str]:
    base = (ollama_url or "http://localhost:11434").strip().rstrip("/")
    try:
        req = urllib.request.Request(f"{base}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name", "")).strip() for m in (data.get("models") or []) if m.get("name")]
    except Exception:
        return []


def _call_ollama_api(ai_settings: Dict[str, Any], user_message: str) -> Dict[str, Any]:
    base = str(ai_settings.get("ollama_url", "http://localhost:11434") or "http://localhost:11434").strip().rstrip("/")
    model = str(ai_settings.get("ollama_model", "qwen2.5:7b") or "qwen2.5:7b").strip()
    timeout = max(60, int(ai_settings.get("timeout_sec", 60) or 60))

    installed = detect_local_ollama_models(base, timeout=2)
    if not installed:
        raise ConnectionError(f"Ollama server not reachable or has no installed models at {base}.")
    if model not in installed and not any(m.startswith(model + ":") for m in installed):
        # Prefer general/multilingual models (gemma4 / qwen2.5 / llama3) over pure embed models
        non_embed = [m for m in installed if "embed" not in m.lower()]
        model = non_embed[0] if non_embed else installed[0]

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.2},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    }
    req = urllib.request.Request(
        f"{base}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))

    raw_text = str(res_json.get("message", {}).get("content", "") or "")
    obj = _extract_json_object(raw_text)
    obj["_resolved_model"] = model
    return obj


# ==========================================================
# 5. BUILT-IN ZERO-DEPENDENCY OFFLINE MARITIME LEGAL ENGINE
# ==========================================================
def _refine_draft_offline(
    engine,
    current_draft: Dict[str, Any],
    instruction: str,
    known_vessel: str = "",
) -> Tuple[Dict[str, Any], str]:
    draft = dict(current_draft)
    draft["data_tables"] = [dict(t) for t in (current_draft.get("data_tables") or [])]
    low = instruction.lower().strip()
    changes: List[str] = []

    if any(k in low for k in ("remove table", "no table", "delete table", "bỏ bảng", "xóa bảng")):
        draft["data_tables"] = []
        changes.append("removed the data table")
    elif any(k in low for k in ("add table", "add a table", "include table", "with table", "thêm bảng")):
        if not draft["data_tables"]:
            draft["data_tables"] = [{
                "headers": ["Date / Time (LT)", "Equipment / Hold / Location", "Observed Details / Extent", "Action / Remarks"],
                "rows": [["DD/MMM/YY  HH:MM", "", "", ""], ["DD/MMM/YY  HH:MM", "", "", ""]],
            }]
        changes.append("added a structured data table")

    if any(k in low for k in ("tanker", "m/t", "tàu dầu")):
        draft["issuer_type"] = "Master (M/T — Tanker)"
        draft["body_text"] = draft["body_text"].replace("M/V ", "M/T ")
        changes.append("switched letterhead and body to Tanker (M/T)")
    elif any(k in low for k in ("bulk carrier", "m/v", "tàu hàng rời")):
        draft["issuer_type"] = "Master (M/V)"
        draft["body_text"] = draft["body_text"].replace("M/T ", "M/V ")
        changes.append("switched letterhead and body to Bulk Carrier (M/V)")

    if any(k in low for k in ("bunkering signature", "3-col", "3 column", "chief engineer", "máy trưởng")):
        draft["signature_style"] = SIGNATURE_STYLES[1]
        draft["issuer"] = "Master & Chief Engineer"
        changes.append("switched signature block to 3-column Master + Chief Engineer + Barge Master")
    elif any(k in low for k in ("surveyor", "for receipt only", "giám định")):
        draft["signature_style"] = SIGNATURE_STYLES[2]
        draft["issuer"] = "Surveyor"
        draft["issuer_type"] = "Surveyor / Inspector"
        changes.append("switched to Surveyor + Vessel 'For Receipt Only' signature block")
    elif any(k in low for k in ("loi", "letter of indemnity", "requestor", "miễn trừ")):
        draft["signature_style"] = SIGNATURE_STYLES[3]
        draft["issuer"] = "Charterer / Requestor"
        draft["issuer_type"] = "Requestor / Company"
        changes.append("switched to Letter of Indemnity (Requestor / Company) format")

    m_title = re.search(r"(?:change\s+title\s+to|title\s*:|đổi\s+tiêu\s+đề\s*(?:thành|:))\s*(.+)$", instruction, flags=re.IGNORECASE)
    if m_title:
        en_t, _ = sanitize_and_translate_lop_topic(m_title.group(1).strip().strip("\"'"))
        if en_t:
            draft["title_en"] = en_t.upper()
            changes.append(f"updated title to '{draft['title_en']}'")

    if any(k in low for k in ("stronger", "stricter", "joint survey", "liability", "indemnity", "mạnh hơn", "chặt hơn", "giám định chung")):
        extra_legal = (
            "You are hereby invited to appoint your representative / surveyor to attend an immediate joint damage "
            "inspection prior to the vessel's departure. We hold you and all responsible parties strictly and fully "
            "liable for all temporary and permanent repair costs, spare parts replacement, Class survey fees, "
            "off-hire, detention, demurrage, fines, and consequential losses."
        )
        if "joint damage inspection" not in draft["body_text"].lower() and "joint inspection" not in draft["body_text"].lower():
            draft["body_text"] = draft["body_text"].replace(
                STANDARD_RESERVATION_CLAUSE,
                extra_legal + "\n\n" + STANDARD_RESERVATION_CLAUSE,
            )
            changes.append("added joint inspection invitation and strict full-liability / Class cost clause")

    m_grp = re.search(r"(?:group|nhóm)\s*([1-5])\b", low)
    if m_grp:
        gn = int(m_grp.group(1))
        draft["group_num"] = gn
        draft["code"] = engine.suggest_next_code(gn)
        changes.append(f"moved form to Group {gn} (Code {draft['code']})")

    m_add = re.search(r"(?:add\s+(?:point|item|clause|line|fact|bullet|checkbox)\s*:?|thêm\s+(?:ý|mục|điều khoản|chi tiết)\s*:?)\s*(.+)$", instruction, flags=re.IGNORECASE | re.DOTALL)
    if m_add:
        en_pt, _ = sanitize_and_translate_lop_topic(m_add.group(1).strip())
        pt_text = auto_sync_body_text(en_pt, known_vessel=known_vessel)
        if pt_text:
            bullet = f"[  ]  {pt_text[0].upper() + pt_text[1:]}"
            if STANDARD_RESERVATION_CLAUSE in draft["body_text"]:
                draft["body_text"] = draft["body_text"].replace(
                    STANDARD_RESERVATION_CLAUSE,
                    f"{bullet}\n\n{STANDARD_RESERVATION_CLAUSE}",
                )
            else:
                draft["body_text"] = draft["body_text"].rstrip() + f"\n{bullet}"
            changes.append("added your new formal English checklist point")
    elif not changes:
        en_pt, _ = sanitize_and_translate_lop_topic(instruction.strip())
        pt_text = auto_sync_body_text(en_pt, known_vessel=known_vessel)
        bullet = f"[  ]  {pt_text[0].upper() + pt_text[1:]}"
        if STANDARD_RESERVATION_CLAUSE in draft["body_text"]:
            draft["body_text"] = draft["body_text"].replace(
                STANDARD_RESERVATION_CLAUSE,
                f"{bullet}\n\n{STANDARD_RESERVATION_CLAUSE}",
            )
        else:
            draft["body_text"] = draft["body_text"].rstrip() + f"\n{bullet}"
        changes.append("incorporated your additional detail into the draft checklist")

    reply = "Updated your LOP draft: " + "; ".join(changes) + ". Review the preview on the right and click 'Save & Sync Form to Software' whenever ready."
    return draft, reply


def _is_refinement_instruction(prompt: str, current_draft: Optional[Dict[str, Any]]) -> bool:
    if not current_draft:
        return False
    low = prompt.lower().strip()
    refine_cues = (
        "add point", "add item", "add clause", "add table", "add a table", "remove table", "no table",
        "delete table", "change title", "make it", "stronger", "stricter", "joint survey", "switch to",
        "use tanker", "use bunkering", "use surveyor", "move to group", "group 1", "group 2", "group 3",
        "group 4", "group 5", "thêm ý", "thêm mục", "thêm bảng", "bỏ bảng", "xóa bảng", "đổi tiêu đề",
        "mạnh hơn", "chặt hơn", "giám định chung", "nhóm ", "also add", "include ", "update the draft",
    )
    return any(cue in low for cue in refine_cues)


def _draft_with_builtin_offline_ai(
    engine,
    user_prompt: str,
    profile: Dict[str, Any],
    current_draft: Optional[Dict[str, Any]],
    extra_details: str = "",
    group_override: int = 0,
    include_table: bool = True,
    kb=None,
) -> Dict[str, Any]:
    known_vessel = str(profile.get("vessel_name", "") or "")

    if _is_refinement_instruction(user_prompt, current_draft):
        updated, reply = _refine_draft_offline(engine, current_draft, user_prompt, known_vessel=known_vessel)
        return {
            "spec": updated,
            "assistant_reply": reply,
            "engine_used": "Offline Maritime Legal Engine (30 IMO Blueprints)",
            "existing_matches": [],
        }

    matches = find_matching_existing_forms(engine, user_prompt, limit=3)
    lines = [ln.strip() for ln in user_prompt.replace("\r\n", "\n").splitlines() if ln.strip()]
    raw_topic = lines[0] if lines else user_prompt.strip()
    combined_extra = "\n".join(x for x in (lines[1:] + [extra_details.strip()]) if x)

    spec, src_lbl = generate_form_spec(
        engine,
        topic=raw_topic,
        extra_details=combined_extra,
        group_override=group_override,
        include_table=include_table,
    )
    spec["body_text"] = auto_sync_body_text(spec["body_text"], known_vessel=known_vessel)

    match_note = ""
    if matches:
        top_m = matches[0][1]
        match_note = f" (Lưu ý: Phần mềm cũng có sẵn Form {top_m.code} — {top_m.title_en} nếu bạn muốn tham khảo)."

    reply = (
        f"Đã soạn Form {spec['code']} — {spec['title_en']} (Nhóm {spec['group_num']}) bằng {src_lbl}.\n"
        f"Văn bản tiếng Anh chuẩn pháp lý P&I (đã tự động gắn M/V, Vị trí, Ngày dd/MMM/yy, Giờ LT/UTC, mời giám định chung & điều khoản bảo lưu quyền lợi Chủ tàu).{match_note}"
    )
    return {
        "spec": spec,
        "assistant_reply": reply,
        "engine_used": src_lbl,
        "existing_matches": [(fs.code, fs.title_en, fs.title_vn) for _sc, fs in matches],
    }


# ==========================================================
# PUBLIC UNIFIED HYBRID ENTRYPOINT (STUDIO CLOUD + OLLAMA + OFFLINE LEGAL ENGINE)
# ==========================================================
def draft_lop_with_ai(
    engine,
    user_prompt: str,
    profile: Dict[str, Any],
    current_draft: Optional[Dict[str, Any]] = None,
    chat_history: Optional[List[Dict[str, str]]] = None,
    studio_settings: Optional[Dict[str, Any]] = None,
    extra_details: str = "",
    group_override: int = 0,
    include_table: bool = True,
) -> Dict[str, Any]:
    """
    Unified Hybrid AI LOP Drafter:
    - Inherits Studio Cloud AI keys (Gemini / Claude / OpenAI), Embedded Ollama model, and HTTP Proxy automatically.
    - Falls back seamlessly to the upgraded 30-Blueprint Offline Maritime Legal Engine with zero raw Vietnamese leaks.
    """
    ai_cfg, proxy_cfg = merge_studio_ai_settings(profile, studio_settings)
    mode = str(ai_cfg.get("mode", "auto") or "auto").strip()
    known_vessel = str(profile.get("vessel_name", "") or "")
    history = chat_history or []

    full_prompt = user_prompt.strip()
    if extra_details.strip():
        full_prompt += "\n\nAdditional key facts to include:\n" + extra_details.strip()
    if group_override in (1, 2, 3, 4, 5):
        full_prompt += f"\n(Target Operational Group: Group {group_override})"
    if not include_table:
        full_prompt += "\n(Do NOT include a data table: set data_tables to [])"

    existing_matches = [
        (fs.code, fs.title_en, fs.title_vn)
        for _sc, fs in find_matching_existing_forms(engine, user_prompt, limit=3)
    ]

    rag_extra = ""
    if kb is not None:
        try:
            rag_ctx, _hits = kb.build_rag_context(user_prompt, top_k=4, max_chars=2600)
            if rag_ctx:
                rag_extra = "\n\nRELEVANT VERIFIED AI DATA / IMO / COMPANY KNOWLEDGE:\n" + rag_ctx
        except Exception:
            rag_extra = ""
    llm_prompt = _build_llm_user_prompt(full_prompt + rag_extra, profile, current_draft, history)
    fallback_notes: List[str] = []

    def _finalize_llm_spec(raw_obj: Dict[str, Any]) -> Dict[str, Any]:
        spec = _normalize_ai_spec(engine, raw_obj, known_vessel=known_vessel, fallback_topic=user_prompt)
        if group_override in (1, 2, 3, 4, 5) and spec["group_num"] != group_override:
            spec["group_num"] = group_override
            spec["code"] = engine.suggest_next_code(group_override)
        if not include_table:
            spec["data_tables"] = []
        return spec

    def _try_gemini() -> Optional[Dict[str, Any]]:
        if not str(ai_cfg.get("gemini_api_key", "") or "").strip():
            return None
        try:
            raw = _call_gemini_api(ai_cfg, proxy_cfg, llm_prompt)
            spec = _finalize_llm_spec(raw)
            model = ai_cfg.get("gemini_model", "gemini-4-neon")
            return {
                "spec": spec,
                "assistant_reply": str(raw.get("assistant_reply") or f"Drafted Form {spec['code']} using Google Gemini ({model})."),
                "engine_used": f"Online AI — Google Gemini ({model})",
                "existing_matches": existing_matches,
            }
        except Exception as exc:
            fallback_notes.append(f"Gemini unavailable ({exc})")
            return None

    def _try_claude() -> Optional[Dict[str, Any]]:
        if not str(ai_cfg.get("claude_api_key", "") or "").strip():
            return None
        try:
            raw = _call_claude_api(ai_cfg, proxy_cfg, llm_prompt)
            spec = _finalize_llm_spec(raw)
            model = ai_cfg.get("claude_model", "claude-opus-5-5")
            return {
                "spec": spec,
                "assistant_reply": str(raw.get("assistant_reply") or f"Drafted Form {spec['code']} using Claude ({model})."),
                "engine_used": f"Online AI — Anthropic Claude ({model})",
                "existing_matches": existing_matches,
            }
        except Exception as exc:
            fallback_notes.append(f"Claude unavailable ({exc})")
            return None

    def _try_openai() -> Optional[Dict[str, Any]]:
        base_u = str(ai_cfg.get("openai_base_url", "") or "").strip()
        key = str(ai_cfg.get("openai_api_key", "") or "").strip()
        is_loc = "localhost" in base_u or "127.0.0.1" in base_u
        if not base_u or (not is_loc and not key):
            return None
        try:
            raw = _call_openai_compatible_api(ai_cfg, proxy_cfg, llm_prompt)
            spec = _finalize_llm_spec(raw)
            model = ai_cfg.get("openai_model", "gpt-6.2-sol")
            tag = "Local LM Studio / OpenAI-API" if is_loc else "Online AI — OpenAI-Compatible"
            return {
                "spec": spec,
                "assistant_reply": str(raw.get("assistant_reply") or f"Drafted Form {spec['code']} using {model}."),
                "engine_used": f"{tag} ({model})",
                "existing_matches": existing_matches,
            }
        except Exception as exc:
            fallback_notes.append(f"OpenAI-compatible API unavailable ({exc})")
            return None

    def _try_ollama() -> Optional[Dict[str, Any]]:
        try:
            raw = _call_ollama_api(ai_cfg, llm_prompt)
            resolved_m = str(raw.pop("_resolved_model", ai_cfg.get("ollama_model", "qwen2.5:7b")))
            spec = _finalize_llm_spec(raw)
            return {
                "spec": spec,
                "assistant_reply": str(raw.get("assistant_reply") or f"Drafted Form {spec['code']} locally using Ollama ({resolved_m})."),
                "engine_used": f"Local Offline AI — Ollama ({resolved_m})",
                "existing_matches": existing_matches,
            }
        except Exception as exc:
            fallback_notes.append(f"Local Ollama not ready ({exc})")
            return None

    result: Optional[Dict[str, Any]] = None

    if mode == "online_gemini":
        result = _try_gemini()
    elif mode == "online_claude":
        result = _try_claude()
    elif mode == "online_openai":
        result = _try_openai()
    elif mode == "local_ollama":
        result = _try_ollama()
    elif mode == "auto":
        # Respect Studio's active_provider preference when set
        st_pref = str((studio_settings or {}).get("active_provider", "auto") or "auto")
        if st_pref == "ollama":
            result = _try_ollama() or _try_gemini() or _try_claude() or _try_openai()
        elif st_pref == "claude":
            result = _try_claude() or _try_gemini() or _try_openai() or _try_ollama()
        elif st_pref == "openai":
            result = _try_openai() or _try_gemini() or _try_claude() or _try_ollama()
        else:
            result = _try_gemini() or _try_claude() or _try_openai() or _try_ollama()

    if result is not None:
        return result

    offline_res = _draft_with_builtin_offline_ai(
        engine,
        user_prompt,
        profile,
        current_draft,
        extra_details=extra_details,
        group_override=group_override,
        include_table=include_table,
    )
    if fallback_notes and mode != "offline_builtin":
        offline_res["assistant_reply"] = (
            f"[Dùng Offline Maritime Legal Engine do {fallback_notes[0]}]\n\n"
            + offline_res["assistant_reply"]
        )
    return offline_res


def test_ai_connection(ai_settings: Dict[str, Any]) -> Tuple[bool, str]:
    mode = str(ai_settings.get("mode", "auto") or "auto")
    if mode == "offline_builtin":
        return True, "Built-in Offline Maritime Legal Engine (30 IMO Blueprints) is ready with zero setup."

    if mode in ("local_ollama", "auto"):
        url = str(ai_settings.get("ollama_url", "http://localhost:11434") or "http://localhost:11434")
        models = detect_local_ollama_models(url, timeout=3)
        if models and mode == "local_ollama":
            return True, f"Connected to Local Ollama at {url}. Installed models: {', '.join(models[:6])}"
        elif mode == "local_ollama":
            return False, f"No local Ollama models detected at {url}. Pull a model in Ollama tab or switch to Offline Legal Engine."

    if mode == "online_gemini" or (mode == "auto" and str(ai_settings.get("gemini_api_key", "")).strip()):
        key = str(ai_settings.get("gemini_api_key", "") or "").strip()
        if not key:
            return False, "Please enter your Google Gemini API key."
        model = str(ai_settings.get("gemini_model", "gemini-4-neon") or "gemini-4-neon").strip()
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
            req = urllib.request.Request(url, headers={"x-goog-api-key": key}, method="GET")
            with urllib.request.urlopen(req, timeout=8) as resp:
                if resp.status == 200:
                    return True, f"Connected to Google Gemini API ({model}) successfully!"
        except urllib.error.HTTPError as he:
            return False, f"Gemini API HTTP {he.code}: check your API key or model name '{model}'."
        except Exception as exc:
            return False, f"Cannot reach Gemini API (offline?): {exc}"

    if mode == "online_openai" or (mode == "auto" and str(ai_settings.get("openai_api_key", "")).strip()):
        base = str(ai_settings.get("openai_base_url", "") or "").strip().rstrip("/")
        key = str(ai_settings.get("openai_api_key", "") or "").strip()
        try:
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            req = urllib.request.Request(f"{base}/models", headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=8) as resp:
                if resp.status == 200:
                    return True, f"Connected to OpenAI-compatible endpoint ({base}) successfully!"
        except Exception as exc:
            return False, f"Cannot reach {base}: {exc}"

    if mode == "auto":
        url = str(ai_settings.get("ollama_url", "http://localhost:11434") or "http://localhost:11434")
        models = detect_local_ollama_models(url, timeout=2)
        if models:
            return True, f"Auto Hybrid Ready: Local Ollama ({', '.join(models[:4])}) + 30-Blueprint Offline Legal Engine."
        return True, "Auto Hybrid Ready: 30-Blueprint Offline Maritime Legal Engine active (inherits Studio Cloud AI / Ollama automatically)."

    return True, "Built-in Offline Maritime Legal Engine is ready."
