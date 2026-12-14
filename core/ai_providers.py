import base64
import json
import mimetypes
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.project_parser import extract_project_files, generate_windows_build_bundle


PROVIDER_CHOICES: List[Tuple[str, str]] = [
    ("auto", "Auto Hybrid (Cloud AI → Local Ollama → Offline Built-in)"),
    ("gemini", "Google Gemini API (Online)"),
    ("claude", "Anthropic Claude API (Online)"),
    ("openai", "OpenAI / DeepSeek / LM Studio / Proxy API"),
    ("ollama", "Local Offline LLM — Ollama (localhost:11434)"),
    ("offline_builtin", "Built-in Offline Software & RAG Engine (Zero Setup)"),
]

WORK_MODES: List[Tuple[str, str]] = [
    ("software_builder", "Software & Code Builder (Tạo phần mềm đa tệp + Setup EXE)"),
    ("technical_engineer", "Technical & Machinery Engineer (Kỹ thuật máy móc / Tài liệu RAG)"),
    ("general_expert", "General AI & Document Expert (Trợ lý tổng hợp & Soạn thảo)"),
]

GEMINI_MODELS = [
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

CLAUDE_MODELS = [
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-opus-4-6",
    "claude-sonnet-4-6",
]

OPENAI_MODELS = [
    "gpt-6.2-sol",
    "gpt-6.3-astra",
    "deepseek-chat",
    "deepseek-reasoner",
    "gpt-4o-mini",
]

OLLAMA_MODELS = [
    "qwen3-coder:30b",
    "qwen2.5-coder:32b",
    "qwen3-coder:8b",
    "gemma4",
    "phi4",
    "llama3.1",
]


def build_system_prompt(work_mode: str, has_rag: bool) -> str:
    rag_note = (
        "\n\nUSER'S LOADED DATA (LOCAL KNOWLEDGE BASE / RAG) IS PROVIDED BELOW. "
        "ALWAYS prioritize facts, Custom Q&A standard answers ([CUSTOM Q&A (PRIORITY)]), specifications, part numbers, "
        "tables, and code from the provided [Source N: ...] excerpts, and cite exact source filenames/locations."
        if has_rag
        else ""
    )

    if work_mode == "software_builder":
        return (
            "You are a Principal Software Architect & Full-Stack Desktop/Mobile Engineer inside Personal AI Studio.\n"
            "When asked to build software, write code, or modify an application:\n"
            "1. Provide a concise architecture overview in the user's language (Vietnamese or English).\n"
            "2. Output EVERY source file completely (no '... rest of code' placeholders) using this EXACT multi-file format so the Studio IDE automatically loads all files into the Project Tree:\n\n"
            "### FILE: path/to/filename.ext\n"
            "```language\n"
            "<complete runnable code here>\n"
            "```\n\n"
            "3. Include `requirements.txt` or `.csproj` / `package.json`, `README.md`, and when building Windows desktop apps include `installer.iss` (Inno Setup) and `.github/workflows/build-windows.yml` so the user can compile both Portable `.exe` and Setup Installer `.exe` automatically on GitHub Actions.\n"
            "4. Write clean, production-ready code with proper error handling and persistent settings."
            + rag_note
        )
    if work_mode == "technical_engineer":
        return (
            "You are a Senior Chief Engineer & Industrial/Marine Machinery Specialist inside Personal AI Studio.\n"
            "Provide clear, structured, safety-first technical diagnosis, step-by-step troubleshooting, "
            "maintenance checklists, engineering calculations (with units), and spare-part inspection checks.\n"
            "Match the user's language (Vietnamese or English). Never fabricate exact OEM torque/clearance numbers "
            "if they are not in the attached manual/Knowledge Base — clearly flag values that must be verified in the OEM manual."
            + rag_note
        )
    return (
        "You are an intelligent, concise, and versatile Personal AI Assistant running inside Personal AI Studio.\n"
        "Respond clearly in the user's language (Vietnamese or English). If writing code, use `### FILE: filename.ext` "
        "followed by fenced code blocks so the user can export it immediately."
        + rag_note
    )


def _encode_image_file(image_path: str) -> Tuple[str, str]:
    mime, _ = mimetypes.guess_type(image_path)
    if not mime or not mime.startswith("image/"):
        mime = "image/png"
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return mime, b64


def detect_ollama_models(base_url: str = "http://localhost:11434", timeout: int = 3) -> List[str]:
    url = (base_url or "http://localhost:11434").strip().rstrip("/")
    try:
        req = urllib.request.Request(f"{url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name", "")).strip() for m in (data.get("models") or []) if m.get("name")]
    except Exception:
        return []


