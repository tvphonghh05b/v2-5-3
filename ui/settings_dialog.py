import os
from datetime import datetime
from typing import Any, Dict

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.ai_providers import (
    CLAUDE_MODELS,
    GEMINI_MODELS,
    OLLAMA_MODELS,
    OPENAI_MODELS,
    PROVIDER_CHOICES,
    detect_ollama_models,
    test_provider_connection,
)
from core.storage import backup_studio_data, restore_studio_data


class SettingsDialog(QDialog):
    """Multi-AI Provider Configuration, Local Ollama Discovery, RAG & Backup/Restore."""

    def __init__(self, settings: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.settings = {
            k: (dict(v) if isinstance(v, dict) else v)
            for k, v in settings.items()
        }
        self.restored_backup = False
        self.setWindowTitle("AI Settings — Online Cloud AI, Local Ollama & Backup")
        self.setMinimumSize(650, 560)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        tabs = QTabWidget()

        # ---- TAB 1: GENERAL & MODE ----
        t_gen = QWidget()
        fg = QFormLayout(t_gen)
        fg.setSpacing(8)

        self.cb_provider = QComboBox()
        for pid, lbl in PROVIDER_CHOICES:
            self.cb_provider.addItem(lbl, pid)
        cur_p = str(self.settings.get("active_provider", "auto"))
        idx = self.cb_provider.findData(cur_p)
        if idx >= 0:
            self.cb_provider.setCurrentIndex(idx)
        fg.addRow("Default AI Engine:", self.cb_provider)

        self.chk_rag = QCheckBox("Tự động tìm & nạp ngữ cảnh từ Big Data Knowledge Base (Offline RAG)")
        self.chk_rag.setChecked(bool(self.settings.get("use_kb_rag", True)))
        fg.addRow("", self.chk_rag)

        self.sp_topk = QSpinBox()
        self.sp_topk.setRange(1, 15)
        self.sp_topk.setValue(int(self.settings.get("rag_top_k", 5) or 5))
        fg.addRow("RAG Top-K Chunks:", self.sp_topk)

        self.sp_temp = QDoubleSpinBox()
        self.sp_temp.setRange(0.0, 1.5)
        self.sp_temp.setSingleStep(0.05)
        self.sp_temp.setValue(float(self.settings.get("temperature", 0.25)))
        fg.addRow("Temperature (0.2 = chuẩn code):", self.sp_temp)

        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(15, 300)
        self.sp_timeout.setSuffix(" giây")
        self.sp_timeout.setValue(int(self.settings.get("timeout_sec", 60) or 60))
        fg.addRow("Request Timeout:", self.sp_timeout)

        # HTTP / HTTPS Proxy box (for restricted corporate / shipboard networks)
        gb_px = QGroupBox("Cấu hình HTTP / HTTPS Proxy (Cho mạng có tường lửa / mạng công ty)")
        fpx = QFormLayout(gb_px)
        pcfg = self.settings.get("proxy") or {}
        self.chk_proxy = QCheckBox("Bật Proxy khi gọi Cloud AI (Gemini / Claude / OpenAI / DeepSeek)")
        self.chk_proxy.setChecked(bool(pcfg.get("enabled", False)))
        self.le_proxy_url = QLineEdit(str(pcfg.get("url", "") or ""))
        self.le_proxy_url.setPlaceholderText("Ví dụ: http://127.0.0.1:10809  hoặc  http://user:pass@proxy-host:8080")
        lbl_px_note = QLabel("Lưu ý: Kết nối cục bộ (Ollama / LM Studio tại localhost) luôn bỏ qua Proxy tự động.")
        lbl_px_note.setStyleSheet("color: #475569; font-size: 8.3pt;")
        fpx.addRow("", self.chk_proxy)
        fpx.addRow("Proxy URL:", self.le_proxy_url)
        fpx.addRow("", lbl_px_note)
        fg.addRow(gb_px)

        # Backup / Restore box
        gb_bak = QGroupBox("Sao lưu / Chuyển toàn bộ dữ liệu (Cài đặt + Phiên Chat + Big Data KB)")
        bl = QHBoxLayout(gb_bak)
        btn_bak = QPushButton("Backup All Data (.zip)...")
        btn_bak.clicked.connect(self._on_backup)
        btn_res = QPushButton("Restore From Backup (.zip)...")
        btn_res.clicked.connect(self._on_restore)
        bl.addWidget(btn_bak)
        bl.addWidget(btn_res)
        bl.addStretch(1)
        fg.addRow(gb_bak)
        tabs.addTab(t_gen, "General & Backup")

        # ---- TAB 2: GOOGLE GEMINI ----
        t_gem = QWidget()
        f_gem = QFormLayout(t_gem)
        gcfg = self.settings.get("gemini") or {}
        self.le_gem_key = QLineEdit(str(gcfg.get("api_key", "") or ""))
        self.le_gem_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_gem_key.setPlaceholderText("Dán Google Gemini API Key (lấy tại aistudio.google.com)")
        self.cb_gem_model = QComboBox()
        self.cb_gem_model.setEditable(True)
        for m in GEMINI_MODELS:
            self.cb_gem_model.addItem(m)
        self.cb_gem_model.setCurrentText(str(gcfg.get("model", "gemini-4-neon") or "gemini-4-neon"))
        btn_t_gem = QPushButton("Test Gemini Connection")
        btn_t_gem.clicked.connect(lambda: self._test_one("gemini"))
        f_gem.addRow("Gemini API Key:", self.le_gem_key)
        f_gem.addRow("Gemini Model:", self.cb_gem_model)
        f_gem.addRow("", btn_t_gem)
        f_gem.addRow(QLabel("Hỗ trợ cả văn bản + đính kèm ảnh/sơ đồ kỹ thuật (Multimodal)."))
        tabs.addTab(t_gem, "Google Gemini")

        # ---- TAB 3: ANTHROPIC CLAUDE ----
        t_cl = QWidget()
        f_cl = QFormLayout(t_cl)
        ccfg = self.settings.get("claude") or {}
        self.le_cl_key = QLineEdit(str(ccfg.get("api_key", "") or ""))
        self.le_cl_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_cl_key.setPlaceholderText("Dán Anthropic Claude API Key (sk-ant-...)")
        self.cb_cl_model = QComboBox()
        self.cb_cl_model.setEditable(True)
        for m in CLAUDE_MODELS:
            self.cb_cl_model.addItem(m)
        self.cb_cl_model.setCurrentText(str(ccfg.get("model", "claude-opus-5-5") or "claude-opus-5-5"))
        self.le_cl_url = QLineEdit(str(ccfg.get("base_url", "https://api.anthropic.com/v1/messages") or ""))
        btn_t_cl = QPushButton("Test Claude Connection")
        btn_t_cl.clicked.connect(lambda: self._test_one("claude"))
        f_cl.addRow("Claude API Key:", self.le_cl_key)
        f_cl.addRow("Claude Model:", self.cb_cl_model)
        f_cl.addRow("Endpoint URL:", self.le_cl_url)
        f_cl.addRow("", btn_t_cl)
        tabs.addTab(t_cl, "Anthropic Claude")

        # ---- TAB 4: OPENAI / DEEPSEEK / PROXY ----
        t_oa = QWidget()
        f_oa = QFormLayout(t_oa)
        ocfg = self.settings.get("openai") or {}
        self.le_oa_url = QLineEdit(str(ocfg.get("base_url", "https://api.openai.com/v1") or ""))
        self.le_oa_url.setPlaceholderText("https://api.openai.com/v1  hoặc  https://api.deepseek.com/v1  hoặc  http://localhost:1234/v1")
        self.le_oa_key = QLineEdit(str(ocfg.get("api_key", "") or ""))
        self.le_oa_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_oa_key.setPlaceholderText("API Key (để trống nếu dùng LM Studio local)")
        self.cb_oa_model = QComboBox()
        self.cb_oa_model.setEditable(True)
        for m in OPENAI_MODELS:
            self.cb_oa_model.addItem(m)
        self.cb_oa_model.setCurrentText(str(ocfg.get("model", "gpt-6.2-sol") or "gpt-6.2-sol"))

        preset_row = QHBoxLayout()
        btn_p_oa = QPushButton("Preset: OpenAI")
        btn_p_oa.clicked.connect(lambda: (self.le_oa_url.setText("https://api.openai.com/v1"), self.cb_oa_model.setCurrentText("gpt-6.2-sol")))
        btn_p_ds = QPushButton("Preset: DeepSeek")
        btn_p_ds.clicked.connect(lambda: (self.le_oa_url.setText("https://api.deepseek.com/v1"), self.cb_oa_model.setCurrentText("deepseek-chat")))
        btn_p_lm = QPushButton("Preset: LM Studio Local")
        btn_p_lm.clicked.connect(lambda: (self.le_oa_url.setText("http://localhost:1234/v1"), self.cb_oa_model.setCurrentText("local-model")))
        preset_row.addWidget(btn_p_oa)
        preset_row.addWidget(btn_p_ds)
        preset_row.addWidget(btn_p_lm)

        btn_t_oa = QPushButton("Test OpenAI / DeepSeek Connection")
        btn_t_oa.clicked.connect(lambda: self._test_one("openai"))

        f_oa.addRow("Quick Presets:", preset_row)
        f_oa.addRow("Base URL:", self.le_oa_url)
        f_oa.addRow("API Key:", self.le_oa_key)
        f_oa.addRow("Model:", self.cb_oa_model)
        f_oa.addRow("", btn_t_oa)
        tabs.addTab(t_oa, "OpenAI / DeepSeek / LM Studio")

        # ---- TAB 5: LOCAL OFFLINE OLLAMA ----
        t_ol = QWidget()
        f_ol = QFormLayout(t_ol)
        olcfg = self.settings.get("ollama") or {}
        self.le_ol_url = QLineEdit(str(olcfg.get("base_url", "http://localhost:11434") or "http://localhost:11434"))
        ol_m_row = QHBoxLayout()
        self.cb_ol_model = QComboBox()
        self.cb_ol_model.setEditable(True)
        for m in OLLAMA_MODELS:
            self.cb_ol_model.addItem(m)
        self.cb_ol_model.setCurrentText(str(olcfg.get("model", "qwen3-coder:30b") or "qwen3-coder:30b"))
        btn_det = QPushButton("Detect Local Models")
        btn_det.clicked.connect(self._detect_ollama)
        ol_m_row.addWidget(self.cb_ol_model, 1)
        ol_m_row.addWidget(btn_det)

        btn_t_ol = QPushButton("Test Local Ollama")
        btn_t_ol.clicked.connect(lambda: self._test_one("ollama"))
        tip_ol = QLabel(
            "Chạy AI viết code 100% Offline trên máy Windows:\n"
            "1. Cài Ollama (ollama.com)\n"
            "2. Mở CMD chạy:  ollama pull qwen3-coder:8b   (máy 16GB RAM)  hoặc  ollama pull qwen3-coder:30b   (máy 32GB RAM / 24GB GPU)\n"
            "3. Bấm 'Detect Local Models' để phần mềm tự nhận diện."
        )
        tip_ol.setWordWrap(True)
        tip_ol.setStyleSheet("color: #334E68; font-size: 8.6pt; padding-top: 6px;")

        f_ol.addRow("Ollama URL:", self.le_ol_url)
        f_ol.addRow("Local Model:", ol_m_row)
        f_ol.addRow("", btn_t_ol)
        f_ol.addRow(tip_ol)
        tabs.addTab(t_ol, "Local Offline (Ollama)")

        root.addWidget(tabs, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _collect(self) -> Dict[str, Any]:
        s = dict(self.settings)
        s["active_provider"] = str(self.cb_provider.currentData() or "auto")
        s["use_kb_rag"] = self.chk_rag.isChecked()
        s["rag_top_k"] = int(self.sp_topk.value())
        s["temperature"] = float(self.sp_temp.value())
        s["timeout_sec"] = int(self.sp_timeout.value())
        s["gemini"] = {
            "api_key": self.le_gem_key.text().strip(),
            "model": self.cb_gem_model.currentText().strip() or "gemini-4-neon",
        }
        s["claude"] = {
            "api_key": self.le_cl_key.text().strip(),
            "model": self.cb_cl_model.currentText().strip() or "claude-opus-5-5",
            "base_url": self.le_cl_url.text().strip() or "https://api.anthropic.com/v1/messages",
        }
        s["openai"] = {
            "base_url": self.le_oa_url.text().strip() or "https://api.openai.com/v1",
            "api_key": self.le_oa_key.text().strip(),
            "model": self.cb_oa_model.currentText().strip() or "gpt-6.2-sol",
        }
        prev_ol = dict(self.settings.get("ollama") or {})
        prev_ol["base_url"] = self.le_ol_url.text().strip() or "http://localhost:11434"
        prev_ol["model"] = self.cb_ol_model.currentText().strip() or "qwen3-coder:8b"
        s["ollama"] = prev_ol
        s["proxy"] = {
            "enabled": self.chk_proxy.isChecked(),
            "url": self.le_proxy_url.text().strip(),
        }
        return s

    def _detect_ollama(self) -> None:
        url = self.le_ol_url.text().strip() or "http://localhost:11434"
        models = detect_ollama_models(url, timeout=3)
        if not models:
            QMessageBox.information(self, "Ollama", f"Không tìm thấy máy chủ Ollama đang chạy tại {url}.")
            return
        self.cb_ol_model.clear()
        for m in models:
            self.cb_ol_model.addItem(m)
        self.cb_ol_model.setCurrentIndex(0)
        QMessageBox.information(self, "Ollama Models", f"Đã tìm thấy {len(models)} model:\n" + ", ".join(models))

    def _test_one(self, pid: str) -> None:
        ok, msg = test_provider_connection(pid, self._collect())
        if ok:
            QMessageBox.information(self, "Connection OK", msg)
        else:
            QMessageBox.warning(self, "Connection Check", msg)

    def _on_backup(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        suggested = os.path.join(os.path.expanduser("~/Documents"), f"Personal_AI_Studio_Backup_{stamp}.zip")
        out, _ = QFileDialog.getSaveFileName(self, "Backup Studio Data (.zip)", suggested, "ZIP (*.zip)")
        if not out:
            return
        try:
            n = backup_studio_data(out)
            QMessageBox.information(self, "Backup OK", f"Đã sao lưu {n} tệp (Cài đặt + Chat + Big Data KB) vào:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Backup Error", str(exc))

    def _on_restore(self) -> None:
        in_p, _ = QFileDialog.getOpenFileName(self, "Restore Studio Backup (.zip)", "", "ZIP (*.zip)")
        if not in_p:
            return
        ans = QMessageBox.question(
            self, "Restore Backup", "Khôi phục toàn bộ dữ liệu từ bản sao lưu này?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            n = restore_studio_data(in_p)
            self.restored_backup = True
            QMessageBox.information(self, "Restore OK", f"Đã khôi phục {n} tệp thành công.")
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Restore Error", str(exc))

    def _on_save(self) -> None:
        self.settings = self._collect()
        self.accept()

    def get_settings(self) -> Dict[str, Any]:
        return self.settings
