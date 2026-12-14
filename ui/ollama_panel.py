import os
import threading
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.ollama_manager import (
    EmbeddedOllamaManager,
    RECOMMENDED_OLLAMA_MODELS,
    TransferCancelledError,
)
from core.rag_kb import LocalKnowledgeBase
from core.storage import APP_VERSION
from ui.update_dialog import SoftwareUpdateDialog


class _OllamaTaskWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(str, dict)
    cancelled = Signal(str, str)
    failed = Signal(str, str)

    def __init__(self, task: str, mgr: EmbeddedOllamaManager, params: Dict[str, Any]):
        super().__init__()
        self.task = task  # "start" | "stop" | "download_runtime" | "import_zip" | "pull" | "delete" | "create_custom"
        self.mgr = mgr
        self.params = dict(params)
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        self.cancel_event.set()
        self.mgr.abort_active_transfer()

    def run(self) -> None:
        try:
            cb = lambda c, t, m: self.progress.emit(c, t, m)
            if self.task == "start":
                ok, msg = self.mgr.start_server(self.params["settings"])
                self.done.emit("start", {"ok": ok, "message": msg})
            elif self.task == "stop":
                ok, msg = self.mgr.stop_server()
                self.done.emit("stop", {"ok": ok, "message": msg})
            elif self.task == "download_runtime":
                res = self.mgr.download_and_install_runtime(
                    self.params["settings"],
                    progress_cb=cb,
                    cancel_event=self.cancel_event,
                )
                if self.cancel_event.is_set():
                    raise TransferCancelledError("Đã hủy tải Ollama Engine.")
                ok, msg = self.mgr.start_server(self.params["settings"])
                res["started"] = ok
                res["start_message"] = msg
                self.done.emit("download_runtime", res)
            elif self.task == "import_zip":
                res = self.mgr.install_runtime_from_zip(
                    self.params["zip_path"],
                    progress_cb=cb,
                    cancel_event=self.cancel_event,
                )
                if self.cancel_event.is_set():
                    raise TransferCancelledError("Đã hủy nạp Ollama từ ZIP.")
                ok, msg = self.mgr.start_server(self.params["settings"])
                res["started"] = ok
                res["start_message"] = msg
                self.done.emit("import_zip", res)
            elif self.task == "pull":
                res = self.mgr.pull_model(
                    self.params["base_url"],
                    self.params["model_name"],
                    progress_cb=cb,
                    cancel_event=self.cancel_event,
                )
                self.done.emit("pull", res)
            elif self.task == "delete":
                self.mgr.delete_model(self.params["base_url"], self.params["model_name"])
                self.done.emit("delete", {"model": self.params["model_name"]})
            elif self.task == "create_custom":
                res = self.mgr.create_custom_model_from_kb(
                    self.params["base_url"],
                    self.params["new_model"],
                    self.params["base_model"],
                    self.params["kb"],
                    progress_cb=cb,
                )
                self.done.emit("create_custom", res)
        except TransferCancelledError as ce:
            self.cancelled.emit(self.task, str(ce))
        except Exception as exc:
            if self.cancel_event.is_set():
                self.cancelled.emit(self.task, "Đã hủy tác vụ theo yêu cầu.")
            else:
                self.failed.emit(self.task, str(exc))


