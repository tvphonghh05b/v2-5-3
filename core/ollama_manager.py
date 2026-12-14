import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.storage import (
    APP_VERSION,
    get_app_install_dir,
    get_default_ollama_models_dir,
    get_embedded_ollama_dir,
)


OLLAMA_WIN_ZIP_URL = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"


class TransferCancelledError(Exception):
    """Raised when the user explicitly cancels an active download or model pull."""
    pass

# Curated local offline models with practical PC RAM guidance
RECOMMENDED_OLLAMA_MODELS: List[Tuple[str, str, str]] = [
    ("qwen3-coder:8b", "Lập trình & Viết phần mềm nhanh (Khuyên dùng cho máy 16 GB RAM)", "~5.2 GB"),
    ("gemma4", "Đa năng, Kỹ thuật máy móc & Dịch Anh ↔ Việt mượt (16–24 GB RAM)", "~7–10 GB"),
    ("qwen2.5:7b", "Tiếng Việt tốt, Dịch đoạn văn & Hỏi đáp nhẹ (8–16 GB RAM)", "~4.7 GB"),
    ("phi4", "Suy luận kỹ thuật, Toán học & Code gọn nhẹ (16 GB RAM)", "~9.1 GB"),
    ("deepseek-r1:8b", "Phân tích logic sâu & Chẩn đoán sự cố (16 GB RAM)", "~4.9 GB"),
    ("qwen3-coder:30b", "Lập trình chuyên sâu đa tệp cao cấp (32 GB RAM / 24 GB GPU)", "~18.5 GB"),
    ("qwen2.5-coder:32b", "Viết code & tái cấu trúc dự án lớn (32–48 GB RAM)", "~19.8 GB"),
    ("nomic-embed-text", "Model tạo Vector nhỏ gọn cho tìm kiếm ngữ nghĩa", "~0.3 GB"),
]


def _host_from_base_url(base_url: str) -> str:
    u = (base_url or "http://127.0.0.1:11434").strip()
    if "://" not in u:
        u = "http://" + u
    parsed = urllib.parse.urlparse(u)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 11434
    return f"{host}:{port}"


def _open_url(req: urllib.request.Request, settings: Dict[str, Any], timeout: int = 30):
    """Open external download URLs honoring configured HTTP/HTTPS proxy while bypassing localhost."""
    url = req.full_url if hasattr(req, "full_url") else str(req)
    low = url.lower()
    is_local = "://localhost" in low or "://127.0.0.1" in low or "://[::1]" in low
    pcfg = settings.get("proxy") or {}
    if not is_local and pcfg.get("enabled") and str(pcfg.get("url", "") or "").strip():
        p_url = str(pcfg.get("url")).strip()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": p_url, "https": p_url})
        )
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


