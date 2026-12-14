import html
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from maritime_lop_studio.core.ai_lop_assistant import (
    AI_MODES,
    GEMINI_MODEL_OPTIONS,
    detect_local_ollama_models,
    draft_lop_with_ai,
    test_ai_connection,
)
from maritime_lop_studio.core.docx_engine import GROUPS, MaritimeFormEngine


class _AiWorker(QThread):
    finished_result = Signal(dict)
    failed_error = Signal(str)

    def __init__(
        self,
        engine: MaritimeFormEngine,
        prompt: str,
        profile: Dict[str, Any],
        current_draft: Optional[Dict[str, Any]],
        chat_history: List[Dict[str, str]],
        studio_settings: Optional[Dict[str, Any]] = None,
        kb=None,
    ):
        super().__init__()
        self.engine = engine
        self.prompt = prompt
        self.profile = dict(profile)
        self.current_draft = dict(current_draft) if current_draft else None
        self.chat_history = list(chat_history)
        self.studio_settings = dict(studio_settings or {})
        self.kb = kb

    def run(self) -> None:
        try:
            res = draft_lop_with_ai(
                self.engine,
                self.prompt,
                self.profile,
                current_draft=self.current_draft,
                chat_history=self.chat_history,
                studio_settings=self.studio_settings,
                kb=self.kb,
            )
            self.finished_result.emit(res)
        except Exception as exc:
            self.failed_error.emit(str(exc))