class OllamaPanel(QWidget):
    """
    Embedded Ollama Offline AI Manager inside Personal AI Studio:
    - Clean zero-overflow responsive layout
    - Up-to-date partial download checkpointing & 5s auto-resume on network drops
    - Hard Cancel button that stops ALL loading & countdowns immediately and resets Resume to normal
    """

    ollamaConfigUpdated = Signal(dict)
    activateOllamaModelRequested = Signal(str)

    def __init__(
        self,
        mgr: EmbeddedOllamaManager,
        kb: LocalKnowledgeBase,
        settings_provider: Callable[[], Dict[str, Any]],
        parent=None,
    ):
        super().__init__(parent)
        self.mgr = mgr
        self.kb = kb
        self._settings_provider = settings_provider
        self._models_cache: List[Dict[str, Any]] = []
        self._worker: Optional[_OllamaTaskWorker] = None
        self._user_cancelled: bool = False
        self._resume_countdown_sec: int = 0
        self._pending_resume_spec: Optional[Dict[str, Any]] = None
        self._build_ui()
        self.refresh_status()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        self._auto_resume_timer = QTimer(self)
        self._auto_resume_timer.setInterval(1000)
        self._auto_resume_timer.timeout.connect(self._on_auto_resume_tick)

        # ---- STATUS HEADER CARD ----
        status_card = QFrame()
        status_card.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1px solid #BFDBFE; "
            "border-left: 5px solid #0F766E; border-radius: 6px; }"
        )
        sc_lay = QVBoxLayout(status_card)
        sc_lay.setContentsMargins(12, 8, 12, 8)
        sc_lay.setSpacing(3)

        self.lbl_status_title = QLabel("Đang kiểm tra trạng thái Ollama...")
        self.lbl_status_title.setStyleSheet("font-weight: bold; font-size: 10.2pt; color: #0F172A; border: none;")
        self.lbl_status_title.setWordWrap(True)

        self.lbl_status_paths = QLabel("")
        self.lbl_status_paths.setStyleSheet("font-size: 8.5pt; color: #334E68; border: none;")
        self.lbl_status_paths.setWordWrap(True)

        sc_lay.addWidget(self.lbl_status_title)
        sc_lay.addWidget(self.lbl_status_paths)
        root.addWidget(status_card)

        # ---- SECTION 1: ENGINE CONTROLS (CLEAN 3-ROW LAYOUT — ZERO OVERFLOW) ----
        gb_eng = QGroupBox("1. Quản lý Động cơ Ollama Tích hợp (Embedded Runtime)")
        el = QVBoxLayout(gb_eng)
        el.setSpacing(7)

        # Row 1: Server lifecycle + App Update
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.btn_start = QPushButton("▶ Khởi động Ollama")
        self.btn_start.setObjectName("SaveBtn")
        self.btn_start.clicked.connect(self._on_start_server)

        self.btn_stop_srv = QPushButton("⏹ Dừng Ollama")
        self.btn_stop_srv.setObjectName("DangerBtn")
        self.btn_stop_srv.clicked.connect(self._on_stop_server)

        btn_ref = QPushButton("Làm mới")
        btn_ref.clicked.connect(self.refresh_status)

        self.btn_update_app = QPushButton("🔄 Update Phần mềm")
        self.btn_update_app.setObjectName("PrimaryBtn")
        self.btn_update_app.setToolTip(f"Kiểm tra & nâng cấp phiên bản Personal AI Studio (Hiện tại: v{APP_VERSION})")
        self.btn_update_app.clicked.connect(self._on_open_update_dialog)

        row1.addWidget(self.btn_start)
        row1.addWidget(self.btn_stop_srv)
        row1.addWidget(btn_ref)
        row1.addStretch(1)
        row1.addWidget(self.btn_update_app)
        el.addLayout(row1)

        # Row 2: Install / Import Runtime + Models Folder
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_dl_rt = QPushButton("⬇ Tải & Tích hợp Ollama (Online)")
        self.btn_dl_rt.setObjectName("PrimaryBtn")
        self.btn_dl_rt.setToolTip("Tải gói ollama-windows-amd64.zip chính thức (hỗ trợ lưu tiến trình & Resume nếu mất mạng)")
        self.btn_dl_rt.clicked.connect(self._on_download_runtime)

        self.btn_imp_zip = QPushButton("📦 Nạp Ollama từ .ZIP (USB Offline)")
        self.btn_imp_zip.setObjectName("DictBtn")
        self.btn_imp_zip.setToolTip("Chọn file ollama-windows-amd64.zip chép sẵn từ USB để tích hợp 100% Offline")
        self.btn_imp_zip.clicked.connect(self._on_import_runtime_zip)

        btn_mdir = QPushButton("📁 Đổi thư mục Model (Ổ D: / USB)...")
        btn_mdir.setToolTip("Chọn thư mục chứa trọng số AI (OLLAMA_MODELS)")
        btn_mdir.clicked.connect(self._on_choose_models_dir)

        row2.addWidget(self.btn_dl_rt)
        row2.addWidget(self.btn_imp_zip)
        row2.addStretch(1)
        row2.addWidget(btn_mdir)
        el.addLayout(row2)

        # Row 3: Auto-start / Auto-stop preferences
        row3 = QHBoxLayout()
        row3.setSpacing(16)
        self.chk_auto_start = QCheckBox("Tự khởi động Ollama chạy ngầm khi mở Personal AI Studio")
        self.chk_auto_start.toggled.connect(self._on_flags_changed)

        self.chk_stop_exit = QCheckBox("Tự tắt Ollama nội bộ khi đóng phần mềm")
        self.chk_stop_exit.toggled.connect(self._on_flags_changed)

        row3.addWidget(self.chk_auto_start)
        row3.addWidget(self.chk_stop_exit)
        row3.addStretch(1)
        el.addLayout(row3)
        root.addWidget(gb_eng)

        # ---- SECTION 2: DOWNLOAD / PULL MODELS + RESUME / HARD CANCEL ----
        gb_pull = QGroupBox("2. Tải Model AI Chạy Ngoại tuyến (Tự lưu tiến trình nếu mất mạng • Hủy để dừng hoàn toàn)")
        pl = QVBoxLayout(gb_pull)
        pl.setSpacing(7)

        prow = QHBoxLayout()
        prow.setSpacing(7)
        self.cb_pull_model = QComboBox()
        self.cb_pull_model.setEditable(True)
        self.cb_pull_model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_pull_model.setMinimumContentsLength(26)
        for tag, desc, sz in RECOMMENDED_OLLAMA_MODELS:
            self.cb_pull_model.addItem(f"{tag}  ({sz}) — {desc}", tag)

        self.btn_pull = QPushButton("⬇ Tải Model")
        self.btn_pull.setObjectName("PrimaryBtn")
        self.btn_pull.clicked.connect(self._on_pull_model)

        self.btn_resume = QPushButton("↻ Tiếp tục tải (Resume)")
        self.btn_resume.setObjectName("SaveBtn")
        self.btn_resume.setVisible(False)
        self.btn_resume.clicked.connect(self._on_manual_resume_clicked)

        self.btn_cancel_task = QPushButton("⏹ Hủy tác vụ")
        self.btn_cancel_task.setObjectName("DangerBtn")
        self.btn_cancel_task.setEnabled(False)
        self.btn_cancel_task.setToolTip("Dừng hoàn toàn mọi quá trình tải / đếm ngược và đưa nút Resume về trạng thái bình thường")
        self.btn_cancel_task.clicked.connect(self._on_cancel_task)

        prow.addWidget(QLabel("Model:"))
        prow.addWidget(self.cb_pull_model, 1)
        prow.addWidget(self.btn_pull)
        prow.addWidget(self.btn_resume)
        prow.addWidget(self.btn_cancel_task)
        pl.addLayout(prow)

        self.lbl_resume_banner = QLabel("")
        self.lbl_resume_banner.setWordWrap(True)
        self.lbl_resume_banner.setVisible(False)
        self.lbl_resume_banner.setStyleSheet(
            "background-color: #FFFBEB; color: #92400E; border: 1px solid #F59E0B; "
            "border-radius: 4px; padding: 6px 10px; font-size: 8.7pt; font-weight: 600;"
        )
        pl.addWidget(self.lbl_resume_banner)

        self.pbar = QProgressBar()
        self.pbar.setVisible(False)
        self.pbar.setMinimumHeight(21)
        self.pbar.setMaximumHeight(22)
        pl.addWidget(self.pbar)
        root.addWidget(gb_pull)

        # ---- SECTION 3: INSTALLED MODELS TABLE ----
        gb_list = QGroupBox("3. Danh sách Model Offline đã cài đặt trong Ollama")
        ll = QVBoxLayout(gb_list)
        ll.setSpacing(7)

        lbar = QHBoxLayout()
        lbar.setSpacing(8)
        btn_use = QPushButton("✓ Chọn làm AI Chính (Offline)")
        btn_use.setObjectName("SaveBtn")
        btn_use.clicked.connect(self._on_use_selected_model)

        self.btn_create_qa = QPushButton("⚡ Tạo Model Cá nhân từ Data Q&A")
        self.btn_create_qa.setObjectName("ZipBtn")
        self.btn_create_qa.setToolTip("Nhúng toàn bộ cặp Hỏi–Đáp chuẩn trong Kho AI Data vào một model Ollama riêng")
        self.btn_create_qa.clicked.connect(self._on_create_custom_model)

        self.btn_del_model = QPushButton("Xóa Model chọn")
        self.btn_del_model.setObjectName("DangerBtn")
        self.btn_del_model.clicked.connect(self._on_delete_model)

        lbar.addWidget(btn_use)
        lbar.addWidget(self.btn_create_qa)
        lbar.addStretch(1)
        lbar.addWidget(self.btn_del_model)
        ll.addLayout(lbar)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setDefaultSectionSize(28)
        self.tbl.setMinimumHeight(140)
        self.tbl.setHorizontalHeaderLabels(["Tên Model", "Dung lượng (GB)", "Tham số", "Quant", "Họ Model", "Cập nhật"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(1, 108)
        self.tbl.setColumnWidth(2, 78)
        self.tbl.setColumnWidth(3, 78)
        self.tbl.setColumnWidth(4, 88)
        self.tbl.setColumnWidth(5, 122)
        self.tbl.doubleClicked.connect(self._on_use_selected_model)
        ll.addWidget(self.tbl, 1)
        root.addWidget(gb_list, 1)

        # ---- SECTION 4: COMPACT ACTIVITY LOG ----
        gb_log = QGroupBox("4. Nhật ký hoạt động Ollama")
        log_l = QVBoxLayout(gb_log)
        log_l.setContentsMargins(8, 6, 8, 8)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(68)
        self.txt_log.setMaximumHeight(105)
        self.txt_log.setPlaceholderText("Nhật ký khởi động, tải model và đồng bộ Ollama nội bộ...")
        log_l.addWidget(self.txt_log)
        root.addWidget(gb_log)

        scroll.setWidget(container)
        outer.addWidget(scroll)

    def _get_ol_cfg(self) -> Dict[str, Any]:
        return dict((self._settings_provider() or {}).get("ollama") or {})

    def _get_base_url(self) -> str:
        return str(self._get_ol_cfg().get("base_url", "http://localhost:11434") or "http://localhost:11434").strip().rstrip("/")

    def _set_busy(self, busy: bool) -> None:
        for b in (
            self.btn_start,
            self.btn_stop_srv,
            self.btn_dl_rt,
            self.btn_imp_zip,
            self.btn_pull,
            self.btn_create_qa,
            self.btn_del_model,
            self.btn_update_app,
        ):
            b.setEnabled(not busy)
        if busy:
            self.btn_resume.setEnabled(False)
            self.btn_cancel_task.setEnabled(True)
        else:
            self.btn_resume.setEnabled(True)
            self.btn_cancel_task.setEnabled(self._resume_countdown_sec > 0)
        self.pbar.setVisible(busy)

    def _reset_transfer_ui_to_normal(self) -> None:
        """Reset all progress, countdown, and Resume widgets cleanly back to normal idle state."""
        self._auto_resume_timer.stop()
        self._resume_countdown_sec = 0
        self._pending_resume_spec = None
        self.pbar.setVisible(False)
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        self.pbar.setFormat("")
        self.btn_resume.setVisible(False)
        self.btn_resume.setEnabled(True)
        self.btn_resume.setText("↻ Tiếp tục tải (Resume)")
        self.lbl_resume_banner.setVisible(False)
        self.lbl_resume_banner.setText("")
        self._set_busy(False)
        self.btn_cancel_task.setEnabled(False)

    def refresh_status(self) -> None:
        settings = self._settings_provider() or {}
        ol_cfg = self._get_ol_cfg()
        base_url = self._get_base_url()

        self.chk_auto_start.blockSignals(True)
        self.chk_stop_exit.blockSignals(True)
        self.chk_auto_start.setChecked(bool(ol_cfg.get("auto_start", True)))
        self.chk_stop_exit.setChecked(bool(ol_cfg.get("stop_on_exit", True)))
        self.chk_auto_start.blockSignals(False)
        self.chk_stop_exit.blockSignals(False)

        exe_path, source = self.mgr.find_ollama_executable(settings)
        models_dir = self.mgr.get_active_models_dir(settings)
        running, ver = self.mgr.check_server_status(base_url, timeout=1.2)

        if running:
            origin = "Chạy ngầm trong App" if self.mgr.is_managed_process_alive() else "Đang chạy trên máy"
            self.lbl_status_title.setText(
                f"● OLLAMA ĐANG CHẠY ({origin} — v{ver})  |  Model đang chọn: {ol_cfg.get('model', 'qwen3-coder:8b')}"
            )
            self.lbl_status_title.setStyleSheet("font-weight: bold; font-size: 10.2pt; color: #15803D; border: none;")
        elif exe_path:
            self.lbl_status_title.setText(
                f"○ OLLAMA ĐÃ TÍCH HỢP ({source}) — Đang tạm dừng (Bấm '▶ Khởi động Ollama')"
            )
            self.lbl_status_title.setStyleSheet("font-weight: bold; font-size: 10.2pt; color: #B45309; border: none;")
        else:
            self.lbl_status_title.setText(
                "○ CHƯA CÓ ENGINE OLLAMA — Bấm '⬇ Tải & Tích hợp Ollama (Online)' hoặc '📦 Nạp từ .ZIP'"
            )
            self.lbl_status_title.setStyleSheet("font-weight: bold; font-size: 10.2pt; color: #B91C1C; border: none;")

        exe_lbl = f"{exe_path} ({source})" if exe_path else "Chưa cài đặt"
        self.lbl_status_paths.setText(
            f"Engine: {exe_lbl}\nThư mục Model (OLLAMA_MODELS): {models_dir}   |   Server: {base_url}"
        )

        self._models_cache = []
        if running:
            try:
                self._models_cache = self.mgr.list_models_detailed(base_url, timeout=3)
            except Exception:
                self._models_cache = []

        self._refresh_saved_download_banner()
        active_m = str(ol_cfg.get("model", "") or "")
        self.tbl.setRowCount(len(self._models_cache))
        for ri, m in enumerate(self._models_cache):
            name_disp = f"★ {m['name']}  (Đang dùng)" if m["name"] == active_m else m["name"]
            self.tbl.setItem(ri, 0, QTableWidgetItem(name_disp))
            self.tbl.setItem(ri, 1, QTableWidgetItem(f"{m['size_gb']:.2f}"))
            self.tbl.setItem(ri, 2, QTableWidgetItem(m["param_size"]))
            self.tbl.setItem(ri, 3, QTableWidgetItem(m["quantization"]))
            self.tbl.setItem(ri, 4, QTableWidgetItem(m["family"]))
            self.tbl.setItem(ri, 5, QTableWidgetItem(m["modified_at"]))

    def _format_saved_progress_label(self, kind: str) -> str:
        """Read exact present downloaded bytes from disk/checkpoint to keep Resume label up to date."""
        st = self.mgr.load_download_state()
        if kind == "download_runtime":
            rt = st.get("runtime") or {}
            dl_b = int(rt.get("downloaded") or 0)
            tot_b = int(rt.get("total") or 0)
            mb_d = dl_b / (1024 * 1024)
            if tot_b > 0:
                mb_t = tot_b / (1024 * 1024)
                pct = min(100, int((dl_b / tot_b) * 100))
                return f"Ollama Runtime ({mb_d:.1f} / {mb_t:.1f} MB — {pct}%)"
            return f"Ollama Runtime ({mb_d:.1f} MB)" if dl_b > 0 else "Ollama Runtime"
        mp = st.get("model_pull") or {}
        m_nm = str(mp.get("model") or "")
        comp = int(mp.get("completed") or 0) / (1024 * 1024)
        tot = int(mp.get("total") or 0) / (1024 * 1024)
        if tot > 0:
            pct = min(100, int((comp / tot) * 100))
            return f"'{m_nm}' ({comp:.1f} / {tot:.1f} MB — {pct}%)"
        if comp > 0:
            return f"'{m_nm}' ({comp:.1f} MB)"
        return f"'{m_nm}'" if m_nm else "Model"

    def _refresh_saved_download_banner(self) -> None:
        if self._user_cancelled:
            self.btn_resume.setVisible(False)
            self.lbl_resume_banner.setVisible(False)
            return

        st = self.mgr.load_download_state()
        mp = st.get("model_pull") or {}
        rt = st.get("runtime") or {}
        worker_running = self._worker is not None and self._worker.isRunning()

        if rt.get("downloaded", 0) > 0:
            prog_txt = self._format_saved_progress_label("download_runtime")
            self._pending_resume_spec = {"kind": "download_runtime"}
            self.btn_resume.setText(f"↻ Resume {prog_txt}")
            self.btn_resume.setVisible(True)
            if not worker_running and self._resume_countdown_sec <= 0:
                self.lbl_resume_banner.setText(
                    f"Đã lưu tiến trình hiện tại: {prog_txt}. Bấm 'Resume' để tiếp tục tải nốt phần còn lại, hoặc 'Hủy tác vụ' để xóa."
                )
                self.lbl_resume_banner.setVisible(True)
                self.btn_cancel_task.setEnabled(True)
        elif mp.get("model"):
            m_nm = str(mp["model"])
            prog_txt = self._format_saved_progress_label("pull")
            self._pending_resume_spec = {
                "kind": "pull",
                "model": m_nm,
                "base_url": str(mp.get("base_url") or self._get_base_url()),
            }
            self.btn_resume.setText(f"↻ Resume {prog_txt}")
            self.btn_resume.setVisible(True)
            if not worker_running and self._resume_countdown_sec <= 0:
                self.lbl_resume_banner.setText(
                    f"Đã lưu tiến trình hiện tại: {prog_txt}. Bấm 'Resume' để tiếp tục tải khi có mạng, hoặc 'Hủy tác vụ' để hủy."
                )
                self.lbl_resume_banner.setVisible(True)
                self.btn_cancel_task.setEnabled(True)
        elif self._resume_countdown_sec <= 0:
            self._pending_resume_spec = None
            self.btn_resume.setVisible(False)
            self.btn_resume.setText("↻ Tiếp tục tải (Resume)")
            self.lbl_resume_banner.setVisible(False)
            if not worker_running:
                self.btn_cancel_task.setEnabled(False)

    def _schedule_5s_auto_resume(self, spec: Dict[str, Any]) -> None:
        if self._user_cancelled:
            self._reset_transfer_ui_to_normal()
            return
        self._pending_resume_spec = dict(spec)
        self._resume_countdown_sec = 5
        prog_txt = self._format_saved_progress_label(str(spec.get("kind") or "pull"))
        self.btn_resume.setText(f"↻ Resume {prog_txt}")
        self.btn_resume.setVisible(True)
        self.btn_resume.setEnabled(True)
        self.btn_cancel_task.setEnabled(True)
        self.lbl_resume_banner.setVisible(True)
        self.lbl_resume_banner.setText(
            f"Mạng yếu/mất kết nối — đã lưu tiến trình {prog_txt}. Tự động Resume sau 5 giây (bấm 'Resume' ngay hoặc 'Hủy tác vụ' để dừng hẳn)..."
        )
        self._auto_resume_timer.start()

    def _on_auto_resume_tick(self) -> None:
        if self._user_cancelled:
            self._reset_transfer_ui_to_normal()
            return
        if self._worker is not None and self._worker.isRunning():
            self._auto_resume_timer.stop()
            self._resume_countdown_sec = 0
            return
        self._resume_countdown_sec -= 1
        kind = str((self._pending_resume_spec or {}).get("kind") or "pull")
        prog_txt = self._format_saved_progress_label(kind)
        if self._resume_countdown_sec > 0:
            self.btn_resume.setText(f"↻ Resume {prog_txt}")
            self.lbl_resume_banner.setText(
                f"Mạng yếu/mất kết nối — đã lưu tiến trình {prog_txt}. Tự động Resume sau {self._resume_countdown_sec} giây (bấm 'Hủy tác vụ' để dừng hẳn)..."
            )
        else:
            self._auto_resume_timer.stop()
            self._resume_countdown_sec = 0
            self._on_manual_resume_clicked()

    def _on_manual_resume_clicked(self) -> None:
        self._user_cancelled = False
        self._auto_resume_timer.stop()
        self._resume_countdown_sec = 0
        spec = self._pending_resume_spec
        if not spec:
            tag = self._selected_pull_tag()
            if tag:
                spec = {"kind": "pull", "model": tag, "base_url": self._get_base_url()}
        if not spec:
            return
        self.lbl_resume_banner.setVisible(False)
        if spec.get("kind") == "download_runtime":
            prog_txt = self._format_saved_progress_label("download_runtime")
            self._launch(
                "download_runtime",
                {"settings": self._settings_provider()},
                f"Đang tiếp tục (Resume) tải {prog_txt}...",
            )
        elif spec.get("kind") == "pull":
            m_nm = str(spec.get("model") or "")
            b_url = str(spec.get("base_url") or self._get_base_url())
            prog_txt = self._format_saved_progress_label("pull")
            self._launch(
                "pull",
                {"base_url": b_url, "model_name": m_nm},
                f"Đang tiếp tục (Resume) tải {prog_txt}...",
            )

    def _on_flags_changed(self) -> None:
        ol_cfg = self._get_ol_cfg()
        ol_cfg["auto_start"] = self.chk_auto_start.isChecked()
        ol_cfg["stop_on_exit"] = self.chk_stop_exit.isChecked()
        self.ollamaConfigUpdated.emit(ol_cfg)

    def _on_choose_models_dir(self) -> None:
        cur = self.mgr.get_active_models_dir(self._settings_provider())
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu các Model AI Offline (OLLAMA_MODELS)", cur)
        if not folder:
            return
        ol_cfg = self._get_ol_cfg()
        ol_cfg["models_dir"] = folder
        self.ollamaConfigUpdated.emit(ol_cfg)
        self.txt_log.appendPlainText(f"📁 Đã đổi thư mục lưu Model → {folder} (Khởi động lại Ollama để áp dụng).")
        self.refresh_status()

    def _launch(self, task: str, params: Dict[str, Any], banner_msg: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._user_cancelled = False
        self._auto_resume_timer.stop()
        self._resume_countdown_sec = 0
        self._set_busy(True)
        self.pbar.setRange(0, 0)
        self.pbar.setFormat(banner_msg)
        self.txt_log.appendPlainText(f"▶ {banner_msg}")
        self._worker = _OllamaTaskWorker(task, self.mgr, params)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_task_done)
        self._worker.cancelled.connect(self._on_task_cancelled)
        self._worker.failed.connect(self._on_task_failed)
        self._worker.start()

    def _on_progress(self, cur: int, tot: int, msg: str) -> None:
        if self._user_cancelled:
            return
        if tot > 0:
            self.pbar.setRange(0, tot)
            self.pbar.setValue(cur)
        else:
            self.pbar.setRange(0, 0)
        self.pbar.setFormat(msg)

    def _on_cancel_task(self) -> None:
        """
        Hard Cancel:
        - Immediately stops any active download/pull stream AND any 5s auto-resume countdown.
        - Clears saved partial resume checkpoints & .part file so nothing continues afterwards.
        - Resets Resume button and progress bar immediately back to normal idle state.
        """
        self._user_cancelled = True
        self._auto_resume_timer.stop()
        self._resume_countdown_sec = 0
        self._pending_resume_spec = None

        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()

        self.mgr.cancel_and_cleanup_downloads(remove_part_file=True)
        self._reset_transfer_ui_to_normal()
        self.txt_log.appendPlainText("⏹ Đã hủy hoàn toàn tác vụ tải — dừng mọi tiến trình và đưa Resume về trạng thái bình thường.")

    def _on_task_cancelled(self, task: str, msg: str) -> None:
        self._user_cancelled = True
        self.mgr.cancel_and_cleanup_downloads(remove_part_file=True)
        self._reset_transfer_ui_to_normal()
        self.txt_log.appendPlainText(f"⏹ Đã dừng ({task}): {msg}")
        self.refresh_status()

    def _on_task_done(self, task: str, res: Dict[str, Any]) -> None:
        self._user_cancelled = False
        self._reset_transfer_ui_to_normal()
        if task == "start":
            self.txt_log.appendPlainText(("✓ " if res.get("ok") else "✗ ") + str(res.get("message", "")))
            if not res.get("ok"):
                QMessageBox.warning(self, "Khởi động Ollama", str(res.get("message", "")))
        elif task == "stop":
            self.txt_log.appendPlainText("⏹ " + str(res.get("message", "")))
        elif task in ("download_runtime", "import_zip"):
            self.txt_log.appendPlainText(
                f"✓ Đã tích hợp Ollama ({res.get('files_extracted', 0)} tệp) tại: {res.get('exe_path')}\n"
                f"  → {res.get('start_message', '')}"
            )
            QMessageBox.information(
                self,
                "Tích hợp Ollama thành công",
                f"Đã tích hợp Ollama trực tiếp vào phần mềm!\nĐường dẫn: {res.get('exe_path')}\n\n{res.get('start_message', '')}",
            )
        elif task == "pull":
            m = res.get("model", "")
            self.txt_log.appendPlainText(f"✓ Đã tải xong Model '{m}' — sẵn sàng chạy 100% Offline!")
            self.activateOllamaModelRequested.emit(m)
            QMessageBox.information(self, "Tải Model thành công", f"Đã tải xong Model '{m}' và đặt làm Model Offline mặc định!")
        elif task == "delete":
            self.txt_log.appendPlainText(f"✓ Đã xóa Model '{res.get('model', '')}'.")
        elif task == "create_custom":
            m = res.get("model", "")
            self.txt_log.appendPlainText(
                f"✓ Đã tạo Model cá nhân '{m}' (từ {res.get('base_model')}, nhúng {res.get('qa_count')} cặp Q&A)."
            )
            self.activateOllamaModelRequested.emit(m)
            QMessageBox.information(
                self,
                "Đã tạo Model AI Cá nhân",
                f"Model '{m}' đã được tạo thành công từ {res.get('base_model')} kèm {res.get('qa_count')} cặp Hỏi–Đáp chuẩn của bạn!",
            )
        self.refresh_status()

    def _on_task_failed(self, task: str, err: str) -> None:
        # If user pressed Cancel, NEVER auto-resume or show an error dialog!
        if self._user_cancelled:
            self._reset_transfer_ui_to_normal()
            self.refresh_status()
            return

        self._set_busy(False)
        self.txt_log.appendPlainText(f"✗ Tạm ngắt ({task}): {err}")
        if task == "pull":
            m_nm = str(self._worker.params.get("model_name") or self._selected_pull_tag()) if self._worker else self._selected_pull_tag()
            if m_nm:
                self._schedule_5s_auto_resume({"kind": "pull", "model": m_nm, "base_url": self._get_base_url()})
                self.refresh_status()
                return
        elif task == "download_runtime":
            self._schedule_5s_auto_resume({"kind": "download_runtime"})
            self.refresh_status()
            return
        QMessageBox.warning(self, "Thông báo Ollama", err)
        self.refresh_status()

    def _on_open_update_dialog(self) -> None:
        mw = self.window()
        dlg = SoftwareUpdateDialog(self._settings_provider, parent=self)
        if hasattr(mw, "_on_updater_config_saved"):
            dlg.updaterConfigSaved.connect(mw._on_updater_config_saved)
        if hasattr(mw, "close"):
            dlg.requestAppExit.connect(mw.close)
        dlg.exec()
        self.refresh_status()

    def _on_start_server(self) -> None:
        self._launch("start", {"settings": self._settings_provider()}, "Đang khởi động Ollama chạy ngầm...")

    def _on_stop_server(self) -> None:
        self._launch("stop", {}, "Đang dừng tiến trình Ollama nội bộ...")

    def _on_download_runtime(self) -> None:
        st = self.mgr.load_download_state()
        rt = st.get("runtime") or {}
        if rt.get("downloaded", 0) > 0:
            prog_txt = self._format_saved_progress_label("download_runtime")
            ans = QMessageBox.question(
                self,
                "Tiếp tục tải Ollama Runtime",
                f"Đã có dữ liệu tải dở {prog_txt}.\nBạn muốn tiếp tục (Resume) từ mốc hiện tại?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            self._launch("download_runtime", {"settings": self._settings_provider()}, f"Đang tiếp tục tải {prog_txt}...")
            return

        ans = QMessageBox.question(
            self,
            "Tải & Tích hợp Ollama vào App",
            "Phần mềm sẽ tải gói Ollama Windows chính thức từ GitHub Releases (~500 MB–1.5 GB) "
            "và giải nén trực tiếp vào thư mục nội bộ của Personal AI Studio.\n"
            "(Nếu mất mạng giữa chừng, tiến trình hiện tại sẽ tự động được giữ nguyên để Resume.)\n\nBạn có muốn tiếp tục?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._launch("download_runtime", {"settings": self._settings_provider()}, "Đang tải Ollama Engine...")

    def _on_import_runtime_zip(self) -> None:
        zp, _ = QFileDialog.getOpenFileName(
            self, "Chọn gói ollama-windows-amd64.zip để tích hợp Offline", "", "ZIP Archive (*.zip)"
        )
        if not zp:
            return
        self._launch(
            "import_zip",
            {"zip_path": zp, "settings": self._settings_provider()},
            f"Đang giải nén & tích hợp {os.path.basename(zp)}...",
        )

    def _selected_pull_tag(self) -> str:
        idx = self.cb_pull_model.currentIndex()
        txt = self.cb_pull_model.currentText().strip()
        if idx >= 0 and txt == self.cb_pull_model.itemText(idx):
            data = self.cb_pull_model.itemData(idx)
            if data:
                return str(data)
        return txt.split()[0].strip() if txt else ""

    def _on_pull_model(self) -> None:
        running, _ = self.mgr.check_server_status(self._get_base_url(), timeout=1.2)
        if not running:
            QMessageBox.warning(self, "Ollama chưa chạy", "Hãy bấm '▶ Khởi động Ollama' (hoặc tích hợp Ollama Engine) trước khi tải Model.")
            return
        tag = self._selected_pull_tag()
        if not tag:
            QMessageBox.warning(self, "Thiếu tên Model", "Vui lòng chọn hoặc nhập tên model cần tải (vd: qwen3-coder:8b).")
            return
        self._launch("pull", {"base_url": self._get_base_url(), "model_name": tag}, f"Đang tải Model {tag}...")

    def _on_use_selected_model(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._models_cache):
            QMessageBox.information(self, "Chọn Model", "Hãy chọn một Model trong bảng để kích hoạt.")
            return
        m_name = self._models_cache[row]["name"]
        self.activateOllamaModelRequested.emit(m_name)
        self.txt_log.appendPlainText(f"✓ Đã kích hoạt Model '{m_name}' làm AI Offline chính.")
        self.refresh_status()

    def _on_delete_model(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._models_cache):
            return
        m_name = self._models_cache[row]["name"]
        ans = QMessageBox.question(
            self, "Xóa Model Offline", f"Xóa vĩnh viễn Model '{m_name}' để giải phóng ổ đĩa?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._launch("delete", {"base_url": self._get_base_url(), "model_name": m_name}, f"Đang xóa Model {m_name}...")

    def _on_create_custom_model(self) -> None:
        if not self._models_cache:
            QMessageBox.warning(self, "Chưa có Model nền", "Hãy tải ít nhất 1 Model nền (vd: gemma4 hoặc qwen3-coder:8b) trước.")
            return
        row = self.tbl.currentRow()
        base_m = self._models_cache[row]["name"] if 0 <= row < len(self._models_cache) else self._models_cache[0]["name"]
        new_name, ok = QInputDialog.getText(
            self,
            "Tạo Model AI Cá nhân từ Data Q&A",
            f"Nhập tên Model cá nhân mới (xây dựng từ nền '{base_m}' + các cặp Hỏi–Đáp chuẩn trong Kho Data):",
            text="my-personal-ai",
        )
        if not ok or not new_name.strip():
            return
        self._launch(
            "create_custom",
            {
                "base_url": self._get_base_url(),
                "new_model": new_name.strip(),
                "base_model": base_m,
                "kb": self.kb,
            },
            f"Đang tạo Model cá nhân '{new_name.strip()}'...",
        )
