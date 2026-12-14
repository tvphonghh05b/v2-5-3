import json
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from maritime_lop_studio.core.auto_calc import get_system_tz_offset_str


APP_NAME = "MaritimeLOPManager"


def resource_path(relative_path: str) -> str:
    """Resolve bundled asset/template paths for both source runs and PyInstaller builds."""
    pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = sys._MEIPASS
        candidates.append(os.path.join(meipass, "maritime_lop_studio", relative_path))
        candidates.append(os.path.join(meipass, relative_path))
    candidates.append(os.path.join(pkg_root, relative_path))
    candidates.append(os.path.join(os.path.dirname(pkg_root), relative_path))
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return candidates[0]


def get_data_dir() -> Path:
    """Return persistent user data directory (%APPDATA%\\MaritimeLOPManager on Windows)."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            base = Path(appdata) / APP_NAME
        else:
            base = Path.home() / f".{APP_NAME}"
    else:
        base = Path.home() / f".{APP_NAME}"
    base.mkdir(parents=True, exist_ok=True)
    (base / "drafts").mkdir(parents=True, exist_ok=True)
    (base / "custom_forms").mkdir(parents=True, exist_ok=True)
    return base


def get_custom_forms_dir() -> Path:
    d = get_data_dir() / "custom_forms"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON safely via temp file + atomic replace to prevent corruption."""
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, path)


def _build_default_profile() -> Dict[str, Any]:
    return {
        "vessel_name": "",
        "imo_no": "",
        "flag": "",
        "call_sign": "",
        "port_of_registry": "",
        "gt": "",
        "nt": "",
        "master_name": "",
        "chief_officer_name": "",
        "chief_engineer_name": "",
        "default_port": "",
        "default_position": "",
        "default_voyage": "",
        "default_cargo": "",
        "default_cp_date": "",
        "default_to": "",
        "default_cc": "",
        "ship_tz_offset": get_system_tz_offset_str(),
        "ref_prefix": "LOP",
        "ref_counter": 1,
        "stamp_image_path": "",
        "auto_mode_enabled": True,
        "auto_fill_datetime": True,
        "export_clean_text": True,
        "auto_open_exported": True,
        "last_export_dir": "",
        "ai_settings": {
            "mode": "auto",  # auto | offline_builtin | local_ollama | online_gemini | online_openai
            "gemini_api_key": "",
            "gemini_model": "gemini-4-hydrogen",
            "openai_base_url": "https://api.openai.com/v1",
            "openai_api_key": "",
            "openai_model": "gpt-4o-mini",
            "ollama_url": "http://localhost:11434",
            "ollama_model": "gemma4",
            "timeout_sec": 30,
        },
        "window_geometry": {"width": 1340, "height": 860, "x": 60, "y": 30, "maximized": False},
    }


DEFAULT_PROFILE: Dict[str, Any] = _build_default_profile()


DEFAULT_WORKSPACE: Dict[str, Any] = {
    "last_form_code": "1.01",
    "last_tab_index": 0,
    "splitter_sizes": [350, 970],
    "forms_data": {},
    "last_saved_at": "",
}


def load_profile() -> Dict[str, Any]:
    path = get_data_dir() / "ship_profile.json"
    data = _build_default_profile()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded_ai = loaded.get("ai_settings")
                default_ai = dict(data.get("ai_settings", {}))
                data.update(loaded)
                if isinstance(loaded_ai, dict):
                    default_ai.update(loaded_ai)
                data["ai_settings"] = default_ai
        except Exception:
            pass
    return data


def save_profile(profile: Dict[str, Any]) -> None:
    path = get_data_dir() / "ship_profile.json"
    _atomic_write_json(path, profile)


def preview_next_ref_no(profile: Dict[str, Any], form_code: str) -> str:
    prefix = str(profile.get("ref_prefix", "LOP") or "LOP").strip().upper()
    if form_code == "1.01" and prefix == "LOP":
        prefix = "NOR"
    voy = "".join(ch for ch in str(profile.get("default_voyage", "") or "") if ch.isalnum())[:8]
    yr = datetime.now().strftime("%y")
    seq = int(profile.get("ref_counter", 1) or 1)
    if voy:
        return f"{prefix}-V{voy}-{seq:03d}"
    return f"{prefix}-{yr}-{seq:03d}"


def increment_ref_counter(profile: Dict[str, Any]) -> None:
    profile["ref_counter"] = int(profile.get("ref_counter", 1) or 1) + 1
    save_profile(profile)


def load_workspace() -> Dict[str, Any]:
    """Load last saved working session (open form, tab, splitter, and all edited form inputs)."""
    path = get_data_dir() / "workspace_state.json"
    data: Dict[str, Any] = {
        "last_form_code": DEFAULT_WORKSPACE["last_form_code"],
        "last_tab_index": DEFAULT_WORKSPACE["last_tab_index"],
        "splitter_sizes": list(DEFAULT_WORKSPACE["splitter_sizes"]),
        "forms_data": {},
        "last_saved_at": "",
    }
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
                if not isinstance(data.get("forms_data"), dict):
                    data["forms_data"] = {}
        except Exception:
            pass
    return data