class AiSettingsDialog(QDialog):
    """Configure Online Cloud AI (Gemini / OpenAI / Custom Proxy) and Local Offline AI (Ollama / LM Studio)."""

    def __init__(self, ai_settings: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.ai_settings = dict(ai_settings)
        self.setWindowTitle("AI LOP Assistant Settings — Online & Offline Engines")
        self.setMinimumWidth(620)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        intro = QLabel(
            "The built-in Offline Maritime AI works immediately at sea with ZERO internet and ZERO setup.\n"
            "Optionally configure Google Gemini API, an OpenAI-compatible API / Proxy, or Local Ollama (offline LLM) below."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #334E68; font-size: 8.9pt;")
        root.addWidget(intro)

        # ---- MODE SELECTOR ----
        gb_mode = QGroupBox("Active AI Engine Mode")
        fm = QFormLayout(gb_mode)
        self.cb_mode = QComboBox()
        for key, label in AI_MODES:
            self.cb_mode.addItem(label, key)
        cur_m = str(self.ai_settings.get("mode", "auto") or "auto")
        idx = self.cb_mode.findData(cur_m)
        if idx >= 0:
            self.cb_mode.setCurrentIndex(idx)
        fm.addRow("Engine Mode:", self.cb_mode)

        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(10, 120)
        self.sp_timeout.setValue(int(self.ai_settings.get("timeout_sec", 30) or 30))
        self.sp_timeout.setSuffix(" sec")
        fm.addRow("Network Timeout:", self.sp_timeout)
        root.addWidget(gb_mode)

        # ---- ONLINE: GOOGLE GEMINI ----
        gb_gem = QGroupBox("Online AI — Google Gemini API (Free key from aistudio.google.com)")
        fg = QFormLayout(gb_gem)
        self.le_gem_key = QLineEdit(str(self.ai_settings.get("gemini_api_key", "") or ""))
        self.le_gem_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_gem_key.setPlaceholderText("Paste Gemini API key (optional)")
        self.cb_gem_model = QComboBox()
        self.cb_gem_model.setEditable(True)
        for m in GEMINI_MODEL_OPTIONS:
            self.cb_gem_model.addItem(m)
        self.cb_gem_model.setCurrentText(str(self.ai_settings.get("gemini_model", "gemini-4-hydrogen") or "gemini-4-hydrogen"))
        fg.addRow("Gemini API Key:", self.le_gem_key)
        fg.addRow("Gemini Model:", self.cb_gem_model)
        root.addWidget(gb_gem)

        # ---- LOCAL OFFLINE: OLLAMA ----
        gb_ol = QGroupBox("Local Offline LLM — Ollama (100% Offline on Bridge PC, no internet needed)")
        fo = QFormLayout(gb_ol)
        self.le_ol_url = QLineEdit(str(self.ai_settings.get("ollama_url", "http://localhost:11434") or "http://localhost:11434"))
        ol_row = QHBoxLayout()
        self.cb_ol_model = QComboBox()
        self.cb_ol_model.setEditable(True)
        for m in ("gemma4", "llama3.1", "qwen2.5", "mistral"):
            self.cb_ol_model.addItem(m)
        self.cb_ol_model.setCurrentText(str(self.ai_settings.get("ollama_model", "gemma4") or "gemma4"))
        btn_detect = QPushButton("Detect Local Models")
        btn_detect.clicked.connect(self._on_detect_ollama)
        ol_row.addWidget(self.cb_ol_model, 1)
        ol_row.addWidget(btn_detect)
        fo.addRow("Ollama Server URL:", self.le_ol_url)
        fo.addRow("Local Model:", ol_row)
        root.addWidget(gb_ol)

        # ---- OPENAI-COMPATIBLE / LM STUDIO / CUSTOM PROXY ----
        gb_oa = QGroupBox("OpenAI-Compatible API (OpenAI / DeepSeek / LM Studio / Custom Proxy URL)")
        foa = QFormLayout(gb_oa)
        self.le_oa_url = QLineEdit(str(self.ai_settings.get("openai_base_url", "https://api.openai.com/v1") or "https://api.openai.com/v1"))
        self.le_oa_url.setPlaceholderText("e.g. https://api.openai.com/v1  or  http://localhost:1234/v1")
        self.le_oa_key = QLineEdit(str(self.ai_settings.get("openai_api_key", "") or ""))
        self.le_oa_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_oa_key.setPlaceholderText("API key (leave blank for local LM Studio)")
        self.le_oa_model = QLineEdit(str(self.ai_settings.get("openai_model", "gpt-4o-mini") or "gpt-4o-mini"))
        foa.addRow("Base URL:", self.le_oa_url)
        foa.addRow("API Key:", self.le_oa_key)
        foa.addRow("Model Name:", self.le_oa_model)
        root.addWidget(gb_oa)

        # ---- TEST & SAVE ----
        bot = QHBoxLayout()
        btn_test = QPushButton("Test AI Connection")
        btn_test.clicked.connect(self._on_test)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        bot.addWidget(btn_test)
        bot.addStretch(1)
        bot.addWidget(btns)
        root.addLayout(bot)

    def _collect(self) -> Dict[str, Any]:
        return {
            "mode": str(self.cb_mode.currentData() or "auto"),
            "gemini_api_key": self.le_gem_key.text().strip(),
            "gemini_model": self.cb_gem_model.currentText().strip() or "gemini-4-hydrogen",
            "ollama_url": self.le_ol_url.text().strip() or "http://localhost:11434",
            "ollama_model": self.cb_ol_model.currentText().strip() or "gemma4",
            "openai_base_url": self.le_oa_url.text().strip() or "https://api.openai.com/v1",
            "openai_api_key": self.le_oa_key.text().strip(),
            "openai_model": self.le_oa_model.text().strip() or "gpt-4o-mini",
            "timeout_sec": int(self.sp_timeout.value()),
        }

    def _on_detect_ollama(self) -> None:
        url = self.le_ol_url.text().strip() or "http://localhost:11434"
        models = detect_local_ollama_models(url, timeout=3)
        if not models:
            QMessageBox.information(
                self,
                "Ollama Not Detected",
                f"No running Ollama server found at {url}.\n\n"
                "Tip: You can still use the Built-in Offline Maritime AI with zero setup, "
                "or install Ollama on your PC and pull a model (e.g. 'ollama pull gemma4').",
            )
            return
        self.cb_ol_model.clear()
        for m in models:
            self.cb_ol_model.addItem(m)
        self.cb_ol_model.setCurrentIndex(0)
        QMessageBox.information(self, "Local Models Found", f"Detected {len(models)} local Ollama model(s):\n" + ", ".join(models))

    def _on_test(self) -> None:
        ok, msg = test_ai_connection(self._collect())
        if ok:
            QMessageBox.information(self, "AI Engine Ready", msg)
        else:
            QMessageBox.warning(self, "Connection Check", msg)

    def _on_save(self) -> None:
        self.ai_settings = self._collect()
        self.accept()

    def get_settings(self) -> Dict[str, Any]:
        return self.ai_settings


class AiAssistantPanel(QWidget):
    """Embedded Hybrid Online + Offline AI LOP Assistant running directly inside the main window."""

    formSyncedRequested = Signal(dict)  # emits normalized custom form spec to add & open
    openExistingRequested = Signal(str)  # emits form code to open an existing form
    settingsChanged = Signal(dict)  # emits updated ai_settings dict to persist in profile

    def __init__(self, engine: MaritimeFormEngine, profile_provider, studio_settings_provider=None, kb=None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self._profile_provider = profile_provider
        self._studio_settings_provider = studio_settings_provider
        self._kb = kb
        self._chat_history: List[Dict[str, str]] = []
        self._current_draft: Optional[Dict[str, Any]] = None
        self._last_existing_code: str = ""
        self._worker: Optional[_AiWorker] = None

        self._build_ui()
        self.sync_mode_from_profile()
        self._append_welcome()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(7)

        # ---- TOP ENGINE & MODE BAR ----
        bar = QFrame()
        bar.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 5px; }"
        )
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(10, 6, 10, 6)
        bar_lay.setSpacing(8)

        lbl_m = QLabel("AI Engine Mode:")
        lbl_m.setStyleSheet("font-weight: bold; color: #1B365D; border: none;")

        self.cb_mode = QComboBox()
        for key, label in AI_MODES:
            self.cb_mode.addItem(label, key)
        self.cb_mode.setMinimumWidth(330)
        self.cb_mode.currentIndexChanged.connect(self._on_mode_combo_changed)

        self.lbl_status_badge = QLabel("Ready — Online / Offline Hybrid")
        self.lbl_status_badge.setStyleSheet(
            "background-color: #DCFCE7; color: #166534; font-weight: bold; "
            "padding: 3px 9px; border-radius: 10px; border: 1px solid #86EFAC; font-size: 8.5pt;"
        )

        btn_cfg = QPushButton("AI Settings (API / Ollama)...")
        btn_cfg.clicked.connect(self._open_settings)

        btn_new = QPushButton("New Chat")
        btn_new.clicked.connect(self._reset_chat)

        bar_lay.addWidget(lbl_m)
        bar_lay.addWidget(self.cb_mode)
        bar_lay.addWidget(self.lbl_status_badge)
        bar_lay.addStretch(1)
        bar_lay.addWidget(btn_cfg)
        bar_lay.addWidget(btn_new)
        root.addWidget(bar)

        # ---- MAIN HORIZONTAL SPLIT: LEFT CHAT | RIGHT LIVE DRAFT PREVIEW ----
        split = QSplitter(Qt.Orientation.Horizontal)

        # Left: Conversational Chat + Quick Chips + Input
        left = QWidget()
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(0, 0, 4, 0)
        l_lay.setSpacing(6)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setStyleSheet(
            "QTextBrowser { background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 5px; padding: 6px; }"
        )
        l_lay.addWidget(self.chat_view, 1)

        # Quick suggestion chips
        chips_lay = QHBoxLayout()
        chips_lay.setSpacing(4)
        quick_prompts = [
            ("Pilot Boat Damage", "Pilot boat struck vessel and damaged pilot ladder (SOLAS V/23)"),
            ("Fumigation Delay", "Cargo fumigation company arrived late and PH3 gas detected"),
            ("Salty Fresh Water", "Fresh water barge delivered brackish salty water 450 ppm"),
            ("+ Add Table", "Add a data table"),
            ("+ Stronger Legal", "Make liability and joint survey wording stronger"),
        ]
        for label, prompt_txt in quick_prompts:
            b = QPushButton(label)
            b.setStyleSheet("padding: 3px 7px; font-size: 8.2pt; background-color: #F8FAFC;")
            b.clicked.connect(lambda _=False, p=prompt_txt: self.submit_prompt(p))
            chips_lay.addWidget(b)
        chips_lay.addStretch(1)
        l_lay.addLayout(chips_lay)

        # Input row
        in_row = QHBoxLayout()
        in_row.setSpacing(6)
        self.txt_prompt = QPlainTextEdit()
        self.txt_prompt.setMaximumHeight(74)
        self.txt_prompt.setPlaceholderText(
            "Describe the LOP you need in English or Vietnamese (e.g. 'Shore crane broke down 4 hours', "
            "'Kháng nghị sà lan giao nước ngọt bị mặn') — or ask AI to refine the draft on the right..."
        )
        self.btn_send = QPushButton("Ask AI\nDraft LOP")
        self.btn_send.setFixedSize(96, 74)
        self.btn_send.setStyleSheet(
            "background-color: #1D4ED8; color: #FFFFFF; font-weight: bold; border-radius: 5px;"
        )
        self.btn_send.clicked.connect(self._on_send_clicked)
        in_row.addWidget(self.txt_prompt, 1)
        in_row.addWidget(self.btn_send)
        l_lay.addLayout(in_row)
        split.addWidget(left)

        # Right: Live Drafted Form Card + Sync Button
        right = QGroupBox("AI-Drafted LOP Form (Full Auto Mode Ready — Editable)")
        r_lay = QVBoxLayout(right)
        r_lay.setSpacing(6)

        row_meta = QHBoxLayout()
        self.le_code = QLineEdit()
        self.le_code.setFixedWidth(72)
        self.le_code.setPlaceholderText("Code")
        self.cb_group = QComboBox()
        for g_num in sorted(GROUPS.keys()):
            g_en, _ = GROUPS[g_num]
            self.cb_group.addItem(f"Group {g_num}: {g_en}", g_num)
        row_meta.addWidget(QLabel("Code:"))
        row_meta.addWidget(self.le_code)
        row_meta.addWidget(QLabel("Group:"))
        row_meta.addWidget(self.cb_group, 1)
        r_lay.addLayout(row_meta)

        self.le_title = QLineEdit()
        self.le_title.setPlaceholderText("Drafted LOP Title will appear here...")
        r_lay.addWidget(self.le_title)

        self.lbl_draft_info = QLabel("No draft yet — describe your incident on the left to let AI create one.")
        self.lbl_draft_info.setStyleSheet("color: #475569; font-size: 8.4pt;")
        self.lbl_draft_info.setWordWrap(True)
        r_lay.addWidget(self.lbl_draft_info)

        self.txt_draft_body = QPlainTextEdit()
        self.txt_draft_body.setFont(QFont("Consolas", 9.0))
        self.txt_draft_body.setPlaceholderText("AI-generated formal maritime LOP body will appear here...")
        r_lay.addWidget(self.txt_draft_body, 1)

        self.btn_open_match = QPushButton("Open Matching Existing Form Instead")
        self.btn_open_match.setVisible(False)
        self.btn_open_match.clicked.connect(self._on_open_match)
        r_lay.addWidget(self.btn_open_match)

        self.btn_sync = QPushButton("Save & Sync Form to Software (Full Auto Mode)")
        self.btn_sync.setEnabled(False)
        self.btn_sync.setStyleSheet(
            "background-color: #15803D; color: #FFFFFF; font-weight: bold; padding: 8px 14px; border-radius: 5px;"
        )
        self.btn_sync.clicked.connect(self._on_sync_to_software)
        r_lay.addWidget(self.btn_sync)

        split.addWidget(right)
        split.setSizes([520, 440])
        root.addWidget(split, 1)

    def sync_mode_from_profile(self) -> None:
        prof = self._profile_provider()
        ai_cfg = prof.get("ai_settings") or {}
        mode = str(ai_cfg.get("mode", "auto") or "auto")
        self.cb_mode.blockSignals(True)
        try:
            idx = self.cb_mode.findData(mode)
            if idx >= 0:
                self.cb_mode.setCurrentIndex(idx)
        finally:
            self.cb_mode.blockSignals(False)
        self._update_status_badge(ai_cfg)

    def _update_status_badge(self, ai_cfg: Dict[str, Any]) -> None:
        mode = str(ai_cfg.get("mode", "auto") or "auto")
        has_gem = bool(str(ai_cfg.get("gemini_api_key", "") or "").strip())
        has_oa = bool(str(ai_cfg.get("openai_api_key", "") or "").strip())
        if mode == "offline_builtin":
            self.lbl_status_badge.setText("Offline Built-in AI Active")
        elif mode == "local_ollama":
            self.lbl_status_badge.setText(f"Local Ollama ({ai_cfg.get('ollama_model', 'gemma4')})")
        elif mode == "online_gemini":
            self.lbl_status_badge.setText(
                f"Gemini ({ai_cfg.get('gemini_model', 'gemini-4-hydrogen')})" if has_gem else "Gemini (No Key → Offline Fallback)"
            )
        elif mode == "online_openai":
            self.lbl_status_badge.setText(f"OpenAI-API ({ai_cfg.get('openai_model', 'gpt-4o-mini')})")
        else:
            if has_gem:
                self.lbl_status_badge.setText("Auto Hybrid: Gemini + Offline")
            elif has_oa:
                self.lbl_status_badge.setText("Auto Hybrid: OpenAI + Offline")
            else:
                self.lbl_status_badge.setText("Auto Hybrid: Local / Offline Ready")

    def _on_mode_combo_changed(self) -> None:
        prof = self._profile_provider()
        ai_cfg = dict(prof.get("ai_settings") or {})
        ai_cfg["mode"] = str(self.cb_mode.currentData() or "auto")
        self._update_status_badge(ai_cfg)
        self.settingsChanged.emit(ai_cfg)

    def _open_settings(self) -> None:
        prof = self._profile_provider()
        dlg = AiSettingsDialog(prof.get("ai_settings") or {}, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_cfg = dlg.get_settings()
            self.settingsChanged.emit(new_cfg)
            self.sync_mode_from_profile()

    def _append_welcome(self) -> None:
        self.chat_view.clear()
        self._append_bubble(
            "AI LOP Assistant",
            "Welcome Captain! Describe any incident or LOP form not yet in your 68-form library "
            "(in English or Vietnamese).\n"
            "• Works 100% OFFLINE at sea using the Built-in Maritime AI (or Local Ollama).\n"
            "• Works ONLINE with Google Gemini or OpenAI-compatible APIs when connected, and falls back offline automatically.\n"
            "• Every drafted LOP automatically syncs with Vessel Name, Position, Date (dd/MMM/yy), Time (HH:MM), and P&I legal clauses.",
            is_user=False,
            tag="Online + Offline Hybrid",
        )

    def _append_bubble(self, sender: str, text: str, is_user: bool = False, tag: str = "") -> None:
        safe_txt = html.escape(text).replace("\n", "<br>")
        safe_sender = html.escape(sender)
        badge_html = f" <span style='color:#0F766E; font-size:8pt;'>[{html.escape(tag)}]</span>" if tag else ""
        if is_user:
            block = (
                f"<div style='margin:6px 0 6px 28px; padding:7px 10px; background:#DBEAFE; "
                f"border-radius:6px; border:1px solid #93C5FD;'>"
                f"<b style='color:#1E3A8A;'>{safe_sender}</b><br>{safe_txt}</div>"
            )
        else:
            block = (
                f"<div style='margin:6px 28px 6px 0; padding:7px 10px; background:#F8FAFC; "
                f"border-radius:6px; border:1px solid #CBD5E1;'>"
                f"<b style='color:#1B365D;'>{safe_sender}</b>{badge_html}<br>{safe_txt}</div>"
            )
        self.chat_view.append(block)
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _reset_chat(self) -> None:
        self._chat_history.clear()
        self._current_draft = None
        self._last_existing_code = ""
        self.le_code.clear()
        self.le_title.clear()
        self.txt_draft_body.clear()
        self.lbl_draft_info.setText("Started a new LOP conversation. Describe the incident on the left.")
        self.btn_sync.setEnabled(False)
        self.btn_open_match.setVisible(False)
        self._append_welcome()

    def _on_send_clicked(self) -> None:
        prompt = self.txt_prompt.toPlainText().strip()
        if not prompt:
            return
        self.txt_prompt.clear()
        self.submit_prompt(prompt)

    def submit_prompt(self, prompt: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        text = prompt.strip()
        if not text:
            return

        # Keep current manual edits in preview before sending refinement
        if self._current_draft is not None and self.txt_draft_body.toPlainText().strip():
            self._current_draft["code"] = self.le_code.text().strip() or self._current_draft.get("code", "")
            self._current_draft["title_en"] = self.le_title.text().strip() or self._current_draft.get("title_en", "")
            self._current_draft["body_text"] = self.txt_draft_body.toPlainText().strip()

        self._append_bubble("You (Master / Officer)", text, is_user=True)
        self._chat_history.append({"role": "user", "content": text})

        self.btn_send.setEnabled(False)
        self.btn_send.setText("Drafting...")
        self.lbl_status_badge.setText("AI Thinking...")

        prof = self._profile_provider()
        st_cfg = self._studio_settings_provider() if self._studio_settings_provider else {}
        self._worker = _AiWorker(self.engine, text, prof, self._current_draft, self._chat_history, studio_settings=st_cfg, kb=self._kb)
        self._worker.finished_result.connect(self._on_worker_done)
        self._worker.failed_error.connect(self._on_worker_error)
        self._worker.start()

    def _on_worker_done(self, res: Dict[str, Any]) -> None:
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Ask AI\nDraft LOP")
        self._update_status_badge(self._profile_provider().get("ai_settings") or {})

        spec = res.get("spec")
        reply = str(res.get("assistant_reply") or "Draft ready.")
        eng_tag = str(res.get("engine_used") or "AI Assistant")

        self._append_bubble("AI LOP Assistant", reply, is_user=False, tag=eng_tag)
        self._chat_history.append({"role": "assistant", "content": reply})

        if isinstance(spec, dict):
            self._current_draft = spec
            self.le_code.setText(str(spec.get("code", "")))
            g_idx = self.cb_group.findData(int(spec.get("group_num", 2) or 2))
            if g_idx >= 0:
                self.cb_group.setCurrentIndex(g_idx)
            self.le_title.setText(str(spec.get("title_en", "")))
            self.txt_draft_body.setPlainText(str(spec.get("body_text", "")))
            n_tbl = len(spec.get("data_tables") or [])
            self.lbl_draft_info.setText(
                f"Engine: {eng_tag}  |  Letterhead: {spec.get('issuer_type')}  |  "
                f"Sig: {spec.get('signature_style')}  |  Data Tables: {n_tbl}"
            )
            self.btn_sync.setEnabled(True)

        matches = res.get("existing_matches") or []
        if matches:
            m_code, m_title, _ = matches[0]
            self._last_existing_code = str(m_code)
            self.btn_open_match.setText(f"Open Existing Form {m_code} — {m_title[:42]}")
            self.btn_open_match.setVisible(True)
        else:
            self._last_existing_code = ""
            self.btn_open_match.setVisible(False)

    def _on_worker_error(self, err: str) -> None:
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Ask AI\nDraft LOP")
        self._update_status_badge(self._profile_provider().get("ai_settings") or {})
        self._append_bubble("AI LOP Assistant", f"Error: {err}", is_user=False, tag="Error")

    def _on_open_match(self) -> None:
        if self._last_existing_code:
            self.openExistingRequested.emit(self._last_existing_code)

    def _on_sync_to_software(self) -> None:
        if not self._current_draft:
            return
        code = self.le_code.text().strip()
        title_en = self.le_title.text().strip()
        body_text = self.txt_draft_body.toPlainText().strip()
        g_num = int(self.cb_group.currentData() or self._current_draft.get("group_num", 2))

        if not code or not title_en or not body_text:
            QMessageBox.warning(self, "Incomplete Draft", "Code, Title, and Body cannot be empty.")
            return
        if self.engine.is_builtin_code(code):
            code = self.engine.suggest_next_code(g_num)
            self.le_code.setText(code)

        spec = dict(self._current_draft)
        spec["code"] = code
        spec["group_num"] = g_num
        spec["title_en"] = title_en.upper()
        spec["body_text"] = body_text
        self.formSyncedRequested.emit(spec)
