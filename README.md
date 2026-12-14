# Personal AI Studio (v2.5.3) — Embedded Ollama Offline AI, Code IDE, Big Data RAG & EN↔VI Dictionary

Windows desktop AI workstation with a sleek modern dark-slate & crisp-card UI, **built-in Embedded Ollama Offline AI**, multi-file Software Builder IDE, Batched File Translator, SQLite FTS5 Big Data RAG, and Bilingual EN ↔ VI Dictionary.

## Highlights in v2.5.3
- **Polished Visual Interface & Usability:**
  - Crisp branded header emblem (`app_icon.png`) + live **Ollama Status Pill** (`● Ollama v...` / `◐ Ollama Ready` / `○ Ollama Offline`).
  - Custom rounded scrollbars, alternating zebra-striped data tables, live IDE line/character metrics, and 1-click **`Copy Code`** button.
  - Fixed Stop button behavior so interrupting an AI reply no longer shuts down the background Ollama engine.
- **Complete Packaging for GitHub Actions & Local Windows Build:**
  - Explicit PyInstaller `.spec` hidden-imports for all `core.*` and `ui.*` modules + document libraries (`pypdf`, `pdfplumber`, `python-docx`, `openpyxl`, `reportlab`, `Pillow`, `sqlite3`).
  - Builds **`Personal_AI_Studio_Setup_v2.5.3.exe`** (Inno Setup installer with Desktop & Start Menu shortcuts) and **`Personal_AI_Studio_Portable_v2.5.3.exe`** automatically on every push to `main`.
  - Optional **`bundle_ollama`** workflow dispatch builds **`Personal_AI_Studio_v2.5.3_With_Ollama_Bundled.zip`** with `ollama.exe` pre-packaged inside `ollama/`.