class EmbeddedOllamaManager:
    """
    Manages an embedded/bundled Ollama runtime directly inside Personal AI Studio:
    - Auto-discovers bundled (<app>/ollama/ollama.exe), app-embedded (%APPDATA%/.../ollama_runtime/ollama.exe),
      or system-installed Ollama.
    - Starts and stops `ollama serve` silently in the background (no console window) with custom OLLAMA_MODELS folder.
    - Downloads or imports offline `ollama-windows-amd64.zip` directly into the software.
    - Lists, pulls (with live byte progress), deletes, and creates custom models via Ollama REST API.
    """

    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None
        self._log_file = None
        self._lock = threading.Lock()
        self._managed_exe: str = ""
        self._active_resp_lock = threading.Lock()
        self._active_resp = None

    def find_ollama_executable(self, settings: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
        """
        Return (exe_path, source_label) or ("", "") if not installed yet.
        Priority: Custom Path -> Bundled inside App folder -> App Embedded Runtime -> Windows LocalAppData -> System PATH.
        """
        exe_names = ["ollama.exe", "ollama"] if os.name == "nt" else ["ollama", "ollama.exe"]
        ol_cfg = (settings or {}).get("ollama") or {}

        # 1. Explicit custom path
        custom_p = str(ol_cfg.get("custom_exe_path", "") or "").strip()
        if custom_p and os.path.isfile(custom_p):
            return os.path.abspath(custom_p), "Custom Path"

        # 2. Bundled directly inside application install directory (<app_dir>/ollama/ollama.exe)
        app_dir = get_app_install_dir()
        for nm in exe_names:
            for cand in (app_dir / "ollama" / nm, app_dir / "ollama" / "bin" / nm):
                if cand.is_file():
                    return str(cand), "Bundled in App"

        # 3. Embedded runtime inside %APPDATA%\PersonalAIStudio\ollama_runtime
        emb_dir = get_embedded_ollama_dir()
        for nm in exe_names:
            for cand in (emb_dir / nm, emb_dir / "bin" / nm):
                if cand.is_file():
                    return str(cand), "Embedded Runtime"
        # Check one level deeper in case zip extracted a versioned subfolder
        try:
            for sub in emb_dir.iterdir():
                if sub.is_dir():
                    for nm in exe_names:
                        c = sub / nm
                        if c.is_file():
                            return str(c), "Embedded Runtime"
        except Exception:
            pass

        # 4. Standard Windows Ollama user install location
        if os.name == "nt":
            local_app = os.environ.get("LOCALAPPDATA", "")
            if local_app:
                win_def = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
                if win_def.is_file():
                    return str(win_def), "System Install"

        # 5. System PATH
        found_path = shutil.which("ollama")
        if found_path and os.path.isfile(found_path):
            return os.path.abspath(found_path), "System PATH"

        return "", ""

    def get_active_models_dir(self, settings: Optional[Dict[str, Any]] = None) -> str:
        ol_cfg = (settings or {}).get("ollama") or {}
        custom = str(ol_cfg.get("models_dir", "") or "").strip()
        if custom:
            os.makedirs(custom, exist_ok=True)
            return custom
        return str(get_default_ollama_models_dir())

    def is_managed_process_alive(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def check_server_status(self, base_url: str = "http://localhost:11434", timeout: float = 1.5) -> Tuple[bool, str]:
        """Check whether Ollama HTTP server is responsive and return (running, version_str)."""
        url = (base_url or "http://localhost:11434").strip().rstrip("/")
        try:
            req = urllib.request.Request(f"{url}/api/version", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return True, str(data.get("version", "ready"))
        except Exception:
            return False, ""

    def start_server(
        self,
        settings: Dict[str, Any],
        wait_seconds: float = 10.0,
    ) -> Tuple[bool, str]:
        """Start `ollama serve` silently in background if not already running."""
        ol_cfg = settings.get("ollama") or {}
        base_url = str(ol_cfg.get("base_url", "http://localhost:11434") or "http://localhost:11434").strip().rstrip("/")

        running, ver = self.check_server_status(base_url, timeout=1.2)
        if running:
            tag = "Embedded" if self.is_managed_process_alive() else "External/System"
            return True, f"Ollama đang chạy ({tag}, v{ver}) tại {base_url}."

        exe_path, source = self.find_ollama_executable(settings)
        if not exe_path:
            return False, "Chưa tìm thấy ollama.exe. Hãy bấm 'Tải & Tích hợp Ollama vào App' hoặc 'Nạp từ .ZIP'."

        env = os.environ.copy()
        env["OLLAMA_HOST"] = _host_from_base_url(base_url)

        # Configure OLLAMA_MODELS: always use custom dir if set, or app-owned dir for Bundled/Embedded runtime
        custom_mdir = str(ol_cfg.get("models_dir", "") or "").strip()
        if custom_mdir:
            os.makedirs(custom_mdir, exist_ok=True)
            env["OLLAMA_MODELS"] = custom_mdir
        elif source in ("Bundled in App", "Embedded Runtime"):
            env["OLLAMA_MODELS"] = str(get_default_ollama_models_dir())

        creation_flags = 0
        if os.name == "nt":
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        log_path = get_embedded_ollama_dir() / "ollama_server.log"
        with self._lock:
            try:
                self._log_file = open(log_path, "a", encoding="utf-8", errors="replace")
                self._proc = subprocess.Popen(
                    [exe_path, "serve"],
                    cwd=os.path.dirname(exe_path),
                    env=env,
                    stdout=self._log_file,
                    stderr=subprocess.STDOUT,
                    creationflags=creation_flags,
                )
                self._managed_exe = exe_path
            except Exception as exc:
                if self._log_file:
                    try:
                        self._log_file.close()
                    except Exception:
                        pass
                    self._log_file = None
                return False, f"Không thể khởi chạy {exe_path}: {exc}"

        deadline = time.time() + max(2.0, wait_seconds)
        while time.time() < deadline:
            ok, ver = self.check_server_status(base_url, timeout=1.0)
            if ok:
                return True, f"Đã khởi động Ollama ({source}, v{ver}) chạy ngầm trong phần mềm."
            with self._lock:
                if self._proc is not None and self._proc.poll() is not None:
                    code = self._proc.returncode
                    return False, f"Tiến trình Ollama thoát sớm (mã lỗi {code}). Kiểm tra log: {log_path}"
            time.sleep(0.35)

        return False, f"Đã gọi {exe_path} nhưng chưa thấy phản hồi tại {base_url} sau {int(wait_seconds)}s."

    def stop_server(self) -> Tuple[bool, str]:
        """Gracefully stop the background `ollama serve` child process spawned by this software."""
        with self._lock:
            proc = self._proc
            self._proc = None
            lf = self._log_file
            self._log_file = None

        if proc is None:
            return False, "Không có tiến trình Ollama nội bộ nào đang do phần mềm quản lý."

        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
        except Exception as exc:
            return False, f"Lỗi khi dừng Ollama: {exc}"
        finally:
            if lf:
                try:
                    lf.close()
                except Exception:
                    pass
        return True, "Đã dừng tiến trình Ollama nội bộ an toàn."

    # ----------------------------------------------------------
    # RUNTIME INSTALLATION (OFFLINE ZIP OR ONLINE DOWNLOAD)
    # ----------------------------------------------------------
    def install_runtime_from_zip(
        self,
        zip_path: str,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """Extract an official `ollama-windows-amd64.zip` safely into %APPDATA%\\PersonalAIStudio\\ollama_runtime."""
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"Không tìm thấy tệp ZIP: {zip_path}")

        self.stop_server()
        target_dir = get_embedded_ollama_dir().resolve()
        extracted = 0

        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [info for info in zf.infolist() if not info.is_dir()]
            total = max(1, len(members))
            for idx, info in enumerate(members, start=1):
                if cancel_event and cancel_event.is_set():
                    raise TransferCancelledError("Đã hủy giải nén Ollama theo yêu cầu.")
                dest = (target_dir / info.filename).resolve()
                if not str(dest).startswith(str(target_dir)):
                    continue  # Zip-slip guard
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(dest, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, length=262144)
                extracted += 1
                if progress_cb and (idx % 5 == 0 or idx == total):
                    progress_cb(idx, total, f"Đang giải nén ({idx}/{total}): {os.path.basename(info.filename)}")

        exe_path, source = self.find_ollama_executable({})
        if not exe_path:
            raise ValueError(
                "Không tìm thấy tệp 'ollama.exe' bên trong file ZIP này. "
                "Vui lòng chọn đúng gói 'ollama-windows-amd64.zip' từ trang phát hành Ollama."
            )
        return {"exe_path": exe_path, "source": source, "files_extracted": extracted}


    def _set_active_resp(self, resp) -> None:
        with self._active_resp_lock:
            self._active_resp = resp

    def abort_active_transfer(self) -> None:
        """Immediately close any active HTTP response stream so a cancelled download stops at once."""
        with self._active_resp_lock:
            resp = self._active_resp
            self._active_resp = None
        if resp is not None:
            try:
                raw_fp = getattr(resp, "fp", None)
                if raw_fp is not None:
                    raw_sock = getattr(raw_fp, "raw", None)
                    if raw_sock is not None:
                        try:
                            raw_sock.close()
                        except Exception:
                            pass
                resp.close()
            except Exception:
                pass

    @staticmethod
    def _download_state_file() -> str:
        from core.storage import get_data_dir
        return str(get_data_dir() / "download_state.json")

    @staticmethod
    def get_runtime_part_path() -> str:
        from core.storage import get_data_dir
        part_dir = get_data_dir() / "downloads"
        part_dir.mkdir(parents=True, exist_ok=True)
        return str(part_dir / "ollama-windows-amd64.zip.part")

    def load_download_state(self) -> Dict[str, Any]:
        fp = self._download_state_file()
        data: Dict[str, Any] = {}
        if os.path.exists(fp):
            try:
                loaded = json.loads(open(fp, "r", encoding="utf-8").read())
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
        # Always synchronize runtime downloaded size with ACTUAL bytes present on disk!
        rt = data.get("runtime")
        part_zip = self.get_runtime_part_path()
        if isinstance(rt, dict):
            p_path = str(rt.get("part_path") or part_zip)
            if os.path.isfile(p_path):
                actual_sz = os.path.getsize(p_path)
                rt["downloaded"] = actual_sz
                rt["part_path"] = p_path
                if actual_sz <= 0:
                    data.pop("runtime", None)
            else:
                data.pop("runtime", None)
        elif os.path.isfile(part_zip) and os.path.getsize(part_zip) > 0:
            data["runtime"] = {
                "url": OLLAMA_WIN_ZIP_URL,
                "downloaded": os.path.getsize(part_zip),
                "total": 0,
                "part_path": part_zip,
            }
        return data

    def save_download_state(self, state: Dict[str, Any]) -> None:
        fp = self._download_state_file()
        try:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            tmp = fp + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2, ensure_ascii=False)
            os.replace(tmp, fp)
        except Exception:
            pass

    def clear_download_state(self, kind: str = "") -> None:
        st = self.load_download_state()
        if not kind:
            st = {}
        else:
            st.pop(kind, None)
        self.save_download_state(st)

    def cancel_and_cleanup_downloads(self, remove_part_file: bool = True) -> None:
        """Abort active stream, wipe saved resume checkpoints, and remove partial runtime file."""
        self.abort_active_transfer()
        if remove_part_file:
            part_zip = self.get_runtime_part_path()
            if os.path.exists(part_zip):
                try:
                    os.remove(part_zip)
                except Exception:
                    pass
        self.save_download_state({})

    def download_and_install_runtime(
        self,
        settings: Dict[str, Any],
        download_url: str = OLLAMA_WIN_ZIP_URL,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """
        Download official Windows Ollama ZIP with real-time checkpointing (flushed to disk
        every ~0.5s & immediately on disconnect) and HTTP Range resume from exact present bytes.
        If user cancels via cancel_event, aborts immediately, cleans partial state, and raises TransferCancelledError.
        """
        import re as _re
        part_zip = self.get_runtime_part_path()
        prev_rt = (self.load_download_state().get("runtime") or {})
        total_bytes = int(prev_rt.get("total") or 0)
        downloaded = os.path.getsize(part_zip) if os.path.isfile(part_zip) else 0

        def _persist_rt(err_msg: str = "") -> None:
            st = self.load_download_state()
            actual_d = os.path.getsize(part_zip) if os.path.isfile(part_zip) else downloaded
            st["runtime"] = {
                "url": download_url,
                "downloaded": actual_d,
                "total": total_bytes,
                "part_path": part_zip,
                "updated_at": time.strftime("%H:%M:%S"),
                "last_error": err_msg,
            }
            self.save_download_state(st)

        if cancel_event and cancel_event.is_set():
            self.cancel_and_cleanup_downloads(remove_part_file=True)
            raise TransferCancelledError("Đã hủy tải Ollama Engine.")

        # If existing .part file already reached known total_bytes, go straight to extract!
        need_download = not (total_bytes > 0 and downloaded >= total_bytes and os.path.isfile(part_zip))

        if need_download:
            headers = {"User-Agent": f"PersonalAIStudio/{APP_VERSION}"}
            mode = "wb"
            if downloaded > 0:
                headers["Range"] = f"bytes={downloaded}-"
                mode = "ab"
            req = urllib.request.Request(download_url, headers=headers)
            try:
                resp = _open_url(req, settings, timeout=35)
                self._set_active_resp(resp)
                try:
                    status_code = getattr(resp, "status", 200)
                    if status_code == 200 and downloaded > 0:
                        # Server ignored Range header -> restart cleanly from byte 0
                        downloaded = 0
                        mode = "wb"

                    cr = str(resp.headers.get("Content-Range") or "")
                    m_cr = _re.search(r"/(\d+)\s*$", cr)
                    cl = int(resp.headers.get("Content-Length") or 0)
                    if m_cr:
                        total_bytes = int(m_cr.group(1))
                    elif status_code == 206 and cl > 0:
                        total_bytes = downloaded + cl
                    elif cl > 0:
                        total_bytes = cl

                    _persist_rt()
                    with open(part_zip, mode) as out_f:
                        last_save_t = 0.0
                        while True:
                            if cancel_event and cancel_event.is_set():
                                raise TransferCancelledError("Đã hủy tải Ollama Engine.")
                            chunk = resp.read(65536)
                            if cancel_event and cancel_event.is_set():
                                raise TransferCancelledError("Đã hủy tải Ollama Engine.")
                            if not chunk:
                                out_f.flush()
                                if total_bytes > 0 and downloaded < total_bytes:
                                    raise ConnectionError(
                                        f"Mạng bị ngắt tại {downloaded/(1024*1024):.1f} / {total_bytes/(1024*1024):.1f} MB"
                                    )
                                break
                            out_f.write(chunk)
                            downloaded += len(chunk)
                            now_t = time.monotonic()
                            if now_t - last_save_t >= 0.6:
                                last_save_t = now_t
                                out_f.flush()
                                _persist_rt()
                            if progress_cb:
                                mb_d = downloaded / (1024 * 1024)
                                if total_bytes > 0:
                                    mb_t = total_bytes / (1024 * 1024)
                                    pct = min(100, int((downloaded / total_bytes) * 100))
                                    progress_cb(
                                        int(downloaded / 1024),
                                        int(total_bytes / 1024),
                                        f"Đang tải Ollama Engine: {mb_d:.1f} / {mb_t:.1f} MB ({pct}%)",
                                    )
                                else:
                                    progress_cb(0, 0, f"Đang tải Ollama Engine: {mb_d:.1f} MB...")
                        out_f.flush()
                finally:
                    self._set_active_resp(None)
                    try:
                        resp.close()
                    except Exception:
                        pass
            except urllib.error.HTTPError as he:
                if cancel_event and cancel_event.is_set():
                    self.cancel_and_cleanup_downloads(remove_part_file=True)
                    raise TransferCancelledError("Đã hủy tải Ollama Engine.")
                if he.code == 416 and downloaded > 0:
                    # Already downloaded completely on disk
                    pass
                else:
                    _persist_rt(f"HTTP {he.code}: {he.reason}")
                    raise ConnectionError(
                        f"Lỗi mạng HTTP {he.code} (đã lưu {downloaded/(1024*1024):.1f} MB để Resume)."
                    ) from he
            except TransferCancelledError:
                self.cancel_and_cleanup_downloads(remove_part_file=True)
                raise
            except Exception as exc:
                if cancel_event and cancel_event.is_set():
                    self.cancel_and_cleanup_downloads(remove_part_file=True)
                    raise TransferCancelledError("Đã hủy tải Ollama Engine.")
                _persist_rt(str(exc))
                mb_d = (os.path.getsize(part_zip) if os.path.isfile(part_zip) else downloaded) / (1024 * 1024)
                tot_s = f" / {total_bytes/(1024*1024):.1f} MB" if total_bytes > 0 else ""
                raise ConnectionError(
                    f"Mất kết nối mạng (đã giữ nguyên {mb_d:.1f}{tot_s} để tiếp tục tải): {exc}"
                ) from exc

        if cancel_event and cancel_event.is_set():
            self.cancel_and_cleanup_downloads(remove_part_file=True)
            raise TransferCancelledError("Đã hủy cài đặt Ollama Engine.")

        res = self.install_runtime_from_zip(part_zip, progress_cb=progress_cb, cancel_event=cancel_event)
        try:
            os.remove(part_zip)
        except Exception:
            pass
        self.clear_download_state("runtime")
        return res

    # ----------------------------------------------------------
    # MODEL MANAGEMENT VIA OLLAMA REST API (/api/tags, /api/pull, /api/delete, /api/create)
    # ----------------------------------------------------------
    def list_models_detailed(self, base_url: str = "http://localhost:11434", timeout: int = 4) -> List[Dict[str, Any]]:
        url = (base_url or "http://localhost:11434").strip().rstrip("/")
        req = urllib.request.Request(f"{url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out: List[Dict[str, Any]] = []
        for m in data.get("models") or []:
            details = m.get("details") or {}
            sz_bytes = int(m.get("size") or 0)
            mod_raw = str(m.get("modified_at") or "")
            out.append({
                "name": str(m.get("name", "")).strip(),
                "size_gb": round(sz_bytes / (1024 ** 3), 2),
                "param_size": str(details.get("parameter_size", "") or ""),
                "quantization": str(details.get("quantization_level", "") or ""),
                "family": str(details.get("family", "") or ""),
                "modified_at": mod_raw[:16].replace("T", " "),
            })
        return out

    def pull_model(
        self,
        base_url: str,
        model_name: str,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """
        Pull a model into local Ollama with real-time checkpointing up to the exact present
        downloaded byte on network loss, and immediate clean abort on user cancel.
        """
        mname = (model_name or "").strip()
        if not mname:
            raise ValueError("Vui lòng nhập tên model Ollama cần tải (vd: qwen3-coder:8b, gemma4).")

        url = (base_url or "http://localhost:11434").strip().rstrip("/")
        payload = json.dumps({"name": mname, "stream": True}).encode("utf-8")
        last_status = ""
        last_completed = 0
        last_total = 0

        prev_st = (self.load_download_state().get("model_pull") or {})
        if prev_st.get("model") == mname:
            last_completed = int(prev_st.get("completed") or 0)
            last_total = int(prev_st.get("total") or 0)
            last_status = str(prev_st.get("status") or "")

        def _persist_pull(interrupted: bool = False, err_msg: str = "") -> None:
            st = self.load_download_state()
            st["model_pull"] = {
                "model": mname,
                "base_url": url,
                "status": last_status,
                "completed": last_completed,
                "total": last_total,
                "interrupted": interrupted,
                "updated_at": time.strftime("%H:%M:%S"),
                "last_error": err_msg,
            }
            self.save_download_state(st)

        if cancel_event and cancel_event.is_set():
            self.clear_download_state("model_pull")
            raise TransferCancelledError(f"Đã hủy tải model '{mname}'.")

        req = urllib.request.Request(
            f"{url}/api/pull",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        finished_clean = False
        last_save_t = 0.0
        try:
            resp = urllib.request.urlopen(req, timeout=60)
            self._set_active_resp(resp)
            try:
                for raw_line in resp:
                    if cancel_event and cancel_event.is_set():
                        raise TransferCancelledError(f"Đã hủy tải model '{mname}'.")
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except Exception:
                        continue
                    if ev.get("error"):
                        raise ConnectionError(str(ev["error"]))
                    status = str(ev.get("status", "") or "")
                    if status:
                        last_status = status
                    if ev.get("total") is not None:
                        ev_tot = int(ev.get("total") or 0)
                        ev_comp = int(ev.get("completed") or 0)
                        if ev_tot > 0:
                            last_total = ev_tot
                            last_completed = ev_comp

                    now_t = time.monotonic()
                    if now_t - last_save_t >= 0.6:
                        last_save_t = now_t
                        _persist_pull(interrupted=False)

                    if progress_cb:
                        if last_total > 0:
                            mb_c = last_completed / (1024 * 1024)
                            mb_t = last_total / (1024 * 1024)
                            pct = min(100, int((last_completed / last_total) * 100))
                            progress_cb(
                                int(last_completed / 1024),
                                int(last_total / 1024),
                                f"{mname}: {last_status} ({mb_c:.1f} / {mb_t:.1f} MB — {pct}%)",
                            )
                        else:
                            progress_cb(0, 0, f"{mname}: {last_status}")

                    if last_status.lower() == "success":
                        finished_clean = True
            finally:
                self._set_active_resp(None)
                try:
                    resp.close()
                except Exception:
                    pass

            if not finished_clean:
                raise ConnectionError("Luồng tải model bị ngắt trước khi hoàn tất.")
        except TransferCancelledError:
            self.clear_download_state("model_pull")
            raise
        except Exception as exc:
            if cancel_event and cancel_event.is_set():
                self.clear_download_state("model_pull")
                raise TransferCancelledError(f"Đã hủy tải model '{mname}'.")
            _persist_pull(interrupted=True, err_msg=str(exc))
            mb_c = last_completed / (1024 * 1024)
            mb_t = last_total / (1024 * 1024)
            sz_txt = f" ({mb_c:.1f} / {mb_t:.1f} MB)" if last_total > 0 else (f" ({mb_c:.1f} MB)" if mb_c > 0 else "")
            raise ConnectionError(f"Mạng yếu/mất kết nối khi tải '{mname}'{sz_txt}: {exc}") from exc

        self.clear_download_state("model_pull")
        return {"model": mname, "status": last_status or "success"}

    def delete_model(self, base_url: str, model_name: str) -> None:
        mname = (model_name or "").strip()
        if not mname:
            return
        url = (base_url or "http://localhost:11434").strip().rstrip("/")
        payload = json.dumps({"name": mname}).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/api/delete",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="DELETE",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()

    def create_custom_model_from_kb(
        self,
        base_url: str,
        new_model_name: str,
        base_model: str,
        kb,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> Dict[str, Any]:
        """Build a personalized Ollama model via POST /api/create embedding your Q&A knowledge rules."""
        target = (new_model_name or "").strip().lower().replace(" ", "-")
        base_m = (base_model or "").strip()
        if not target or not base_m:
            raise ValueError("Cần nhập Tên Model mới và Model nền (Base Model).")

        # Gather enabled Q&A rules from LocalKnowledgeBase
        qa_rules: List[str] = []
        with kb._connect() as conn:
            rows = conn.execute(
                """SELECT q.question, q.answer
                   FROM qa_pairs q JOIN documents d ON d.id = q.doc_id
                   WHERE d.enabled = 1 ORDER BY q.id LIMIT 40"""
            ).fetchall()
            for idx, r in enumerate(rows, start=1):
                qa_rules.append(f"{idx}. Q: {r['question']} -> A: {r['answer']}")

        sys_prompt = (
            "You are the user's Personal Offline AI Assistant inside Personal AI Studio, "
            "specialized in software coding, technical engineering, and maritime documentation.\n"
        )
        if qa_rules:
            sys_prompt += "\nAlways obey these verified custom Q&A rules from your owner:\n" + "\n".join(qa_rules)

        url = (base_url or "http://localhost:11434").strip().rstrip("/")
        payload = json.dumps({
            "model": target,
            "from": base_m,
            "system": sys_prompt,
            "parameters": {"temperature": 0.25},
            "stream": True,
        }).encode("utf-8")

        req = urllib.request.Request(
            f"{url}/api/create",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        last_status = ""
        with urllib.request.urlopen(req, timeout=180) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("error"):
                    raise RuntimeError(str(ev["error"]))
                last_status = str(ev.get("status", "") or "")
                if progress_cb:
                    progress_cb(0, 0, f"Đang tạo model '{target}': {last_status}")
        return {"model": target, "base_model": base_m, "qa_count": len(qa_rules), "status": last_status or "success"}
