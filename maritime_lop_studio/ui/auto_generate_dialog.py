from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from maritime_lop_studio.core.ai_lop_assistant import draft_lop_with_ai
from maritime_lop_studio.core.auto_form_generator import (
    MARITIME_BLUEPRINTS,
    find_matching_existing_forms,
    generate_form_spec,
)
from maritime_lop_studio.core.docx_engine import GROUPS, MaritimeFormEngine


class _AutoGenWorker(QThread):
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        engine: MaritimeFormEngine,
        topic: str,
        extra_details: str,
        group_override: int,
        include_table: bool,
        use_ai_llm: bool,
        profile: Dict[str, Any],
        studio_settings: Dict[str, Any],
        kb=None,
    ):
        super().__init__()
        self.engine = engine
        self.topic = topic
        self.extra_details = extra_details
        self.group_override = group_override
        self.include_table = include_table
        self.use_ai_llm = use_ai_llm
        self.profile = dict(profile)
        self.studio_settings = dict(studio_settings)
        self.kb = kb

    def run(self) -> None:
        try:
            if self.use_ai_llm:
                res = draft_lop_with_ai(
                    self.engine,
                    user_prompt=self.topic,
                    profile=self.profile,
                    current_draft=None,
                    chat_history=[],
                    studio_settings=self.studio_settings,
                    extra_details=self.extra_details,
                    group_override=self.group_override,
                    include_table=self.include_table,
                    kb=self.kb,
                )
                self.finished_ok.emit(res)
            else:
                spec, src_lbl = generate_form_spec(
                    self.engine,
                    topic=self.topic,
                    extra_details=self.extra_details,
                    group_override=self.group_override,
                    include_table=self.include_table,
                )
                self.finished_ok.emit({"spec": spec, "engine_used": src_lbl, "assistant_reply": ""})
        except Exception as exc:
            self.failed.emit(str(exc))