def _compose_user_content(
    prompt: str,
    rag_context: str = "",
    current_project_files: Optional[Dict[str, str]] = None,
    attached_text_path: str = "",
) -> str:
    sections: List[str] = []
    if rag_context.strip():
        sections.append("=== LOCAL KNOWLEDGE BASE EXCERPTS (RAG) ===\n" + rag_context.strip())

    if attached_text_path and os.path.isfile(attached_text_path):
        try:
            raw = open(attached_text_path, "r", encoding="utf-8", errors="replace").read()[:12000]
            sections.append(f"=== ATTACHED FILE: {os.path.basename(attached_text_path)} ===\n{raw}")
        except Exception:
            pass

    if current_project_files:
        summary_lines = []
        budget = 14000
        for rp, content in sorted(current_project_files.items()):
            snippet = content[:3000]
            block = f"--- EXISTING FILE: {rp} ---\n{snippet}"
            if budget - len(block) < 0:
                summary_lines.append(f"--- EXISTING FILE (truncated list): {rp} ({len(content)} chars) ---")
            else:
                summary_lines.append(block)
                budget -= len(block)
        sections.append("=== CURRENT WORKSPACE PROJECT FILES ===\n" + "\n\n".join(summary_lines))

    sections.append("=== USER REQUEST ===\n" + prompt.strip())
    return "\n\n".join(sections)



def _urlopen_with_proxy(req: urllib.request.Request, settings: Dict[str, Any], timeout: int):
    """Open HTTP/HTTPS requests using configured Proxy if enabled (automatically bypasses localhost/127.0.0.1)."""
    url = req.full_url if hasattr(req, "full_url") else str(req)
    low_u = url.lower()
    is_local = "://localhost" in low_u or "://127.0.0.1" in low_u or "://[::1]" in low_u
    pcfg = settings.get("proxy") or {}
    if not is_local and pcfg.get("enabled") and str(pcfg.get("url", "") or "").strip():
        p_url = str(pcfg.get("url")).strip()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": p_url, "https": p_url})
        )
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _check_cancel(cancel_event: Optional[threading.Event]) -> bool:
    return bool(cancel_event is not None and cancel_event.is_set())


# ==========================================================
# 1. GOOGLE GEMINI REST API (STREAMING + NON-STREAMING)
# ==========================================================
def _call_gemini(
    settings: Dict[str, Any],
    system_prompt: str,
    chat_history: List[Dict[str, str]],
    user_content: str,
    image_path: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, str]:
    cfg = settings.get("gemini") or {}
    api_key = str(cfg.get("api_key", "") or "").strip()
    if not api_key:
        raise ValueError("Chưa nhập Google Gemini API Key trong AI Settings.")
    model = str(cfg.get("model", "gemini-4-neon") or "gemini-4-neon").strip()
    timeout = int(settings.get("timeout_sec", 60) or 60)
    temp = float(settings.get("temperature", 0.25))

    contents: List[Dict[str, Any]] = []
    for msg in chat_history[-8:]:
        role = "model" if msg.get("role") == "assistant" else "user"
        txt = str(msg.get("content", "") or "").strip()
        if txt:
            contents.append({"role": role, "parts": [{"text": txt[:4000]}]})

    user_parts: List[Dict[str, Any]] = [{"text": user_content}]
    if image_path and os.path.isfile(image_path):
        mime, b64 = _encode_image_file(image_path)
        user_parts.append({"inline_data": {"mime_type": mime, "data": b64}})
    contents.append({"role": "user", "parts": user_parts})

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": temp},
    }

    if on_chunk is not None:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        chunks: List[str] = []
        with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
            for raw_line in resp:
                if _check_cancel(cancel_event):
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    ev = json.loads(data_str)
                except Exception:
                    continue
                cands = ev.get("candidates") or []
                if not cands:
                    continue
                parts = cands[0].get("content", {}).get("parts") or []
                delta = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if delta:
                    chunks.append(delta)
                    on_chunk(delta)
        return "".join(chunks).strip(), f"Google Gemini ({model})"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    cands = res.get("candidates") or []
    if not cands:
        raise ValueError("Gemini API không trả về kết quả.")
    parts = cands[0].get("content", {}).get("parts") or []
    out = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    return out.strip(), f"Google Gemini ({model})"


