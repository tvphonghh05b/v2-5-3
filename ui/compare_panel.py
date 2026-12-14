from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.ai_providers import PROVIDER_CHOICES, WORK_MODES, run_ai_request
from core.rag_kb import LocalKnowledgeBase


class _CompareWorker(QThread):
    done = Signal(str, dict)
    failed = Signal(str, str)

    def __init__(self, slot: str, provider_id: str, prompt: str, settings: Dict[str, Any], work_mode: str, rag_ctx: str):
        super().__init__()
        self.slot = slot
        self.provider_id = provider_id
        self.prompt = prompt
        self.settings = dict(settings)
        self.work_mode = work_mode
        self.rag_ctx = rag_ctx

    def run(self) -> None:
        try:
            res = run_ai_request(
                self.provider_id,
                self.prompt,
                self.settings,
                work_mode=self.work_mode,
                chat_history=[],
                rag_context=self.rag_ctx,
            )
            self.done.emit(self.slot, res)
        except Exception as exc:
            self.failed.emit(self.slot, str(exc))


class CompareAiPanel(QWidget):
    """Run the exact same coding or technical prompt on 2 AI engines side-by-side and compare."""

    sendToBuilderRequested = Signal(str, dict)  # (project_name, files_map)

    def __init__(self, kb: LocalKnowledgeBase, settings_provider: Callable[[], Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.kb = kb
        self._settings_provider = settings_provider
        self._res_a: Optional[Dict[str, Any]] = None
        self._res_b: Optional[Dict[str, Any]] = None
        self._w_a = None
        self._w_b = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        cfg_bar = QHBoxLayout()
        cfg_bar.setSpacing(6)

        self.cb_a = QComboBox()
        self.cb_b = QComboBox()
        for pid, lbl in PROVIDER_CHOICES:
            if pid == "auto":
                continue
            self.cb_a.addItem(lbl, pid)
            self.cb_b.addItem(lbl, pid)
        self.cb_a.setCurrentIndex(0)  # Gemini
        self.cb_b.setCurrentIndex(4)  # Offline Built-in (or user selects Claude/OpenAI/Ollama)

        self.cb_mode = QComboBox()
        for mid, mlbl in WORK_MODES:
            self.cb_mode.addItem(mlbl, mid)

        self.btn_run = QPushButton("Run Compare (Chạy song song 2 AI)")
        self.btn_run.setObjectName("PrimaryBtn")
        self.btn_run.clicked.connect(self._on_compare)

        cfg_bar.addWidget(QLabel("AI A:"))
        cfg_bar.addWidget(self.cb_a, 1)
        cfg_bar.addWidget(QLabel("vs  AI B:"))
        cfg_bar.addWidget(self.cb_b, 1)
        root.addLayout(cfg_bar)

        cfg_bar2 = QHBoxLayout()
        cfg_bar2.setSpacing(6)
        cfg_bar2.addWidget(QLabel("Chế độ:"))
        cfg_bar2.addWidget(self.cb_mode, 1)
        cfg_bar2.addWidget(self.btn_run)
        root.addLayout(cfg_bar2)

        self.txt_prompt = QPlainTextEdit()
        self.txt_prompt.setMaximumHeight(82)
        self.txt_prompt.setPlaceholderText(
            "Nhập 1 yêu cầu viết code hoặc câu hỏi kỹ thuật máy móc để so sánh chất lượng, tốc độ & mã nguồn của 2 AI song song..."
        )
        root.addWidget(self.txt_prompt)

        split = QSplitter()

        # Left AI A
        gb_a = QGroupBox("Output AI A")
        la = QVBoxLayout(gb_a)
        self.lbl_a = QLabel("Sẵn sàng.")
        self.lbl_a.setStyleSheet("color: #1B365D; font-weight: 600;")
        self.txt_a = QPlainTextEdit()
        self.txt_a.setReadOnly(True)
        self.txt_a.setFont(QFont("Consolas", 9.2))
        self.btn_use_a = QPushButton("Send AI A Code → Software Builder")
        self.btn_use_a.setEnabled(False)
        self.btn_use_a.clicked.connect(lambda: self._send_to_builder(self._res_a))
        la.addWidget(self.lbl_a)
        la.addWidget(self.txt_a, 1)
        la.addWidget(self.btn_use_a)

        # Right AI B
        gb_b = QGroupBox("Output AI B")
        lb = QVBoxLayout(gb_b)
        self.lbl_b = QLabel("Sẵn sàng.")
        self.lbl_b.setStyleSheet("color: #0F766E; font-weight: 600;")
        self.txt_b = QPlainTextEdit()
        self.txt_b.setReadOnly(True)
        self.txt_b.setFont(QFont("Consolas", 9.2))
        self.btn_use_b = QPushButton("Send AI B Code → Software Builder")
        self.btn_use_b.setEnabled(False)
        self.btn_use_b.clicked.connect(lambda: self._send_to_builder(self._res_b))
        lb.addWidget(self.lbl_b)
        lb.addWidget(self.txt_b, 1)
        lb.addWidget(self.btn_use_b)

        split.addWidget(gb_a)
        split.addWidget(gb_b)
        root.addWidget(split, 1)

    def _on_compare(self) -> None:
        prompt = self.txt_prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Thiếu nội dung", "Vui lòng nhập yêu cầu để so sánh 2 AI.")
            return
        settings = self._settings_provider()
        mode = str(self.cb_mode.currentData() or "software_builder")
        rag_ctx = ""
        if settings.get("use_kb_rag", True):
            rag_ctx, _ = self.kb.build_rag_context(prompt, top_k=int(settings.get("rag_top_k", 5) or 5))

        pid_a = str(self.cb_a.currentData())
        pid_b = str(self.cb_b.currentData())

        self._res_a = None
        self._res_b = None
        self.btn_use_a.setEnabled(False)
        self.btn_use_b.setEnabled(False)
        self.txt_a.setPlainText("Đang chạy AI A...")
        self.txt_b.setPlainText("Đang chạy AI B...")
        self.lbl_a.setText(f"Running {pid_a}...")
        self.lbl_b.setText(f"Running {pid_b}...")
        self.btn_run.setEnabled(False)

        self._w_a = _CompareWorker("A", pid_a, prompt, settings, mode, rag_ctx)
        self._w_b = _CompareWorker("B", pid_b, prompt, settings, mode, rag_ctx)
        self._w_a.done.connect(self._on_slot_done)
        self._w_b.done.connect(self._on_slot_done)
        self._w_a.failed.connect(self._on_slot_failed)
        self._w_b.failed.connect(self._on_slot_failed)
        self._w_a.start()
        self._w_b.start()

    def _check_both_finished(self) -> None:
        a_run = self._w_a is not None and self._w_a.isRunning()
        b_run = self._w_b is not None and self._w_b.isRunning()
        if not a_run and not b_run:
            self.btn_run.setEnabled(True)

    def _on_slot_done(self, slot: str, res: Dict[str, Any]) -> None:
        n_files = len(res.get("files") or {})
        meta = f"{res['provider_label']}  |  {res['elapsed_sec']}s  |  {len(res['text']):,} chars  |  {n_files} code file(s)"
        if res.get("fallback_note"):
            meta += f"  [{res['fallback_note']}]"
        if slot == "A":
            self._res_a = res
            self.lbl_a.setText(meta)
            self.txt_a.setPlainText(res["text"])
            self.btn_use_a.setEnabled(n_files > 0)
        else:
            self._res_b = res
            self.lbl_b.setText(meta)
            self.txt_b.setPlainText(res["text"])
            self.btn_use_b.setEnabled(n_files > 0)
        self._check_both_finished()

    def _on_slot_failed(self, slot: str, err: str) -> None:
        if slot == "A":
            self.lbl_a.setText("Error")
            self.txt_a.setPlainText(f"Error: {err}")
        else:
            self.lbl_b.setText("Error")
            self.txt_b.setPlainText(f"Error: {err}")
        self._check_both_finished()

    def _send_to_builder(self, res: Optional[Dict[str, Any]]) -> None:
        if res and res.get("files"):
            self.sendToBuilderRequested.emit(res.get("project_name") or "ComparedProject", res["files"])
