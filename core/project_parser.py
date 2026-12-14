import ast
import json
import os
import re
import zipfile
from typing import Dict, List, Tuple


def sanitize_rel_path(raw_path: str) -> str:
    """Clean a generated file path and block directory traversal."""
    p = (raw_path or "").strip().strip("`\"' ")
    p = p.replace("\\", "/")
    p = re.sub(r"^[A-Za-z]:/", "", p)
    p = p.lstrip("/")
    parts = [seg for seg in p.split("/") if seg and seg not in (".", "..")]
    return "/".join(parts)


# Matches:
#   ### FILE: path/to/file.py
#   **FILE: path/to/file.py**
#   FILE: path/to/file.py
# followed by a fenced code block ```lang\n...\n```
_HEADER_FENCE_RE = re.compile(
    r"(?:^|\n)\s*(?:#{1,4}\s*|\*\*\s*)?(?:FILE|PATH|FILENAME)\s*:\s*`?([^\n`*]+?)`?\s*(?:\*\*)?\s*\n+"
    r"```[^\n]*\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)

# Matches: ```python:path/to/file.py or ```csharp path/to/Program.cs
_INLINE_FENCE_RE = re.compile(
    r"```[A-Za-z0-9_+#.\-]*[:\s]+([A-Za-z0-9_.\-/]+?\.[A-Za-z0-9_]+)\s*\n(.*?)```",
    re.DOTALL,
)

# Generic fallback for unnamed code blocks
_GENERIC_FENCE_RE = re.compile(r"```([A-Za-z0-9_+#.\-]*)\n(.*?)```", re.DOTALL)

_LANG_EXT = {
    "python": "py", "py": "py",
    "csharp": "cs", "cs": "cs", "c#": "cs",
    "javascript": "js", "js": "js",
    "typescript": "ts", "ts": "ts",
    "html": "html", "css": "css",
    "json": "json", "yaml": "yml", "yml": "yml",
    "xml": "xml", "sql": "sql", "bash": "sh", "sh": "sh",
    "bat": "bat", "batch": "bat", "powershell": "ps1",
    "kotlin": "kt", "kt": "kt", "java": "java",
    "cpp": "cpp", "c++": "cpp", "c": "c",
    "markdown": "md", "md": "md",
}


def extract_project_files(ai_text: str) -> Tuple[str, Dict[str, str]]:
    """
    Parse multi-file software output from an AI response.
    Supports:
      1. Structured JSON: {"project_name": "...", "files": [{"path": "...", "content": "..."}]}
      2. Markdown with ### FILE: path/to/file.py + fenced code block
      3. Markdown with ```python:app.py fenced code block
      4. Fallback single/multiple unnamed fenced blocks
    Returns (project_name_or_empty, {rel_path: content}).
    """
    text = (ai_text or "").strip()
    if not text:
        return "", {}

    # 1. Try structured JSON extraction if present
    json_candidate = ""
    jf = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if jf:
        json_candidate = jf.group(1)
    elif text.startswith("{") and text.endswith("}"):
        json_candidate = text

    if json_candidate:
        try:
            obj = json.loads(json_candidate)
            if isinstance(obj, dict) and isinstance(obj.get("files"), list):
                files_map: Dict[str, str] = {}
                for item in obj["files"]:
                    if isinstance(item, dict) and item.get("path"):
                        rp = sanitize_rel_path(str(item["path"]))
                        if rp:
                            files_map[rp] = str(item.get("content", ""))
                if files_map:
                    pname = str(obj.get("project_name", "") or "").strip()
                    return pname, files_map
        except Exception:
            pass

    files_out: Dict[str, str] = {}

    # 2. Try explicit ### FILE: path blocks
    for m in _HEADER_FENCE_RE.finditer(text):
        rp = sanitize_rel_path(m.group(1))
        content = m.group(2)
        if rp:
            files_out[rp] = content.rstrip() + "\n"

    # 3. Try inline ```lang:filename blocks
    for m in _INLINE_FENCE_RE.finditer(text):
        rp = sanitize_rel_path(m.group(1))
        content = m.group(2)
        if rp and rp not in files_out:
            files_out[rp] = content.rstrip() + "\n"

    if files_out:
        return "", files_out

    # 4. Fallback: extract unnamed code blocks with sensible filenames
    idx = 1
    for m in _GENERIC_FENCE_RE.finditer(text):
        lang = (m.group(1) or "").strip().lower()
        body = m.group(2)
        if not body.strip():
            continue
        ext = _LANG_EXT.get(lang, "txt")
        if ext == "py" and "app.py" not in files_out:
            fname = "app.py"
        elif ext == "html" and "index.html" not in files_out:
            fname = "index.html"
        elif ext == "cs" and "Program.cs" not in files_out:
            fname = "Program.cs"
        else:
            fname = f"script_{idx}.{ext}"
            idx += 1
        files_out[fname] = body.rstrip() + "\n"

    return "", files_out


def validate_python_files(files_map: Dict[str, str]) -> List[Tuple[str, bool, str]]:
    """Syntax-check all .py files in memory using ast.parse()."""
    results: List[Tuple[str, bool, str]] = []
    for rel_path, content in sorted(files_map.items()):
        if not rel_path.lower().endswith(".py"):
            continue
        try:
            ast.parse(content, filename=rel_path)
            results.append((rel_path, True, "OK"))
        except SyntaxError as exc:
            results.append((rel_path, False, f"Line {exc.lineno}: {exc.msg}"))
    return results


def export_project_to_folder(files_map: Dict[str, str], target_dir: str) -> int:
    os.makedirs(target_dir, exist_ok=True)
    written = 0
    base = os.path.abspath(target_dir)
    for rel_path, content in files_map.items():
        clean = sanitize_rel_path(rel_path)
        if not clean:
            continue
        full = os.path.abspath(os.path.join(base, clean))
        if not full.startswith(base):
            continue
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        written += 1
    return written


def export_project_to_zip(files_map: Dict[str, str], zip_path: str) -> int:
    written = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in sorted(files_map.items()):
            clean = sanitize_rel_path(rel_path)
            if not clean:
                continue
            zf.writestr(clean, content.encode("utf-8"))
            written += 1
    return written


_LOADABLE_CODE_EXTS = {
    ".py", ".cs", ".csproj", ".sln", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css",
    ".json", ".xml", ".yml", ".yaml", ".txt", ".md", ".ini", ".cfg", ".toml", ".sql",
    ".bat", ".ps1", ".sh", ".iss", ".spec", ".kt", ".kts", ".java", ".gradle", ".c", ".cpp", ".h", ".gitignore",
}


def load_project_from_folder(folder_path: str, max_files: int = 120, max_file_bytes: int = 512_000) -> Tuple[str, Dict[str, str]]:
    """Load an existing software project folder from disk into the Studio IDE."""
    abs_root = os.path.abspath(folder_path)
    if not os.path.isdir(abs_root):
        raise FileNotFoundError(f"Không tìm thấy thư mục dự án: {abs_root}")

    proj_name = os.path.basename(abs_root) or "OpenedProject"
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", "bin", "obj", "installer_output", ".idea", ".vs"}
    files_map: Dict[str, str] = {}

    for root, dirs, files in os.walk(abs_root):
        dirs[:] = sorted([d for d in dirs if d not in skip_dirs])
        for fn in sorted(files):
            if len(files_map) >= max_files:
                break
            ext = os.path.splitext(fn)[1].lower()
            if ext not in _LOADABLE_CODE_EXTS and fn not in (".gitignore", "Dockerfile", "Makefile", "Modelfile"):
                continue
            full = os.path.join(root, fn)
            try:
                if os.path.getsize(full) > max_file_bytes:
                    continue
                content = open(full, "r", encoding="utf-8", errors="replace").read()
            except Exception:
                continue
            rel = os.path.relpath(full, abs_root).replace("\\", "/")
            files_map[rel] = content

    return proj_name, files_map


def generate_windows_build_bundle(project_name: str, files_map: Dict[str, str]) -> Dict[str, str]:
    """
    Auto-generate complete Windows EXE + Inno Setup Installer build files
    (installer.iss, <App>.spec, and .github/workflows/build-windows.yml) for the active project.
    """
    import uuid

    safe_app = re.sub(r"[^A-Za-z0-9_]", "", (project_name or "MyApp").strip()) or "MyApp"
    display_name = (project_name or "MyApp").strip()
    guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"personal-ai-studio.{safe_app.lower()}")).upper()
    is_csharp = any(p.lower().endswith(".csproj") or p.lower().endswith(".cs") for p in files_map)

    generated: Dict[str, str] = {}

    if is_csharp:
        generated["installer.iss"] = f"""#define MyAppName "{display_name}"
#define MyAppVersion "1.0.0"
#define MyAppExeName "{safe_app}.exe"

[Setup]
AppId={{{{{guid}}}}}
AppName={{#MyAppName}}
AppVersion={{#MyAppVersion}}
DefaultDirName={{autopf}}\\{{#MyAppName}}
DefaultGroupName={{#MyAppName}}
OutputDir=installer_output
OutputBaseFilename={safe_app}_Setup_v1.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Tasks]
Name: "desktopicon"; Description: "{{cm:CreateDesktopIcon}}"; GroupDescription: "{{cm:AdditionalIcons}}"

[Files]
Source: "publish\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{group}}\\{{#MyAppName}}"; Filename: "{{app}}\\{{#MyAppExeName}}"
Name: "{{autodesktop}}\\{{#MyAppName}}"; Filename: "{{app}}\\{{#MyAppExeName}}"; Tasks: desktopicon

[Run]
Filename: "{{app}}\\{{#MyAppExeName}}"; Description: "Launch {{#MyAppName}}"; Flags: nowait postinstall skipifsilent
"""
        generated[".github/workflows/build-windows.yml"] = f"""name: Build {safe_app} (Windows EXE & Setup)
on:
  push:
    branches: [ "main", "master" ]
  workflow_dispatch:

jobs:
  build-windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-dotnet@v4
        with:
          dotnet-version: 8.0.x
      - name: Publish Single-File EXE
        run: dotnet publish -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -o publish
      - name: Build Setup Installer (Inno Setup)
        run: |
          $iscc = "C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe"
          if (-not (Test-Path $iscc)) {{ choco install innosetup -y --no-progress }}
          & $iscc installer.iss
      - uses: actions/upload-artifact@v4
        with:
          name: {safe_app}-Windows-Setup-EXE
          path: installer_output/{safe_app}_Setup_v1.0.exe
      - uses: actions/upload-artifact@v4
        with:
          name: {safe_app}-Portable-EXE
          path: publish/*.exe
"""
        return generated

    # Python Desktop Project
    entry = "app.py"
    if "app.py" not in files_map:
        if "main.py" in files_map:
            entry = "main.py"
        else:
            py_cands = [p for p in sorted(files_map.keys()) if p.endswith(".py") and "/" not in p]
            if py_cands:
                entry = py_cands[0]

    generated[f"{safe_app}.spec"] = f"""# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ['{entry}'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='{safe_app}',
    debug=False,
    strip=False,
    upx=True,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name='{safe_app}',
)
"""

    generated["installer.iss"] = f"""#define MyAppName "{display_name}"
#define MyAppVersion "1.0.0"
#define MyAppExeName "{safe_app}.exe"

[Setup]
AppId={{{{{guid}}}}}
AppName={{#MyAppName}}
AppVersion={{#MyAppVersion}}
DefaultDirName={{autopf}}\\{{#MyAppName}}
DefaultGroupName={{#MyAppName}}
OutputDir=installer_output
OutputBaseFilename={safe_app}_Setup_v1.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Tasks]
Name: "desktopicon"; Description: "{{cm:CreateDesktopIcon}}"; GroupDescription: "{{cm:AdditionalIcons}}"

[Files]
Source: "dist\\{safe_app}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{group}}\\{{#MyAppName}}"; Filename: "{{app}}\\{{#MyAppExeName}}"
Name: "{{autodesktop}}\\{{#MyAppName}}"; Filename: "{{app}}\\{{#MyAppExeName}}"; Tasks: desktopicon

[Run]
Filename: "{{app}}\\{{#MyAppExeName}}"; Description: "Launch {{#MyAppName}}"; Flags: nowait postinstall skipifsilent
"""

    generated[".github/workflows/build-windows.yml"] = f"""name: Build {safe_app} (Windows EXE & Setup)
on:
  push:
    branches: [ "main", "master" ]
  workflow_dispatch:

jobs:
  build-windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          if (Test-Path requirements.txt) {{ pip install -r requirements.txt }}
          pip install pyinstaller
      - name: Build Folder App (for Setup Installer)
        run: pyinstaller --noconfirm {safe_app}.spec
      - name: Build Single-File Portable EXE
        run: pyinstaller --noconfirm --onefile --windowed --name "{safe_app}_Portable" {entry}
      - name: Build Windows Setup Installer (Inno Setup)
        run: |
          $iscc = "C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe"
          if (-not (Test-Path $iscc)) {{ choco install innosetup -y --no-progress }}
          & $iscc installer.iss
      - uses: actions/upload-artifact@v4
        with:
          name: {safe_app}-Windows-Setup-EXE
          path: installer_output/{safe_app}_Setup_v1.0.exe
      - uses: actions/upload-artifact@v4
        with:
          name: {safe_app}-Portable-EXE
          path: dist/{safe_app}_Portable.exe
"""
    if "requirements.txt" not in files_map:
        generated["requirements.txt"] = "PySide6>=6.7.0\npyinstaller>=6.6.0\n"
    return generated