def save_workspace(workspace: Dict[str, Any]) -> None:
    """Persist current working session so reopening restores exact last state."""
    path = get_data_dir() / "workspace_state.json"
    _atomic_write_json(path, workspace)


def load_custom_forms_manifest() -> List[Dict[str, Any]]:
    """Load metadata list of all user-added custom LOP forms."""
    path = get_custom_forms_dir() / "custom_forms.json"
    if not path.exists():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            return [x for x in loaded if isinstance(x, dict) and x.get("code")]
    except Exception:
        pass
    return []


def save_custom_forms_manifest(entries: List[Dict[str, Any]]) -> None:
    path = get_custom_forms_dir() / "custom_forms.json"
    _atomic_write_json(path, entries)


def get_custom_form_docx_path(code: str) -> Path:
    safe_code = "".join(ch if ch.isalnum() else "_" for ch in code)
    return get_custom_forms_dir() / f"custom_form_{safe_code}.docx"


def delete_custom_form_record(code: str) -> None:
    entries = load_custom_forms_manifest()
    kept = []
    for e in entries:
        if e.get("code") == code:
            docx_file = e.get("docx_filename", "")
            if docx_file:
                p = get_custom_forms_dir() / docx_file
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass
        else:
            kept.append(e)
    save_custom_forms_manifest(kept)
    fp = get_custom_form_docx_path(code)
    if fp.exists():
        try:
            fp.unlink()
        except Exception:
            pass


def list_drafts() -> List[Dict[str, Any]]:
    drafts_dir = get_data_dir() / "drafts"
    items: List[Dict[str, Any]] = []
    for p in sorted(drafts_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d["_filepath"] = str(p)
            items.append(d)
        except Exception:
            continue
    return items


def save_draft(
    form_code: str,
    form_title: str,
    values: Dict[str, Any],
    voyage: str = "",
    port: str = "",
    note: str = "",
    existing_path: str = "",
) -> str:
    drafts_dir = get_data_dir() / "drafts"
    now_str = datetime.now().strftime("%d/%b/%y %H:%M")
    if existing_path and os.path.exists(existing_path):
        target = Path(existing_path)
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_code = form_code.replace(".", "_")
        safe_port = "".join(ch if ch.isalnum() else "_" for ch in (port or "PORT"))[:20].strip("_")
        target = drafts_dir / f"Form_{safe_code}_{safe_port}_{stamp}.json"

    payload = {
        "form_code": form_code,
        "form_title": form_title,
        "voyage": voyage,
        "port": port,
        "note": note,
        "saved_at": now_str,
        "values": values,
    }
    _atomic_write_json(target, payload)
    return str(target)


def delete_draft(filepath: str) -> None:
    if filepath and os.path.exists(filepath):
        os.remove(filepath)


def backup_all_data(zip_path: str) -> int:
    """Export ship profile, workspace, custom forms, and drafts into a portable backup .zip."""
    data_dir = get_data_dir()
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(data_dir.rglob("*")):
            if p.is_file() and not p.name.endswith(".tmp"):
                arc = p.relative_to(data_dir).as_posix()
                zf.write(p, arc)
                count += 1
    return count


def restore_all_data(zip_path: str) -> int:
    """Restore ship profile, workspace, custom forms, and drafts from a backup .zip safely."""
    data_dir = get_data_dir().resolve()
    count = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (data_dir / info.filename).resolve()
            if not str(target).startswith(str(data_dir)):
                continue  # Zip-slip guard
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))
            count += 1
    return count


def get_updated_master_path() -> Path:
    """Writable user copy of the 68-form master library when updated with IMO rules."""
    return get_data_dir() / "master_library_updated.docx"


def has_updated_master() -> bool:
    p = get_updated_master_path()
    return p.exists() and p.stat().st_size > 10000


def reset_master_template_to_bundled() -> bool:
    p = get_updated_master_path()
    if p.exists():
        p.unlink()
        return True
    return False


def load_imo_update_log() -> Dict[str, Any]:
    path = get_data_dir() / "imo_update_log.json"
    if path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {"applied_rules": {}, "last_checked": "", "last_updated": ""}


def save_imo_update_log(log_data: Dict[str, Any]) -> None:
    path = get_data_dir() / "imo_update_log.json"
    _atomic_write_json(path, log_data)


def load_external_imo_rules() -> List[Dict[str, Any]]:
    path = get_data_dir() / "external_imo_rules.json"
    if path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return [x for x in d if isinstance(x, dict) and x.get("id")]
        except Exception:
            pass
    return []


def save_external_imo_rules(rules: List[Dict[str, Any]]) -> None:
    path = get_data_dir() / "external_imo_rules.json"
    _atomic_write_json(path, rules)
