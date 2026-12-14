import json
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


APP_NAME = "PersonalAIStudio"
APP_VERSION = "2.5.3"


def resource_path(relative_path: str) -> str:
    """Resolve bundled asset paths for both source runs and PyInstaller builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base_dir = sys._MEIPASS
    else:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)


def get_data_dir() -> Path:
    """Return persistent user data directory (%APPDATA%\\PersonalAIStudio on Windows)."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / APP_NAME) if appdata else (Path.home() / f".{APP_NAME}")
    else:
        base = Path.home() / f".{APP_NAME}"
    base.mkdir(parents=True, exist_ok=True)
    (base / "sessions").mkdir(parents=True, exist_ok=True)
    (base / "exports").mkdir(parents=True, exist_ok=True)
    return base


def get_kb_db_path() -> Path:
    return get_data_dir() / "knowledge_base.sqlite3"


def get_app_install_dir() -> Path:
    """Return directory containing the running .exe (PyInstaller) or app.py (source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).resolve()


def get_embedded_ollama_dir() -> Path:
    d = get_data_dir() / "ollama_runtime"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_default_ollama_models_dir() -> Path:
    d = get_data_dir() / "ollama_models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def default_settings() -> Dict[str, Any]:
    return {
        "active_provider": "auto",  # auto | gemini | claude | openai | ollama | offline_builtin
        "work_mode": "software_builder",  # software_builder | technical_engineer | general_expert
        "use_kb_rag": True,
        "auto_sync_ai_data": True,
        "rag_top_k": 5,
        "timeout_sec": 60,
        "temperature": 0.25,
        "gemini": {
            "api_key": "",
            "model": "gemini-4-neon",
        },
        "claude": {
            "api_key": "",
            "model": "claude-opus-5-5",
            "base_url": "https://api.anthropic.com/v1/messages",
        },
        "openai": {
            "base_url": "https://api.openai.com/v1",
            "api_key": "",
            "model": "gpt-6.2-sol",
        },
        "ollama": {
            "base_url": "http://localhost:11434",
            "model": "qwen3-coder:8b",
            "auto_start": True,
            "stop_on_exit": True,
            "models_dir": "",
            "custom_exe_path": "",
        },
        "proxy": {
            "enabled": False,
            "url": "",
        },
        "updater": {
            "github_repo": "tvphonghh05b/Personal-AI-Studio",
            "auto_check_on_start": True,
        },
        "last_export_dir": "",
        "window_geometry": {"width": 1280, "height": 760, "x": 30, "y": 20, "maximized": False},
    }


def load_settings() -> Dict[str, Any]:
    path = get_data_dir() / "settings.json"
    data = default_settings()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for k in ("gemini", "claude", "openai", "ollama", "proxy", "updater", "window_geometry"):
                    if isinstance(loaded.get(k), dict):
                        merged = dict(data[k])
                        merged.update(loaded[k])
                        loaded[k] = merged
                data.update(loaded)
        except Exception:
            pass
    return data


def save_settings(settings: Dict[str, Any]) -> None:
    path = get_data_dir() / "settings.json"
    _atomic_write_json(path, settings)


def load_workspace_state() -> Dict[str, Any]:
    path = get_data_dir() / "workspace_state.json"
    default_ws = {
        "active_tab": 0,
        "splitter_sizes": [470, 750],
        "chat_history": [],
        "project_name": "MySoftwareProject",
        "project_files": {},
        "last_saved_at": "",
    }
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                default_ws.update(loaded)
        except Exception:
            pass
    return default_ws


def save_workspace_state(ws: Dict[str, Any]) -> None:
    ws = dict(ws)
    ws["last_saved_at"] = datetime.now().strftime("%d/%b/%y %H:%M:%S")
    path = get_data_dir() / "workspace_state.json"
    _atomic_write_json(path, ws)


def list_saved_sessions() -> List[Dict[str, Any]]:
    sdir = get_data_dir() / "sessions"
    items: List[Dict[str, Any]] = []
    for p in sorted(sdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d["_filepath"] = str(p)
            items.append(d)
        except Exception:
            continue
    return items


def save_session_snapshot(
    title: str,
    work_mode: str,
    project_name: str,
    chat_history: List[Dict[str, str]],
    project_files: Dict[str, str],
) -> str:
    sdir = get_data_dir() / "sessions"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = "".join(c if c.isalnum() else "_" for c in (title or "Session"))[:28].strip("_") or "Session"
    target = sdir / f"{safe}_{stamp}.json"
    payload = {
        "title": title or project_name or "Untitled Session",
        "work_mode": work_mode,
        "project_name": project_name,
        "file_count": len(project_files),
        "msg_count": len(chat_history),
        "saved_at": datetime.now().strftime("%d/%b/%y %H:%M"),
        "chat_history": chat_history,
        "project_files": project_files,
    }
    _atomic_write_json(target, payload)
    return str(target)


def delete_session_snapshot(filepath: str) -> None:
    if filepath and os.path.exists(filepath):
        os.remove(filepath)


def backup_studio_data(zip_path: str) -> int:
    """Export all settings, workspace, saved sessions, and SQLite Knowledge Base into a backup .zip."""
    data_dir = get_data_dir()
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(data_dir.rglob("*")):
            rel_parts = p.relative_to(data_dir).parts
            if rel_parts and rel_parts[0] in ("ollama_runtime", "ollama_models"):
                continue
            if p.is_file() and not p.name.endswith((".tmp", "-wal", "-shm", "-journal")):
                arc = p.relative_to(data_dir).as_posix()
                zf.write(p, arc)
                count += 1
    return count


def restore_studio_data(zip_path: str) -> int:
    data_dir = get_data_dir().resolve()
    count = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (data_dir / info.filename).resolve()
            if not str(target).startswith(str(data_dir)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))
            count += 1
    return count