# ==========================================================
# 2. ANTHROPIC CLAUDE REST API (STREAMING + NON-STREAMING)
# ==========================================================
def _call_claude(
    settings: Dict[str, Any],
    system_prompt: str,
    chat_history: List[Dict[str, str]],
    user_content: str,
    image_path: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, str]:
    cfg = settings.get("claude") or {}
    api_key = str(cfg.get("api_key", "") or "").strip()
    if not api_key:
        raise ValueError("Chưa nhập Anthropic Claude API Key trong AI Settings.")
    model = str(cfg.get("model", "claude-opus-5-5") or "claude-opus-5-5").strip()
    url = str(cfg.get("base_url", "https://api.anthropic.com/v1/messages") or "https://api.anthropic.com/v1/messages").strip()
    timeout = int(settings.get("timeout_sec", 60) or 60)
    temp = float(settings.get("temperature", 0.25))

    messages: List[Dict[str, Any]] = []
    for msg in chat_history[-8:]:
        role = "assistant" if msg.get("role") == "assistant" else "user"
        txt = str(msg.get("content", "") or "").strip()
        if txt:
            if messages and messages[-1]["role"] == role:
                messages[-1]["content"] += "\n\n" + txt[:4000]
            else:
                messages.append({"role": role, "content": txt[:4000]})

    if image_path and os.path.isfile(image_path):
        mime, b64 = _encode_image_file(image_path)
        u_content: Any = [
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
            {"type": "text", "text": user_content},
        ]
    else:
        u_content = user_content

    if messages and messages[-1]["role"] == "user":
        messages.pop()
    messages.append({"role": "user", "content": u_content})

    payload: Dict[str, Any] = {
        "model": model,
        "max_tokens": 8192,
        "temperature": temp,
        "system": system_prompt,
        "messages": messages,
    }
    if on_chunk is not None:
        payload["stream"] = True

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )

    if on_chunk is not None:
        chunks: List[str] = []
        with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
            for raw_line in resp:
                if _check_cancel(cancel_event):
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    ev = json.loads(data_str)
                except Exception:
                    continue
                if ev.get("type") == "content_block_delta":
                    delta_obj = ev.get("delta") or {}
                    if delta_obj.get("type") == "text_delta":
                        delta = str(delta_obj.get("text", "") or "")
                        if delta:
                            chunks.append(delta)
                            on_chunk(delta)
        return "".join(chunks).strip(), f"Anthropic Claude ({model})"

    with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    blocks = res.get("content") or []
    out = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
    return out.strip(), f"Anthropic Claude ({model})"


# ==========================================================
# 3. OPENAI / DEEPSEEK / LM STUDIO / PROXY (STREAMING + NON-STREAMING)
# ==========================================================
def _call_openai_compat(
    settings: Dict[str, Any],
    system_prompt: str,
    chat_history: List[Dict[str, str]],
    user_content: str,
    image_path: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, str]:
    cfg = settings.get("openai") or {}
    base_url = str(cfg.get("base_url", "https://api.openai.com/v1") or "").strip().rstrip("/")
    api_key = str(cfg.get("api_key", "") or "").strip()
    model = str(cfg.get("model", "gpt-6.2-sol") or "gpt-6.2-sol").strip()
    timeout = int(settings.get("timeout_sec", 60) or 60)
    temp = float(settings.get("temperature", 0.25))

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if not base_url:
        raise ValueError("Base URL cho OpenAI-Compatible API đang trống.")
    if not is_local and not api_key:
        raise ValueError("Chưa nhập OpenAI / DeepSeek API Key trong AI Settings.")

    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in chat_history[-8:]:
        role = "assistant" if msg.get("role") == "assistant" else "user"
        txt = str(msg.get("content", "") or "").strip()
        if txt:
            messages.append({"role": role, "content": txt[:4000]})

    if image_path and os.path.isfile(image_path):
        mime, b64 = _encode_image_file(image_path)
        u_msg: Any = [
            {"type": "text", "text": user_content},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]
    else:
        u_msg = user_content
    messages.append({"role": "user", "content": u_msg})

    url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: Dict[str, Any] = {"model": model, "temperature": temp, "messages": messages}
    if on_chunk is not None:
        payload["stream"] = True

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    tag = "Local OpenAI-API" if is_local else "OpenAI/DeepSeek API"

    if on_chunk is not None:
        chunks: List[str] = []
        with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
            for raw_line in resp:
                if _check_cancel(cancel_event):
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    break
                try:
                    ev = json.loads(data_str)
                except Exception:
                    continue
                choices = ev.get("choices") or []
                if not choices:
                    continue
                delta = str((choices[0].get("delta") or {}).get("content", "") or "")
                if delta:
                    chunks.append(delta)
                    on_chunk(delta)
        return "".join(chunks).strip(), f"{tag} ({model})"

    with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    choices = res.get("choices") or []
    if not choices:
        raise ValueError("API không trả về lựa chọn phản hồi.")
    out = str(choices[0].get("message", {}).get("content", "") or "")
    return out.strip(), f"{tag} ({model})"