class AutoGenerateFormDialog(QDialog):
    """
    Hybrid AI + 30-Blueprint Maritime Legal LOP Generator:
    - Translates Vietnamese / English incident descriptions into P&I-Club-grade formal English LOPs
    - Uses Personal AI Studio's active Cloud AI / Local Ollama when available, with instant fallback
      to 30 curated IMO Blueprints & Semantic Maritime Legal Synthesizer (zero raw Vietnamese leaks).
    """

    def __init__(
        self,
        engine: MaritimeFormEngine,
        initial_query: str = "",
        profile: Optional[Dict[str, Any]] = None,
        studio_settings_provider: Optional[Callable[[], Dict[str, Any]]] = None,
        kb=None,
        parent=None,
    ):
        super().__init__(parent)
        self.engine = engine
        self._profile = dict(profile or {})
        self._studio_settings_provider = studio_settings_provider
        self._kb = kb
        self.open_existing_code: str = ""
        self.generated_spec: Optional[Dict[str, Any]] = None
        self._current_spec: Optional[Dict[str, Any]] = None
        self._worker: Optional[_AutoGenWorker] = None

        self.setWindowTitle("Auto-Generate P&I Grade LOP Form  |  Tự động soạn biểu mẫu LOP chuẩn Hàng hải Quốc tế")
        self.setMinimumSize(860, 710)
        self._build_ui()

        if initial_query.strip():
            self.le_topic.setText(initial_query.strip())
            self._on_check_and_generate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # ---- STEP 1: DESCRIBE SITUATION OR PICK QUICK BLUEPRINT ----
        top_box = QGroupBox("Step 1 — Mô tả tình huống (Tiếng Việt hoặc Tiếng Anh) hoặc Chọn từ 30 Mẫu IMO có sẵn")
        flay = QFormLayout(top_box)
        flay.setSpacing(6)

        topic_row = QHBoxLayout()
        self.le_topic = QLineEdit()
        self.le_topic.setPlaceholderText(
            "vd: Công nhân bờ dùng cẩu tàu làm hỏng cáp cẩu do bất cẩn / Nước ngọt sà lan bị mặn / Pilot boat damaged pilot ladder..."
        )
        self.le_topic.returnPressed.connect(self._on_check_and_generate)
        self.btn_gen = QPushButton("Check & Auto-Generate")
        self.btn_gen.setStyleSheet(
            "background-color: #1D4ED8; color: #FFFFFF; font-weight: bold; padding: 6px 14px; border-radius: 4px;"
        )
        self.btn_gen.clicked.connect(self._on_check_and_generate)
        topic_row.addWidget(self.le_topic, 1)
        topic_row.addWidget(self.btn_gen)
        flay.addRow("Situation / Form Needed:", topic_row)

        bp_row = QHBoxLayout()
        self.cb_bp = QComboBox()
        self.cb_bp.addItem(f"— Chọn nhanh từ {len(MARITIME_BLUEPRINTS)} Biểu mẫu chuẩn IMO / P&I —", "")
        for k, bp in MARITIME_BLUEPRINTS.items():
            self.cb_bp.addItem(f"[Group {bp['group_num']}] {bp['name']}", k)
        self.cb_bp.currentIndexChanged.connect(self._on_blueprint_picked)
        bp_row.addWidget(self.cb_bp, 1)
        flay.addRow("Quick IMO Blueprints:", bp_row)

        opts_row = QHBoxLayout()
        self.cb_group = QComboBox()
        self.cb_group.addItem("Auto-Detect Group (Recommended)", 0)
        for g_num in sorted(GROUPS.keys()):
            g_en, _ = GROUPS[g_num]
            self.cb_group.addItem(f"Group {g_num}: {g_en}", g_num)
        self.chk_use_ai = QCheckBox("Dùng AI (Cloud / Ollama) để soạn sâu theo tình huống")
        self.chk_use_ai.setChecked(True)
        self.chk_use_ai.setToolTip(
            "Tự động gọi Cloud AI hoặc Local Ollama từ Personal AI Studio để soạn LOP chuẩn tiếng Anh P&I; "
            "nếu không có mạng/model sẽ tự dùng bộ 30 mẫu chuẩn IMO & Legal Synthesizer."
        )
        self.chk_table = QCheckBox("Include Data Table")
        self.chk_table.setChecked(True)
        opts_row.addWidget(self.cb_group, 1)
        opts_row.addWidget(self.chk_use_ai)
        opts_row.addWidget(self.chk_table)
        flay.addRow("Options:", opts_row)

        self.txt_details = QPlainTextEdit()
        self.txt_details.setMaximumHeight(60)
        self.txt_details.setPlaceholderText(
            "Tùy chọn: Ghi thêm chi tiết thực tế (vd: Crane No. 2, hoisting wire kinked, Stevedore Foreman Mr. X) — mỗi ý 1 dòng..."
        )
        flay.addRow("Key Facts (Optional):", self.txt_details)

        root.addWidget(top_box)

        # ---- STEP 2: EXISTING LIBRARY MATCH CHECK ----
        self.match_box = QGroupBox("Library Check — Biểu mẫu liên quan đã có sẵn trong phần mềm")
        m_lay = QVBoxLayout(self.match_box)
        m_lay.setSpacing(4)
        self.lbl_match_status = QLabel("Nhập tình huống ở trên rồi bấm 'Check & Auto-Generate'.")
        self.lbl_match_status.setStyleSheet("color: #334E68; font-size: 8.8pt;")
        self.lbl_match_status.setWordWrap(True)
        self.lst_matches = QListWidget()
        self.lst_matches.setMaximumHeight(72)
        self.lst_matches.setVisible(False)
        self.lst_matches.itemDoubleClicked.connect(self._on_open_existing)
        self.btn_open_existing = QPushButton("Open Selected Existing Form Instead")
        self.btn_open_existing.setVisible(False)
        self.btn_open_existing.clicked.connect(self._on_open_existing)
        m_lay.addWidget(self.lbl_match_status)
        m_lay.addWidget(self.lst_matches)
        m_lay.addWidget(self.btn_open_existing)
        root.addWidget(self.match_box)

        # ---- STEP 3: AUTO-GENERATED FORM PREVIEW (EDITABLE BEFORE SYNC) ----
        prev_box = QGroupBox("Step 2 — Bản thảo LOP tiếng Anh chuẩn P&I (Có thể sửa trực tiếp trước khi đồng bộ)")
        p_lay = QVBoxLayout(prev_box)
        p_lay.setSpacing(5)

        meta_row = QHBoxLayout()
        self.le_gen_code = QLineEdit()
        self.le_gen_code.setFixedWidth(78)
        self.le_gen_title = QLineEdit()
        self.le_gen_title.setPlaceholderText("Formal English LOP Title will appear here...")
        meta_row.addWidget(QLabel("Code:"))
        meta_row.addWidget(self.le_gen_code)
        meta_row.addWidget(QLabel("Title:"))
        meta_row.addWidget(self.le_gen_title, 1)
        p_lay.addLayout(meta_row)

        self.lbl_gen_meta = QLabel("")
        self.lbl_gen_meta.setStyleSheet("color: #15803D; font-size: 8.5pt; font-weight: 600;")
        self.lbl_gen_meta.setWordWrap(True)
        p_lay.addWidget(self.lbl_gen_meta)

        self.txt_preview_body = QPlainTextEdit()
        self.txt_preview_body.setPlaceholderText("Generated P&I-grade formal English LOP body will appear here...")
        p_lay.addWidget(self.txt_preview_body, 1)
        root.addWidget(prev_box, 1)

        # ---- BOTTOM BUTTONS ----
        bot = QHBoxLayout()
        self.btn_use_bp_only = QPushButton("Dùng Mẫu Chuẩn Offline (Tức thì)")
        self.btn_use_bp_only.setToolTip("Soạn tức thì bằng bộ 30 biểu mẫu chuẩn IMO / P&I không cần chờ AI")
        self.btn_use_bp_only.clicked.connect(self._on_generate_offline_only)
        bot.addWidget(self.btn_use_bp_only)
        bot.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_sync = QPushButton("Generate & Sync to Software (Full Auto Mode)")
        self.btn_sync.setStyleSheet(
            "background-color: #15803D; color: #FFFFFF; font-weight: bold; padding: 7px 16px; border-radius: 4px;"
        )
        self.btn_sync.setEnabled(False)
        self.btn_sync.clicked.connect(self._on_confirm_sync)
        bot.addWidget(btn_cancel)
        bot.addWidget(self.btn_sync)
        root.addLayout(bot)

    def _on_blueprint_picked(self) -> None:
        bp_key = self.cb_bp.currentData()
        if not bp_key:
            return
        bp = MARITIME_BLUEPRINTS[bp_key]
        self.le_topic.setText(bp["name"])
        self._start_generation(use_ai_llm=False)

    def _on_check_and_generate(self) -> None:
        self._start_generation(use_ai_llm=self.chk_use_ai.isChecked())

    def _on_generate_offline_only(self) -> None:
        self._start_generation(use_ai_llm=False)

    def _start_generation(self, use_ai_llm: bool) -> None:
        topic = self.le_topic.text().strip()
        if not topic:
            QMessageBox.warning(self, "Enter Situation", "Vui lòng mô tả tình huống cần lập LOP (hoặc chọn 1 mẫu chuẩn IMO).")
            return
        if self._worker is not None and self._worker.isRunning():
            return

        # 1. Library match check
        matches = find_matching_existing_forms(self.engine, topic, limit=4)
        self.lst_matches.clear()
        if matches:
            for _score, fs in matches:
                it = QListWidgetItem(f"Form {fs.code} — {fs.title_en}  ({fs.title_vn})")
                it.setData(Qt.ItemDataRole.UserRole, fs.code)
                self.lst_matches.addItem(it)
            self.lst_matches.setCurrentRow(0)
            self.lst_matches.setVisible(True)
            self.btn_open_existing.setVisible(True)
            self.lbl_match_status.setText(
                f"Tìm thấy {len(matches)} biểu mẫu liên quan sẵn có trong thư viện. Bạn có thể mở mẫu sẵn có hoặc dùng mẫu mới bên dưới:"
            )
            self.lbl_match_status.setStyleSheet("color: #B45309; font-weight: 600; font-size: 8.8pt;")
        else:
            self.lst_matches.setVisible(False)
            self.btn_open_existing.setVisible(False)
            self.lbl_match_status.setText(
                "Chưa có biểu mẫu trùng khớp hoàn toàn — đang soạn biểu mẫu mới chuẩn tiếng Anh Hàng hải P&I..."
            )
            self.lbl_match_status.setStyleSheet("color: #15803D; font-weight: 600; font-size: 8.8pt;")

        self.btn_gen.setEnabled(False)
        self.btn_use_bp_only.setEnabled(False)
        self.btn_sync.setEnabled(False)
        self.btn_gen.setText("Đang soạn LOP..." if use_ai_llm else "Đang tạo...")
        self.lbl_gen_meta.setText(
            "Đang kết nối AI Engine (Cloud / Local Ollama) để soạn thảo chuẩn P&I..."
            if use_ai_llm
            else "Đang áp dụng bộ Biểu mẫu chuẩn IMO / Maritime Legal Engine..."
        )

        st_settings = self._studio_settings_provider() if self._studio_settings_provider else {}
        self._worker = _AutoGenWorker(
            engine=self.engine,
            topic=topic,
            extra_details=self.txt_details.toPlainText().strip(),
            group_override=int(self.cb_group.currentData() or 0),
            include_table=self.chk_table.isChecked(),
            use_ai_llm=use_ai_llm,
            profile=self._profile,
            studio_settings=st_settings or {},
            kb=self._kb,
        )
        self._worker.finished_ok.connect(self._on_generation_done)
        self._worker.failed.connect(self._on_generation_failed)
        self._worker.start()

    def _on_generation_done(self, res: Dict[str, Any]) -> None:
        self.btn_gen.setEnabled(True)
        self.btn_use_bp_only.setEnabled(True)
        self.btn_gen.setText("Check & Auto-Generate")

        spec = res.get("spec")
        if not isinstance(spec, dict):
            self.lbl_gen_meta.setText("Không tạo được bản thảo hợp lệ.")
            return
        self._current_spec = spec
        self.le_gen_code.setText(str(spec.get("code", "")))
        self.le_gen_title.setText(str(spec.get("title_en", "")))
        self.txt_preview_body.setPlainText(str(spec.get("body_text", "")))
        tbl_info = f" | Data Table: {len(spec.get('data_tables') or [])}"
        eng_lbl = str(res.get("engine_used") or "Maritime Legal Engine")
        self.lbl_gen_meta.setText(
            f"Engine: {eng_lbl}   |   Group {spec['group_num']}   |   Letterhead: {spec['issuer_type']}   |   Sig: {spec['signature_style']}{tbl_info}"
        )
        self.btn_sync.setEnabled(True)

    def _on_generation_failed(self, err: str) -> None:
        self.btn_gen.setEnabled(True)
        self.btn_use_bp_only.setEnabled(True)
        self.btn_gen.setText("Check & Auto-Generate")
        self.lbl_gen_meta.setText(f"Lỗi tạo mẫu: {err}")
        QMessageBox.warning(self, "Auto-Generate Error", err)

    def _on_open_existing(self) -> None:
        item = self.lst_matches.currentItem()
        if not item:
            return
        code = item.data(Qt.ItemDataRole.UserRole)
        if code:
            self.open_existing_code = str(code)
            self.accept()

    def _on_confirm_sync(self) -> None:
        if not self._current_spec:
            return
        code = self.le_gen_code.text().strip()
        title_en = self.le_gen_title.text().strip()
        body_text = self.txt_preview_body.toPlainText().strip()
        if not code or not title_en or not body_text:
            QMessageBox.warning(self, "Incomplete Form", "Code, Title, and Body cannot be empty.")
            return
        if self.engine.is_builtin_code(code):
            QMessageBox.warning(
                self,
                "Code Reserved",
                f"Code '{code}' belongs to a built-in form. Please pick another code (e.g. {self.engine.suggest_next_code(self._current_spec['group_num'])}).",
            )
            return

        spec = dict(self._current_spec)
        spec["code"] = code
        spec["title_en"] = title_en.upper()
        spec["body_text"] = body_text
        self.generated_spec = spec
        self.accept()