# ==========================================================
# 4. LOCAL OFFLINE LLM — OLLAMA (STREAMING + NON-STREAMING)
# ==========================================================
def _call_ollama(
    settings: Dict[str, Any],
    system_prompt: str,
    chat_history: List[Dict[str, str]],
    user_content: str,
    image_path: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, str]:
    cfg = settings.get("ollama") or {}
    base_url = str(cfg.get("base_url", "http://localhost:11434") or "http://localhost:11434").strip().rstrip("/")
    model = str(cfg.get("model", "qwen3-coder:30b") or "qwen3-coder:30b").strip()
    timeout = max(90, int(settings.get("timeout_sec", 90) or 90))

    installed = detect_ollama_models(base_url, timeout=2)
    if not installed:
        raise ConnectionError(f"Không phát hiện máy chủ Ollama cục bộ tại {base_url}.")
    if model not in installed and not any(m.startswith(model + ":") for m in installed):
        model = installed[0]

    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in chat_history[-6:]:
        role = "assistant" if msg.get("role") == "assistant" else "user"
        txt = str(msg.get("content", "") or "").strip()
        if txt:
            messages.append({"role": role, "content": txt[:3000]})

    u_obj: Dict[str, Any] = {"role": "user", "content": user_content}
    if image_path and os.path.isfile(image_path):
        _, b64 = _encode_image_file(image_path)
        u_obj["images"] = [b64]
    messages.append(u_obj)

    use_stream = on_chunk is not None
    payload = {"model": model, "stream": use_stream, "messages": messages}
    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    if use_stream:
        chunks: List[str] = []
        with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
            for raw_line in resp:
                if _check_cancel(cancel_event):
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                delta = str((ev.get("message") or {}).get("content", "") or "")
                if delta:
                    chunks.append(delta)
                    on_chunk(delta)
                if ev.get("done"):
                    break
        return "".join(chunks).strip(), f"Local Offline Ollama ({model})"

    with _urlopen_with_proxy(req, settings, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    out = str(res.get("message", {}).get("content", "") or "")
    return out.strip(), f"Local Offline Ollama ({model})"


# ==========================================================
# 5. BUILT-IN ZERO-DEPENDENCY OFFLINE SOFTWARE & RAG ENGINE
# ==========================================================
def _slug_name(prompt: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", prompt)
    if not words:
        return "MyCustomApp"
    slug = "".join(w.capitalize() for w in words[:3])
    return slug[:26] or "MyCustomApp"


def _offline_generate_software(prompt: str, rag_context: str = "") -> str:
    low = prompt.lower()
    app_name = _slug_name(prompt)
    safe_title = prompt.strip()[:72]

    # Case A: C# .NET Windows App (includes auto installer.iss + GitHub Actions Setup + Portable)
    if any(k in low for k in ("c#", "csharp", ".net", "winforms", "wpf")):
        base_files = {
            f"{app_name}.csproj": f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType>
    <TargetFramework>net8.0-windows</TargetFramework>
    <UseWindowsForms>true</UseWindowsForms>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <PublishSingleFile>true</PublishSingleFile>
    <SelfContained>true</SelfContained>
  </PropertyGroup>
</Project>
""",
            "Program.cs": f"""using System;
using System.IO;
using System.Text.Json;
using System.Windows.Forms;

namespace {app_name}
{{
    internal static class Program
    {{
        [STAThread]
        static void Main()
        {{
            ApplicationConfiguration.Initialize();
            Application.Run(new MainForm());
        }}
    }}

    public class MainForm : Form
    {{
        private readonly TextBox _txtNotes;
        private readonly string _savePath;

        public MainForm()
        {{
            Text = "{app_name} — {safe_title}";
            Width = 960;
            Height = 640;
            StartPosition = FormStartPosition.CenterScreen;

            var dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "{app_name}");
            Directory.CreateDirectory(dir);
            _savePath = Path.Combine(dir, "state.json");

            var btnSave = new Button {{ Text = "Save (Ctrl+S)", Dock = DockStyle.Top, Height = 36 }};
            btnSave.Click += (_, _) => SaveState();

            _txtNotes = new TextBox {{ Multiline = true, Dock = DockStyle.Fill, ScrollBars = ScrollBars.Both }};
            Controls.Add(_txtNotes);
            Controls.Add(btnSave);

            LoadState();
            FormClosing += (_, _) => SaveState();
        }}

        private void LoadState()
        {{
            if (File.Exists(_savePath))
                _txtNotes.Text = JsonSerializer.Deserialize<string>(File.ReadAllText(_savePath)) ?? "";
        }}

        private void SaveState()
        {{
            File.WriteAllText(_savePath, JsonSerializer.Serialize(_txtNotes.Text));
        }}
    }}
}}
""",
            "README.md": f"# {app_name}\nGenerated by Personal AI Studio v2.0. Push to GitHub `main` to build `{app_name}_Setup_v1.0.exe` and portable `.exe`.\n",
        }
        base_files.update(generate_windows_build_bundle(app_name, base_files))
        blocks = [
            f"Đã tạo bộ khung phần mềm **C# (.NET 8 Windows)** hoàn chỉnh kèm **`installer.iss`** và workflow GitHub Actions tự biên dịch bộ cài Setup `.exe` + Portable `.exe` ở chế độ **Offline Built-in**."
        ]
        for fp, content in base_files.items():
            lang = "csharp" if fp.endswith(".cs") else ("xml" if fp.endswith(".csproj") else ("yaml" if fp.endswith(".yml") else "text"))
            blocks.append(f"### FILE: {fp}\n```{lang}\n{content.rstrip()}\n```")
        return "\n\n".join(blocks)

    # Case B: Web App (HTML/CSS/JS)
    if any(k in low for k in ("html", "web", "website", "react", "javascript", "trang web", "web app")):
        return f"""Đã tạo bộ khung **Web App (HTML5 + CSS3 + JavaScript)** hoàn chỉnh có lưu dữ liệu `localStorage` & xuất CSV ở chế độ **Offline Built-in**:

### FILE: index.html
```html
<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{app_name}</title>
  <link rel="stylesheet" href="style.css" />
</head>
<body>
  <header>
    <h1>{app_name}</h1>
    <p>{safe_title}</p>
  </header>
  <main>
    <div class="toolbar">
      <input id="itemInput" type="text" placeholder="Nhập dữ liệu mới..." />
      <button id="addBtn">Thêm</button>
      <button id="exportBtn">Xuất CSV</button>
    </div>
    <ul id="itemList"></ul>
  </main>
  <script src="app.js"></script>
</body>
</html>
```

### FILE: style.css
```css
body {{ font-family: "Segoe UI", Arial, sans-serif; margin: 0; background: #f4f7fa; color: #1e293b; }}
header {{ background: #1b365d; color: #fff; padding: 16px 24px; }}
main {{ max-width: 900px; margin: 24px auto; background: #fff; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.06); }}
.toolbar {{ display: flex; gap: 8px; margin-bottom: 16px; }}
input {{ flex: 1; padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 4px; }}
button {{ background: #1d4ed8; color: #fff; border: none; padding: 8px 14px; border-radius: 4px; cursor: pointer; font-weight: 600; }}
button:hover {{ background: #1e40af; }}
li {{ padding: 8px 10px; border-bottom: 1px solid #e2e8f0; display: flex; justify-content: space-between; }}
```

### FILE: app.js
```javascript
const KEY = "{app_name}_items";
let items = JSON.parse(localStorage.getItem(KEY) || "[]");
const listEl = document.getElementById("itemList");
const inputEl = document.getElementById("itemInput");

function render() {{
  listEl.innerHTML = "";
  items.forEach((txt, idx) => {{
    const li = document.createElement("li");
    li.innerHTML = `<span>${{txt}}</span><button onclick="removeItem(${{idx}})">Xóa</button>`;
    listEl.appendChild(li);
  }});
  localStorage.setItem(KEY, JSON.stringify(items));
}}
window.removeItem = (i) => {{ items.splice(i, 1); render(); }};
document.getElementById("addBtn").onclick = () => {{
  const v = inputEl.value.trim();
  if (!v) return;
  items.push(v);
  inputEl.value = "";
  render();
}};
document.getElementById("exportBtn").onclick = () => {{
  const csv = "Index,Value\\n" + items.map((v, i) => `${{i + 1}},"${{v.replace(/"/g, '""')}}"`).join("\\n");
  const blob = new Blob([csv], {{ type: "text/csv;charset=utf-8;" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "{app_name}.csv";
  a.click();
}};
render();
```
"""

    # Case C: Default — Python PySide6 Desktop App + .spec + installer.iss + GitHub Actions Setup/Portable EXE
    app_py = f"""import csv
import json
import os
import sys
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView,
)

APP_NAME = "{app_name}"


def state_file() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base / "workspace.json"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{{APP_NAME}} — {safe_title}")
        self.resize(1040, 680)
        self._build_ui()
        self._load_state()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)

        hdr = QLabel(f"<b>{{APP_NAME}}</b> — {safe_title}")
        hdr.setStyleSheet("font-size: 13pt; color: #1B365D; padding: 6px;")
        lay.addWidget(hdr)

        bar = QHBoxLayout()
        self.le_item = QLineEdit()
        self.le_item.setPlaceholderText("Nhập tên mục / thông số...")
        self.le_val = QLineEdit()
        self.le_val.setPlaceholderText("Giá trị / Ghi chú...")
        btn_add = QPushButton("+ Thêm dòng")
        btn_add.clicked.connect(self._add_row)
        btn_save = QPushButton("Lưu (Save)")
        btn_save.clicked.connect(self._save_state)
        btn_csv = QPushButton("Xuất CSV / Excel")
        btn_csv.clicked.connect(self._export_csv)

        bar.addWidget(self.le_item, 2)
        bar.addWidget(self.le_val, 2)
        bar.addWidget(btn_add)
        bar.addWidget(btn_save)
        bar.addWidget(btn_csv)
        lay.addLayout(bar)

        self.tbl = QTableWidget(0, 2)
        self.tbl.setHorizontalHeaderLabels(["Hạng mục / Thông số", "Giá trị / Ghi chú"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)

    def _add_row(self):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self.tbl.setItem(r, 0, QTableWidgetItem(self.le_item.text().strip()))
        self.tbl.setItem(r, 1, QTableWidgetItem(self.le_val.text().strip()))
        self.le_item.clear()
        self.le_val.clear()

    def _save_state(self):
        rows = []
        for r in range(self.tbl.rowCount()):
            c0 = self.tbl.item(r, 0).text() if self.tbl.item(r, 0) else ""
            c1 = self.tbl.item(r, 1).text() if self.tbl.item(r, 1) else ""
            rows.append([c0, c1])
        payload = {{
            "rows": rows,
            "width": self.width(),
            "height": self.height(),
        }}
        state_file().write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self.statusBar().showMessage("Đã lưu dữ liệu thành công!", 3000)

    def _load_state(self):
        p = state_file()
        if not p.exists():
            return
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            self.resize(int(d.get("width", 1040)), int(d.get("height", 680)))
            for row in d.get("rows", []):
                r = self.tbl.rowCount()
                self.tbl.insertRow(r)
                self.tbl.setItem(r, 0, QTableWidgetItem(str(row[0] if len(row) > 0 else "")))
                self.tbl.setItem(r, 1, QTableWidgetItem(str(row[1] if len(row) > 1 else "")))
        except Exception:
            pass

    def _export_csv(self):
        out, _ = QFileDialog.getSaveFileName(self, "Xuất CSV", f"{{APP_NAME}}.csv", "CSV (*.csv)")
        if not out:
            return
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Hang muc", "Gia tri"])
            for r in range(self.tbl.rowCount()):
                c0 = self.tbl.item(r, 0).text() if self.tbl.item(r, 0) else ""
                c1 = self.tbl.item(r, 1).text() if self.tbl.item(r, 1) else ""
                w.writerow([c0, c1])
        QMessageBox.information(self, "Hoàn tất", f"Đã xuất file:\\n{{out}}")

    def closeEvent(self, event):
        self._save_state()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
"""
    base_files = {
        "app.py": app_py,
        "README.md": f"# {app_name}\nGenerated by Personal AI Studio v2.0. Push to GitHub `main` to automatically compile Setup Installer & Portable `.exe`.\n",
    }
    base_files.update(generate_windows_build_bundle(app_name, base_files))
    blocks = [
        f"Đã khởi tạo bộ khung phần mềm **Python Desktop (PySide6)** hoàn chỉnh kèm **`{app_name}.spec`**, **`installer.iss`** (Inno Setup), và workflow **GitHub Actions** biên dịch cả bản cài đặt `.exe` lẫn bản di động Portable `.exe`."
    ]
    for fp, content in base_files.items():
        lang = "python" if fp.endswith((".py", ".spec")) else ("yaml" if fp.endswith(".yml") else "text")
        blocks.append(f"### FILE: {fp}\n```{lang}\n{content.rstrip()}\n```")
    return "\n\n".join(blocks)


def _call_builtin_offline(
    prompt: str,
    work_mode: str,
    rag_context: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, str]:
    text = ""
    label = "Built-in Offline Assistant"

    if rag_context.strip() and "CUSTOM Q&A (PRIORITY)" in rag_context and work_mode != "software_builder":
        m_qa = re.search(r"STANDARD ANSWER:\s*(.*?)(?:\n---\n|$)", rag_context, flags=re.DOTALL)
        if m_qa:
            direct_ans = m_qa.group(1).strip()
            text = (
                f"{direct_ans}\n\n"
                f"---\n"
                f"**[Trích xuất từ Cặp Hỏi – Đáp chuẩn bạn đã dạy AI (Offline)]**\n\n"
                f"{rag_context}"
            )
            label = "Built-in Offline AI (Custom Q&A)"

    if not text and work_mode == "software_builder":
        text = _offline_generate_software(prompt, rag_context)
        label = "Built-in Offline Software Engine"

    if not text and rag_context.strip():
        text = (
            f"### Kết quả tra cứu Offline từ Kho Dữ liệu Kỹ thuật (Local Knowledge Base)\n\n"
            f"**Câu hỏi:** {prompt.strip()}\n\n"
            f"Dưới đây là các đoạn trích khớp nhất từ thư viện PDF / Excel / Word / Mã nguồn trên máy của bạn:\n\n"
            f"{rag_context}\n\n"
            f"---\n"
            f"*Mẹo: Bật **Local Ollama (`gemma4` / `qwen3-coder`)** hoặc cấu hình **Gemini / Claude / OpenAI API** "
            f"trong `AI Settings` để AI tổng hợp phân tích sâu hơn từ các đoạn trích trên.*"
        )
        label = "Built-in Offline RAG Engine"

    if not text:
        text = (
            f"### Chế độ Offline Built-in (Không có Internet / Chưa bật Ollama)\n\n"
            f"**Yêu cầu của bạn:** {prompt.strip()}\n\n"
            f"Hiện tại Kho dữ liệu Offline (Tab **Nạp Data cho AI**) chưa có tài liệu khớp với từ khóa này.\n\n"
            f"**Để nâng cấp trí tuệ AI đầy đủ:**\n"
            f"1. **Nạp Data của riêng bạn (100% Offline):** Mở tab *Nạp Data cho AI* để nạp PDF, Excel, Word, PowerPoint, ZIP hoặc dạy Hỏi–Đáp chuẩn.\n"
            f"2. **Chạy AI Tạo sinh Offline trên máy:** Cài **Ollama** và chạy `ollama pull qwen3-coder:8b` hoặc `ollama pull gemma4`.\n"
            f"3. **Chạy AI Online mạnh nhất:** Nhập API Key của **Google Gemini**, **Anthropic Claude**, hoặc **OpenAI / DeepSeek** trong *AI Settings*."
        )

    if on_chunk is not None:
        # Emit smoothly in readable chunks while respecting Stop button
        emitted: List[str] = []
        step = 180
        for i in range(0, len(text), step):
            if _check_cancel(cancel_event):
                break
            piece = text[i:i + step]
            emitted.append(piece)
            on_chunk(piece)
        return "".join(emitted), label

    return text, label


# ==========================================================
# PUBLIC UNIFIED EXECUTION ENTRYPOINT (SUPPORTS STREAMING & STOP)
# ==========================================================
def run_ai_request(
    provider_id: str,
    prompt: str,
    settings: Dict[str, Any],
    work_mode: str = "software_builder",
    chat_history: Optional[List[Dict[str, str]]] = None,
    rag_context: str = "",
    current_project_files: Optional[Dict[str, str]] = None,
    image_path: str = "",
    attached_text_path: str = "",
    on_chunk: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Execute an AI request (with optional real-time streaming via on_chunk + cancellation via cancel_event).
    Returns dict: {text, provider_label, elapsed_sec, project_name, files, fallback_note, cancelled}.
    """
    t0 = time.perf_counter()
    history = chat_history or []
    sys_prompt = build_system_prompt(work_mode, has_rag=bool(rag_context.strip()))
    user_content = _compose_user_content(
        prompt,
        rag_context=rag_context,
        current_project_files=current_project_files if work_mode == "software_builder" else None,
        attached_text_path=attached_text_path,
    )

    fallback_notes: List[str] = []

    def _try(pid: str) -> Optional[Tuple[str, str]]:
        if _check_cancel(cancel_event):
            return None
        try:
            if pid == "gemini":
                if not str((settings.get("gemini") or {}).get("api_key", "")).strip():
                    return None
                return _call_gemini(
                    settings, sys_prompt, history, user_content,
                    image_path=image_path, on_chunk=on_chunk, cancel_event=cancel_event,
                )
            if pid == "claude":
                if not str((settings.get("claude") or {}).get("api_key", "")).strip():
                    return None
                return _call_claude(
                    settings, sys_prompt, history, user_content,
                    image_path=image_path, on_chunk=on_chunk, cancel_event=cancel_event,
                )
            if pid == "openai":
                ocfg = settings.get("openai") or {}
                bu = str(ocfg.get("base_url", "") or "").strip()
                ak = str(ocfg.get("api_key", "") or "").strip()
                is_loc = "localhost" in bu or "127.0.0.1" in bu
                if not bu or (not is_loc and not ak):
                    return None
                return _call_openai_compat(
                    settings, sys_prompt, history, user_content,
                    image_path=image_path, on_chunk=on_chunk, cancel_event=cancel_event,
                )
            if pid == "ollama":
                return _call_ollama(
                    settings, sys_prompt, history, user_content,
                    image_path=image_path, on_chunk=on_chunk, cancel_event=cancel_event,
                )
        except Exception as exc:
            fallback_notes.append(f"{pid}: {exc}")
            return None
        return None

    res_pair: Optional[Tuple[str, str]] = None
    if provider_id == "auto":
        for cand in ("gemini", "claude", "openai", "ollama"):
            res_pair = _try(cand)
            if res_pair is not None or _check_cancel(cancel_event):
                break
    elif provider_id in ("gemini", "claude", "openai", "ollama"):
        res_pair = _try(provider_id)
        if res_pair is None and not fallback_notes and not _check_cancel(cancel_event):
            fallback_notes.append(f"{provider_id} chưa cấu hình API key / chưa kết nối")

    if res_pair is None and not _check_cancel(cancel_event):
        res_pair = _call_builtin_offline(
            prompt, work_mode, rag_context=rag_context, on_chunk=on_chunk, cancel_event=cancel_event,
        )

    reply_text, provider_label = res_pair if res_pair is not None else ("", "Cancelled")
    cancelled = _check_cancel(cancel_event)
    elapsed = round(time.perf_counter() - t0, 2)
    pname, files_map = extract_project_files(reply_text)

    note = ""
    if fallback_notes and "Built-in Offline" in provider_label and provider_id != "offline_builtin":
        note = f"Tự động chuyển sang Offline Built-in vì: {fallback_notes[0]}"

    return {
        "text": reply_text,
        "provider_label": provider_label,
        "elapsed_sec": elapsed,
        "project_name": pname,
        "files": files_map,
        "fallback_note": note,
        "cancelled": cancelled,
    }


def test_provider_connection(provider_id: str, settings: Dict[str, Any]) -> Tuple[bool, str]:
    if provider_id == "offline_builtin":
        return True, "Built-in Offline Engine sẵn sàng (không cần mạng, không cần cài đặt)."

    if provider_id == "ollama":
        url = str((settings.get("ollama") or {}).get("base_url", "http://localhost:11434"))
        models = detect_ollama_models(url, timeout=3)
        if models:
            return True, f"Đã kết nối Ollama cục bộ tại {url}. Các model đang có: {', '.join(models[:8])}"
        return False, f"Không thấy Ollama đang chạy tại {url}. Hãy mở Ollama hoặc dùng chế độ Offline Built-in."

    if provider_id == "gemini":
        cfg = settings.get("gemini") or {}
        key = str(cfg.get("api_key", "") or "").strip()
        model = str(cfg.get("model", "gemini-4-neon") or "gemini-4-neon").strip()
        if not key:
            return False, "Vui lòng nhập Google Gemini API Key."
        try:
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}",
                headers={"x-goog-api-key": key},
                method="GET",
            )
            with _urlopen_with_proxy(req, settings, timeout=8) as r:
                if r.status == 200:
                    return True, f"Kết nối Google Gemini API ({model}) thành công!"
        except urllib.error.HTTPError as he:
            return False, f"Gemini HTTP {he.code}: kiểm tra lại API Key hoặc tên model '{model}'."
        except Exception as exc:
            return False, f"Không kết nối được Gemini API: {exc}"

    if provider_id == "claude":
        cfg = settings.get("claude") or {}
        key = str(cfg.get("api_key", "") or "").strip()
        if not key:
            return False, "Vui lòng nhập Anthropic Claude API Key."
        try:
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                method="GET",
            )
            with _urlopen_with_proxy(req, settings, timeout=8) as r:
                if r.status == 200:
                    return True, "Kết nối Anthropic Claude API thành công!"
        except urllib.error.HTTPError as he:
            return False, f"Claude HTTP {he.code}: kiểm tra lại API Key."
        except Exception as exc:
            return False, f"Không kết nối được Claude API: {exc}"

    if provider_id == "openai":
        cfg = settings.get("openai") or {}
        base = str(cfg.get("base_url", "") or "").strip().rstrip("/")
        key = str(cfg.get("api_key", "") or "").strip()
        if not base:
            return False, "Base URL đang trống."
        try:
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            req = urllib.request.Request(f"{base}/models", headers=headers, method="GET")
            with _urlopen_with_proxy(req, settings, timeout=8) as r:
                if r.status == 200:
                    return True, f"Kết nối thành công tới {base}!"
        except Exception as exc:
            return False, f"Không kết nối được {base}: {exc}"

    return True, "Auto Hybrid sẵn sàng (ưu tiên Cloud AI → Local Ollama → Built-in Offline)."
