import html
import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QKeyEvent, QKeySequence, QPixmap, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.ai_providers import PROVIDER_CHOICES, WORK_MODES, run_ai_request
from core.dictionary_engine import BilingualDictionaryEngine
from core.doc_tools import export_chat_to_markdown, export_chat_to_pdf, export_chat_to_word
from core.markdown_renderer import markdown_to_html
from core.ai_data_sync import sync_builtin_and_app_data_to_kb
from core.app_updater import check_github_release, is_newer_version
from core.ollama_manager import EmbeddedOllamaManager
from maritime_lop_studio import MaritimeLopStudioWidget
from portage_bill_studio import PortageBillStudioWidget
from core.project_parser import (
    export_project_to_folder,
    export_project_to_zip,
    generate_windows_build_bundle,
    load_project_from_folder,
    sanitize_rel_path,
    validate_python_files,
)
from core.rag_kb import LocalKnowledgeBase
from core.storage import (
    APP_VERSION,
    delete_session_snapshot,
    list_saved_sessions,
    load_settings,
    load_workspace_state,
    resource_path,
    save_session_snapshot,
    save_settings,
    save_workspace_state,
)
from ui.code_highlighter import CodeSyntaxHighlighter
from ui.compare_panel import CompareAiPanel
from ui.dictionary_panel import DictionaryPanel
from ui.kb_panel import KnowledgeBasePanel
from ui.ollama_panel import OllamaPanel
from ui.settings_dialog import SettingsDialog
from ui.update_dialog import SoftwareUpdateDialog


class _PromptTextEdit(QPlainTextEdit):
    """Multi-line prompt box where Ctrl+Enter sends immediately and Enter adds a newline."""

    sendRequested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            self.sendRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _StudioAiWorker(QThread):
    chunk_received = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        provider_id: str,
        prompt: str,
        settings: Dict[str, Any],
        work_mode: str,
        chat_history: List[Dict[str, str]],
        rag_context: str,
        project_files: Dict[str, str],
        image_path: str,
        attached_file: str,
    ):
        super().__init__()
        self.provider_id = provider_id
        self.prompt = prompt
        self.settings = dict(settings)
        self.work_mode = work_mode
        self.chat_history = list(chat_history)
        self.rag_context = rag_context
        self.project_files = dict(project_files)
        self.image_path = image_path
        self.attached_file = attached_file
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            res = run_ai_request(
                provider_id=self.provider_id,
                prompt=self.prompt,
                settings=self.settings,
                work_mode=self.work_mode,
                chat_history=self.chat_history,
                rag_context=self.rag_context,
                current_project_files=self.project_files,
                image_path=self.image_path,
                attached_text_path=self.attached_file,
                on_chunk=lambda delta: self.chunk_received.emit(delta),
                cancel_event=self.cancel_event,
            )
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))



class _OllamaAutoStartWorker(QThread):
    finished_msg = Signal(bool, str)

    def __init__(self, mgr: EmbeddedOllamaManager, settings: Dict[str, Any]):
        super().__init__()
        self.mgr = mgr
        self.settings = dict(settings)

    def run(self) -> None:
        ok, msg = self.mgr.start_server(self.settings, wait_seconds=10.0)
        self.finished_msg.emit(ok, msg)




class _AiDataAutoSyncWorker(QThread):
    finished_sync = Signal(dict)

    def __init__(self, kb: LocalKnowledgeBase, lop_engine=None, lop_profile=None, portage_mgr=None, force: bool = False):
        super().__init__()
        self.kb = kb
        self.lop_engine = lop_engine
        self.lop_profile = dict(lop_profile) if isinstance(lop_profile, dict) else None
        self.portage_mgr = portage_mgr
        self.force = bool(force)

    def run(self) -> None:
        try:
            res = sync_builtin_and_app_data_to_kb(
                self.kb,
                lop_engine=self.lop_engine,
                lop_profile=self.lop_profile,
                portage_mgr=self.portage_mgr,
                force=self.force,
            )
            self.finished_sync.emit(res)
        except Exception:
            pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Personal AI Studio v{APP_VERSION} — Code Builder, LOP & Portage Bill, Big Data RAG & EN↔VI")
        icon_path = resource_path(os.path.join("assets", "app_icon.ico"))
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.settings = load_settings()
        self.workspace = load_workspace_state()
        self.kb = LocalKnowledgeBase()
        self.dict_engine = BilingualDictionaryEngine()
        self.ollama_mgr = EmbeddedOllamaManager()
        self._ollama_boot_worker: Optional[_OllamaAutoStartWorker] = None
        self._ai_sync_worker: Optional[_AiDataAutoSyncWorker] = None
        self._ai_sync_debounce = QTimer(self)
        self._ai_sync_debounce.setSingleShot(True)
        self._ai_sync_debounce.setInterval(2500)
        self._ai_sync_debounce.timeout.connect(lambda: self._run_ai_data_sync(force=False, manual=False))

        self.chat_history: List[Dict[str, str]] = []
        self.project_files: Dict[str, str] = {}
        self.active_file_path: str = ""
        self.attached_image_path: str = ""
        self.attached_text_path: str = ""
        self._sessions_cache: List[Dict[str, Any]] = []
        self._worker: Optional[_StudioAiWorker] = None
        self._editor_guard: bool = False
        self._dirty: bool = False
        self._stream_buf: str = ""
        self._stream_dirty: bool = False
        self._last_rag_sources: List[str] = []

        self._stream_timer = QTimer(self)
        self._stream_timer.setInterval(80)
        self._stream_timer.timeout.connect(self._flush_stream_render)

        self._live_autosave_timer = QTimer(self)
        self._live_autosave_timer.setSingleShot(True)
        self._live_autosave_timer.setInterval(2000)  # auto-save 2s after any edit
        self._live_autosave_timer.timeout.connect(self._on_live_autosave_fire)

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(30000)  # silent safety auto-save every 30s
        self._autosave_timer.timeout.connect(self._on_autosave_tick)

        self._apply_stylesheet()
        self._build_ui()
        self._setup_shortcuts()
        self._restore_geometry()
        self._restore_workspace()
        self._refresh_sessions_table()
        self._autosave_timer.start()
        QTimer.singleShot(500, self._maybe_autostart_ollama)
        QTimer.singleShot(900, lambda: self._run_ai_data_sync(force=False, manual=False))
        QTimer.singleShot(1800, self._maybe_auto_check_update)

    def _setup_shortcuts(self) -> None:
        sc_save = QShortcut(QKeySequence.StandardKey.Save, self)
        sc_save.activated.connect(self._on_unified_save_shortcut)

        sc_find = QShortcut(QKeySequence.StandardKey.Find, self)
        sc_find.activated.connect(lambda: self._open_find_bar(focus_replace=False))

        sc_replace = QShortcut(QKeySequence("Ctrl+H"), self)
        sc_replace.activated.connect(lambda: self._open_find_bar(focus_replace=True))

        sc_esc = QShortcut(QKeySequence("Escape"), self)
        sc_esc.activated.connect(self._close_find_bar_if_open)

    def _mark_dirty(self) -> None:
        self._dirty = True
        if hasattr(self, "lbl_autosave_pill"):
            self.lbl_autosave_pill.setText("● Saving...")
            self.lbl_autosave_pill.setStyleSheet(
                "background-color: #451A03; color: #FCD34D; border: 1px solid #D97706; "
                "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
            )
        self._live_autosave_timer.start()

    def _on_live_autosave_fire(self) -> None:
        if self._dirty:
            self._save_all_state(manual=False)

    def _on_autosave_tick(self) -> None:
        if self._dirty:
            self._save_all_state(manual=False)

    def _apply_stylesheet(self) -> None:
        self.setStyleSheet("""
            QMainWindow { background-color: #F4F7FA; }
            QWidget { font-family: "Segoe UI", "Arial", sans-serif; font-size: 9.5pt; color: #1E293B; }
            QFrame#TopBar {
                background-color: #0F172A;
                border-bottom: 2px solid #0284C7;
            }
            QFrame#FindBar {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QLabel#AppTitle {
                color: #FFFFFF;
                font-size: 13pt;
                font-weight: bold;
            }
            QLabel#AppSub {
                color: #93C5FD;
                font-size: 8.4pt;
            }
            QPushButton {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 5px;
                padding: 4px 9px;
                font-weight: 600;
            }
            QSplitter::handle {
                background-color: #CBD5E1;
                border-radius: 2px;
            }
            QSplitter::handle:hover {
                background-color: #2563EB;
            }
            QPushButton:hover {
                background-color: #EFF6FF;
                border-color: #2563EB;
            }
            QPushButton#PrimaryBtn {
                background-color: #1D4ED8;
                color: #FFFFFF;
                border: 1px solid #1E40AF;
            }
            QPushButton#PrimaryBtn:hover { background-color: #1E40AF; }
            QPushButton#SaveBtn {
                background-color: #15803D;
                color: #FFFFFF;
                border: 1px solid #166534;
            }
            QPushButton#SaveBtn:hover { background-color: #166534; }
            QPushButton#ZipBtn {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: 1px solid #6D28D9;
            }
            QPushButton#ZipBtn:hover { background-color: #6D28D9; }
            QPushButton#PortageBtn {
                background-color: #0369A1;
                color: #FFFFFF;
                border: 1px solid #0284C7;
            }
            QPushButton#PortageBtn:hover { background-color: #0284C7; }
            QPushButton#DataBtn {
                background-color: #0F766E;
                color: #FFFFFF;
                border: 1px solid #115E59;
            }
            QPushButton#DataBtn:hover { background-color: #115E59; }
            QPushButton#DictBtn {
                background-color: #D97706;
                color: #FFFFFF;
                border: 1px solid #B45309;
            }
            QPushButton#DictBtn:hover { background-color: #B45309; }
            QPushButton#StopBtn {
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #991B1B;
                font-weight: bold;
            }
            QPushButton#StopBtn:hover { background-color: #B91C1C; }
            QPushButton#TopAction {
                background-color: #1E293B;
                color: #FFFFFF;
                border: 1px solid #334155;
            }
            QPushButton#TopAction:hover { background-color: #334155; }
            QPushButton#DangerBtn {
                background-color: #FFFFFF;
                color: #B91C1C;
                border: 1px solid #FCA5A5;
            }
            QPushButton#DangerBtn:hover { background-color: #FEF2F2; }
            QGroupBox {
                font-weight: bold;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                margin-top: 10px;
                padding: 10px 8px 8px 8px;
                background-color: #FFFFFF;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                background-color: #FFFFFF;
            }
            QLineEdit, QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 4px 6px;
                min-height: 22px;
            }
            QTabWidget::pane {
                border: 1px solid #CBD5E1;
                background: #F8FAFC;
                border-radius: 4px;
            }
            QTabBar::tab {
                background: #E2E8F0;
                color: #334155;
                padding: 8px 13px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background: #FFFFFF;
                color: #0F172A;
                border-top: 2px solid #0284C7;
            }
            QTableWidget {
                background-color: #FFFFFF;
                gridline-color: #CBD5E1;
                border: 1px solid #CBD5E1;
            }
            QHeaderView::section {
                background-color: #0F172A;
                color: #FFFFFF;
                font-weight: bold;
                padding: 5px 7px;
                border: none;
                border-right: 1px solid #1E293B;
            }
            QTableWidget::item:selected, QListWidget::item:selected {
                background-color: #DBEAFE;
                color: #0F172A;
                font-weight: 600;
            }
            QListWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 2px;
            }
            QListWidget::item {
                padding: 4px 6px;
                border-radius: 3px;
            }
            QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
                border: 1.5px solid #2563EB;
            }
            QScrollBar:vertical {
                background: #F1F5F9;
                width: 10px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical {
                background: #94A3B8;
                min-height: 24px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical:hover {
                background: #64748B;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar:horizontal {
                background: #F1F5F9;
                height: 10px;
                border-radius: 5px;
            }
            QScrollBar::handle:horizontal {
                background: #94A3B8;
                min-width: 24px;
                border-radius: 5px;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
            }
        """)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- TOP HEADER BAR ----
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        t_lay = QHBoxLayout(top_bar)
        t_lay.setContentsMargins(14, 8, 14, 8)
        t_lay.setSpacing(8)

        lbl_logo = QLabel()
        lbl_logo.setFixedSize(38, 38)
        png_logo = resource_path(os.path.join("assets", "app_icon.png"))
        if os.path.exists(png_logo):
            pm = QPixmap(png_logo).scaled(36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            lbl_logo.setPixmap(pm)
        t_lay.addWidget(lbl_logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_top_row = QHBoxLayout()
        title_top_row.setSpacing(8)
        lbl_t = QLabel(f"PERSONAL AI STUDIO v{APP_VERSION}")
        lbl_t.setObjectName("AppTitle")
        self.lbl_ollama_pill = QLabel("○ Ollama")
        self.lbl_ollama_pill.setStyleSheet(
            "background-color: #1E293B; color: #94A3B8; border: 1px solid #334155; "
            "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
        )
        self.lbl_ollama_pill.setToolTip("Trạng thái động cơ Ollama Offline tích hợp")
        self.lbl_autosave_pill = QLabel("✓ Auto-Saved")
        self.lbl_autosave_pill.setStyleSheet(
            "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981; "
            "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
        )
        self.lbl_autosave_pill.setToolTip("Tự động lưu công việc liên tục sau mỗi thay đổi (2 giây) & trước khi thoát")

        title_top_row.addWidget(lbl_t)
        title_top_row.addWidget(self.lbl_ollama_pill)
        title_top_row.addWidget(self.lbl_autosave_pill)
        title_top_row.addStretch(1)

        self.lbl_sub = QLabel("Multi-AI  •  Code IDE  •  LOP & Portage Bill  •  EN↔VI & RAG")
        self.lbl_sub.setObjectName("AppSub")
        title_col.addLayout(title_top_row)
        title_col.addWidget(self.lbl_sub)
        t_lay.addLayout(title_col, 1)

        self.cb_provider = QComboBox()
        self.cb_provider.setMinimumWidth(185)
        self.cb_provider.setMaximumWidth(235)
        for pid, lbl in PROVIDER_CHOICES:
            self.cb_provider.addItem(lbl, pid)
        self.cb_provider.currentIndexChanged.connect(self._on_provider_changed)

        self.cb_mode = QComboBox()
        self.cb_mode.setMinimumWidth(165)
        self.cb_mode.setMaximumWidth(215)
        for mid, mlbl in WORK_MODES:
            self.cb_mode.addItem(mlbl, mid)
        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)

        btn_update = QPushButton("🔄 Update")
        btn_update.setObjectName("TopAction")
        btn_update.setToolTip("Kiểm tra phiên bản mới trên GitHub Releases hoặc nâng cấp từ tệp .exe / .zip")
        btn_update.clicked.connect(self._open_update_dialog)

        btn_settings = QPushButton("⚙ Settings")
        btn_settings.setObjectName("TopAction")
        btn_settings.setToolTip("Cấu hình API Keys, Local Ollama, HTTP Proxy & Backup/Restore")
        btn_settings.clicked.connect(self._open_settings)

        btn_save = QPushButton("💾 Save")
        btn_save.setObjectName("SaveBtn")
        btn_save.setToolTip("Lưu ngay toàn bộ phiên làm việc (Ctrl+S)")
        btn_save.clicked.connect(self._on_unified_save_shortcut)

        t_lay.addWidget(self.cb_provider)
        t_lay.addWidget(self.cb_mode)
        t_lay.addWidget(btn_update)
        t_lay.addWidget(btn_settings)
        t_lay.addWidget(btn_save)
        root.addWidget(top_bar)

        # ---- MAIN TABS ----
        self.tabs = QTabWidget()
        self.tabs.setContentsMargins(6, 6, 6, 6)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setStyleSheet(self.tabs.styleSheet() + "\nQTabBar::tab { padding: 6px 10px; font-size: 8.8pt; }")

        # TAB 1: AI CODE & SOFTWARE STUDIO (LAPTOP-OPTIMIZED TWO-PANE WORKSPACE)
        studio_w = QWidget()
        st_lay = QVBoxLayout(studio_w)
        st_lay.setContentsMargins(8, 8, 8, 8)
        st_lay.setSpacing(6)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.setChildrenCollapsible(False)

        # ---- LEFT PANE: STREAMING AI CHAT & RAG CONTROLS ----
        chat_pane = QFrame()
        chat_pane.setMinimumWidth(340)
        chat_pane.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; }"
        )
        c_lay = QVBoxLayout(chat_pane)
        c_lay.setContentsMargins(10, 8, 10, 10)
        c_lay.setSpacing(7)

        # Chat Toolbar Row 1: RAG Knowledge Context
        c_row1 = QHBoxLayout()
        c_row1.setSpacing(6)
        self.chk_use_rag = QCheckBox("Dùng AI Data")
        self.chk_use_rag.setChecked(bool(self.settings.get("use_kb_rag", True)))
        self.chk_use_rag.setStyleSheet("border: none; font-weight: 600;")
        self.chk_use_rag.toggled.connect(self._on_rag_toggled)

        self.cb_chat_kb_cat = QComboBox()
        self.cb_chat_kb_cat.setMinimumWidth(110)
        self.cb_chat_kb_cat.setMaximumWidth(175)
        self.cb_chat_kb_cat.setToolTip("Chọn nhóm dữ liệu AI sẽ tra cứu khi trả lời")

        self.lbl_kb_badge = QLabel("")
        self.lbl_kb_badge.setStyleSheet(
            "background-color: #CCFBF1; color: #0F766E; font-weight: bold; "
            "padding: 2px 8px; border-radius: 9px; font-size: 8pt; border: none;"
        )

        c_row1.addWidget(self.chk_use_rag)
        c_row1.addWidget(self.cb_chat_kb_cat, 1)
        c_row1.addWidget(self.lbl_kb_badge)
        c_lay.addLayout(c_row1)

        # Chat Toolbar Row 2: Session & Export Actions
        c_row2 = QHBoxLayout()
        c_row2.setSpacing(6)

        btn_exp_report = QPushButton("📄 Báo cáo")
        btn_exp_report.setToolTip("Xuất hội thoại & phân tích kỹ thuật ra Word (.docx), PDF (.pdf) hoặc Markdown (.md)")
        btn_exp_report.clicked.connect(self._on_export_chat_report)

        btn_snap = QPushButton("📌 Snapshot")
        btn_snap.setToolTip("Lưu bản chụp phiên làm việc vào Saved Sessions")
        btn_snap.clicked.connect(self._on_save_session_snapshot)

        btn_new_chat = QPushButton("＋ New Chat")
        btn_new_chat.setToolTip("Bắt đầu hội thoại & dự án mới")
        btn_new_chat.clicked.connect(self._on_new_chat)

        self.btn_toggle_chips = QPushButton("⚡ Gợi ý")
        self.btn_toggle_chips.setCheckable(True)
        self.btn_toggle_chips.setChecked(True)
        self.btn_toggle_chips.setToolTip("Ẩn / Hiện các nút gợi ý nhanh để mở rộng khung trò chuyện")
        self.btn_toggle_chips.toggled.connect(lambda checked: self.chips_frame.setVisible(checked))

        c_row2.addWidget(btn_exp_report)
        c_row2.addWidget(btn_snap)
        c_row2.addWidget(btn_new_chat)
        c_row2.addStretch(1)
        c_row2.addWidget(self.btn_toggle_chips)
        c_lay.addLayout(c_row2)

        # Chat Stream View
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setStyleSheet(
            "QTextBrowser { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 5px; padding: 6px; }"
        )
        c_lay.addWidget(self.chat_view, 1)

        # Quick Prompt Chips (Clean 2x2 Grid — Never Overflows on Laptops!)
        self.chips_frame = QFrame()
        self.chips_frame.setStyleSheet("QFrame { background: transparent; border: none; }")
        chips_grid = QGridLayout(self.chips_frame)
        chips_grid.setContentsMargins(0, 0, 0, 0)
        chips_grid.setHorizontalSpacing(5)
        chips_grid.setVerticalSpacing(4)
        quick_items = [
            ("🐍 Python App + EXE", "Viết phần mềm Python PySide6 quản lý bảo trì máy móc có tự lưu trạng thái, xuất Excel/CSV, kèm installer.iss và GitHub Actions build .exe"),
            ("💠 C# .NET App", "Viết phần mềm C# .NET 8 Windows theo dõi thiết bị và xuất CSV kèm installer.iss & GitHub Actions"),
            ("🌐 Web App Offline", "Tạo Web App HTML/CSS/JS quản lý công việc offline có lưu localStorage và xuất CSV"),
            ("🔧 Chẩn đoán Máy móc", "Phân tích nguyên nhân và quy trình kiểm tra khi nhiệt độ khí xả máy chính tăng cao bất thường"),
        ]
        for idx, (lbl, ptxt) in enumerate(quick_items):
            b = QPushButton(lbl)
            b.setStyleSheet("padding: 3px 8px; font-size: 8.2pt; background: #F8FAFC; text-align: left;")
            b.clicked.connect(lambda _=False, p=ptxt: self._fill_and_send(p))
            chips_grid.addWidget(b, idx // 2, idx % 2)
        c_lay.addWidget(self.chips_frame)

        # Compact Attachment Row
        att_row = QHBoxLayout()
        att_row.setSpacing(5)
        btn_img = QPushButton("🖼 Ảnh")
        btn_img.setToolTip("Đính kèm hình ảnh / sơ đồ kỹ thuật / ảnh chụp màn hình")
        btn_img.clicked.connect(self._on_attach_image)
        btn_file = QPushButton("📎 Code/Text")
        btn_file.setToolTip("Đính kèm tệp mã nguồn hoặc văn bản")
        btn_file.clicked.connect(self._on_attach_file)
        btn_clr_att = QPushButton("✕")
        btn_clr_att.setFixedWidth(28)
        btn_clr_att.setToolTip("Bỏ tệp đính kèm")
        btn_clr_att.clicked.connect(self._clear_attachments)
        self.lbl_attach = QLabel("Không có tệp đính kèm")
        self.lbl_attach.setStyleSheet("color: #64748B; font-size: 8.2pt; border: none;")
        att_row.addWidget(btn_img)
        att_row.addWidget(btn_file)
        att_row.addWidget(btn_clr_att)
        att_row.addWidget(self.lbl_attach, 1)
        c_lay.addLayout(att_row)

        # Prompt Input (Ctrl+Enter to send) + Send / Stop Buttons
        in_row = QHBoxLayout()
        in_row.setSpacing(6)
        self.txt_prompt = _PromptTextEdit()
        self.txt_prompt.setMinimumHeight(68)
        self.txt_prompt.setMaximumHeight(88)
        self.txt_prompt.setPlaceholderText(
            "Mô tả phần mềm muốn AI viết code hoặc đặt câu hỏi kỹ thuật... (Ctrl+Enter gửi nhanh)"
        )
        self.txt_prompt.sendRequested.connect(self._on_send_clicked)

        btn_col = QVBoxLayout()
        btn_col.setSpacing(4)
        self.btn_send = QPushButton("Send to AI\n(Ctrl+Enter)")
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_send.setFixedSize(96, 50)
        self.btn_send.clicked.connect(self._on_send_clicked)

        self.btn_stop = QPushButton("⏹ Stop")
        self.btn_stop.setObjectName("StopBtn")
        self.btn_stop.setFixedSize(96, 26)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_clicked)

        btn_col.addWidget(self.btn_send)
        btn_col.addWidget(self.btn_stop)
        in_row.addWidget(self.txt_prompt, 1)
        in_row.addLayout(btn_col)
        c_lay.addLayout(in_row)

        self.main_splitter.addWidget(chat_pane)

        # ---- RIGHT PANE: MULTI-FILE SOFTWARE BUILDER IDE ----
        ide_box = QGroupBox("Software Builder IDE  (Ctrl+F Tìm/Thay thế • Tự lưu)")
        ide_box.setMinimumWidth(420)
        ide_lay = QVBoxLayout(ide_box)
        ide_lay.setContentsMargins(10, 10, 10, 8)
        ide_lay.setSpacing(7)

        # IDE Toolbar Row 1: Project, File Management & Export
        proj_bar1 = QHBoxLayout()
        proj_bar1.setSpacing(5)
        self.le_proj_name = QLineEdit("MySoftwareProject")
        self.le_proj_name.setPlaceholderText("Project Name")
        self.le_proj_name.setMinimumWidth(115)
        self.le_proj_name.setMaximumWidth(175)
        self.le_proj_name.textEdited.connect(lambda _: self._mark_dirty())

        btn_open_dir = QPushButton("📂 Open")
        btn_open_dir.setObjectName("PrimaryBtn")
        btn_open_dir.setToolTip("Mở thư mục mã nguồn có sẵn trên máy để AI đọc, sửa lỗi và nâng cấp")
        btn_open_dir.clicked.connect(self._on_open_project_folder)

        btn_new_f = QPushButton("＋ File")
        btn_new_f.setToolTip("Thêm tệp mã nguồn mới vào dự án")
        btn_new_f.clicked.connect(self._on_add_project_file)

        btn_del_f = QPushButton("🗑")
        btn_del_f.setFixedWidth(32)
        btn_del_f.setToolTip("Xóa tệp đang chọn khỏi dự án")
        btn_del_f.clicked.connect(self._on_delete_project_file)

        btn_exp_dir = QPushButton("💾 Save Dir")
        btn_exp_dir.setObjectName("SaveBtn")
        btn_exp_dir.setToolTip("Lưu toàn bộ mã nguồn dự án ra thư mục trên máy")
        btn_exp_dir.clicked.connect(self._on_export_folder)

        btn_exp_zip = QPushButton("📦 Export ZIP")
        btn_exp_zip.setObjectName("ZipBtn")
        btn_exp_zip.setToolTip("Đóng gói toàn bộ dự án thành tệp .ZIP sẵn sàng đẩy lên GitHub")
        btn_exp_zip.clicked.connect(self._on_export_zip)

        proj_bar1.addWidget(QLabel("Project:"))
        proj_bar1.addWidget(self.le_proj_name)
        proj_bar1.addWidget(btn_open_dir)
        proj_bar1.addWidget(btn_new_f)
        proj_bar1.addWidget(btn_del_f)
        proj_bar1.addStretch(1)
        proj_bar1.addWidget(btn_exp_dir)
        proj_bar1.addWidget(btn_exp_zip)
        ide_lay.addLayout(proj_bar1)

        # IDE Toolbar Row 2: Editor Tools, Check, Run, Setup Kit & File-List Toggle
        proj_bar2 = QHBoxLayout()
        proj_bar2.setSpacing(5)
        btn_copy_code = QPushButton("📋 Copy")
        btn_copy_code.setToolTip("Sao chép toàn bộ mã nguồn của tệp đang mở vào Clipboard")
        btn_copy_code.clicked.connect(self._on_copy_active_code)

        btn_find = QPushButton("🔍 Find")
        btn_find.setToolTip("Tìm kiếm & Thay thế trong mã nguồn (Ctrl+F / Ctrl+H)")
        btn_find.clicked.connect(lambda: self._open_find_bar(focus_replace=False))

        btn_check = QPushButton("✓ Check .py")
        btn_check.setToolTip("Kiểm tra cú pháp toàn bộ tệp Python trong dự án")
        btn_check.clicked.connect(self._on_check_python)

        btn_run_py = QPushButton("▶ Run .py")
        btn_run_py.setToolTip("Chạy thử tệp Python đang chọn")
        btn_run_py.clicked.connect(self._on_run_active_py)

        btn_iss = QPushButton("⚙ EXE Kit")
        btn_iss.setObjectName("DictBtn")
        btn_iss.setToolTip("Tự động tạo installer.iss (Inno Setup), file .spec và workflow GitHub Actions biên dịch .exe")
        btn_iss.clicked.connect(self._on_generate_installer_kit)

        self.btn_toggle_files = QPushButton("◧ Files")
        self.btn_toggle_files.setCheckable(True)
        self.btn_toggle_files.setChecked(True)
        self.btn_toggle_files.setToolTip("Ẩn / Hiện danh sách tệp bên trái để mở rộng khung soạn thảo code")
        self.btn_toggle_files.toggled.connect(lambda checked: self.lst_files.setVisible(checked))

        proj_bar2.addWidget(btn_copy_code)
        proj_bar2.addWidget(btn_find)
        proj_bar2.addWidget(btn_check)
        proj_bar2.addWidget(btn_run_py)
        proj_bar2.addWidget(btn_iss)
        proj_bar2.addStretch(1)
        proj_bar2.addWidget(self.btn_toggle_files)
        ide_lay.addLayout(proj_bar2)

        # Inline Find & Replace Bar (2 clean compact rows — fits narrow laptop panes!)
        self.find_bar = QFrame()
        self.find_bar.setObjectName("FindBar")
        self.find_bar.setVisible(False)
        fb_outer = QVBoxLayout(self.find_bar)
        fb_outer.setContentsMargins(8, 6, 8, 6)
        fb_outer.setSpacing(4)

        fb_r1 = QHBoxLayout()
        fb_r1.setSpacing(5)
        self.le_find = QLineEdit()
        self.le_find.setPlaceholderText("Find (Tìm kiếm)...")
        self.le_find.returnPressed.connect(lambda: self._find_in_code(backward=False))

        btn_f_prev = QPushButton("◀")
        btn_f_prev.setFixedWidth(30)
        btn_f_prev.setToolTip("Tìm trước đó")
        btn_f_prev.clicked.connect(lambda: self._find_in_code(backward=True))

        btn_f_next = QPushButton("▶")
        btn_f_next.setFixedWidth(30)
        btn_f_next.setToolTip("Tìm tiếp theo")
        btn_f_next.clicked.connect(lambda: self._find_in_code(backward=False))

        self.chk_case = QCheckBox("Aa")
        self.chk_case.setStyleSheet("color: #E2E8F0; font-weight: bold;")
        self.chk_case.setToolTip("Phân biệt chữ HOA / thường (Match Case)")

        self.lbl_find_info = QLabel("")
        self.lbl_find_info.setStyleSheet("color: #93C5FD; font-size: 8.2pt;")

        btn_f_close = QPushButton("×")
        btn_f_close.setFixedWidth(26)
        btn_f_close.clicked.connect(lambda: self.find_bar.setVisible(False))

        fb_r1.addWidget(self.le_find, 1)
        fb_r1.addWidget(btn_f_prev)
        fb_r1.addWidget(btn_f_next)
        fb_r1.addWidget(self.chk_case)
        fb_r1.addWidget(self.lbl_find_info)
        fb_r1.addWidget(btn_f_close)

        fb_r2 = QHBoxLayout()
        fb_r2.setSpacing(5)
        self.le_replace = QLineEdit()
        self.le_replace.setPlaceholderText("Replace (Thay thế)...")
        btn_rep = QPushButton("Replace")
        btn_rep.clicked.connect(self._replace_one_in_code)
        btn_rep_all = QPushButton("Replace All")
        btn_rep_all.clicked.connect(self._replace_all_in_code)
        fb_r2.addWidget(self.le_replace, 1)
        fb_r2.addWidget(btn_rep)
        fb_r2.addWidget(btn_rep_all)

        fb_outer.addLayout(fb_r1)
        fb_outer.addLayout(fb_r2)
        ide_lay.addWidget(self.find_bar)

        ide_split = QSplitter(Qt.Orientation.Horizontal)
        ide_split.setHandleWidth(4)
        self.lst_files = QListWidget()
        self.lst_files.setMinimumWidth(130)
        self.lst_files.setMaximumWidth(250)
        self.lst_files.currentItemChanged.connect(self._on_file_selected)

        self.code_editor = QPlainTextEdit()
        self.code_editor.setFont(QFont("Consolas", 9.8))
        self.code_editor.setStyleSheet(
            "QPlainTextEdit { background-color: #0F172A; color: #E2E8F0; border: 1px solid #334155; border-radius: 4px; }"
        )
        self.code_editor.setPlaceholderText(
            "Mã nguồn đa tệp do AI viết (hoặc dự án bạn mở từ nút '📂 Open') sẽ hiển thị với tô màu cú pháp tại đây..."
        )
        self.code_highlighter = CodeSyntaxHighlighter(self.code_editor.document())
        self.code_editor.textChanged.connect(self._on_code_edited)

        ide_split.addWidget(self.lst_files)
        ide_split.addWidget(self.code_editor)
        ide_split.setSizes([175, 565])
        ide_lay.addWidget(ide_split, 1)

        self.lbl_ide_status = QLabel("0 files in project.")
        self.lbl_ide_status.setStyleSheet("color: #475569; font-size: 8.4pt;")
        ide_lay.addWidget(self.lbl_ide_status)

        self.main_splitter.addWidget(ide_box)
        self.main_splitter.setSizes([470, 750])
        self.main_splitter.splitterMoved.connect(lambda _p, _i: self._mark_dirty())
        st_lay.addWidget(self.main_splitter, 1)
        self.tabs.addTab(studio_w, "AI Code Studio")

        # TAB 2: EMBEDDED MV QUEEN BAY PORTAGE BILL STUDIO v6.8
        self.portage_panel = PortageBillStudioWidget(embedded_mode=True)
        if hasattr(self.portage_panel, 'dataChanged'):
            self.portage_panel.dataChanged.connect(self._schedule_ai_data_sync)
        self.tabs.addTab(self.portage_panel, "Portage Bill")

        # TAB 2B: EMBEDDED MARITIME LOP & NOR MANAGER
        self.lop_panel = MaritimeLopStudioWidget(embedded_mode=True, studio_settings_provider=lambda: self.settings, kb=self.kb)
        if hasattr(self.lop_panel, 'dataChanged'):
            self.lop_panel.dataChanged.connect(self._schedule_ai_data_sync)
        self.tabs.addTab(self.lop_panel, "LOP & Protest (68+)")

        # TAB 3: EMBEDDED OLLAMA OFFLINE AI MANAGER
        self.ollama_panel = OllamaPanel(self.ollama_mgr, self.kb, lambda: self.settings, parent=self)
        self.ollama_panel.ollamaConfigUpdated.connect(self._on_ollama_config_updated)
        self.ollama_panel.activateOllamaModelRequested.connect(self._on_activate_ollama_model)
        self.tabs.addTab(self.ollama_panel, "Ollama Offline AI")

        # TAB 3: ENGLISH <-> VIETNAMESE DICTIONARY & BATCH FILE TRANSLATOR
        self.dict_panel = DictionaryPanel(self.dict_engine, lambda: self.settings, parent=self)
        self.tabs.addTab(self.dict_panel, "Từ điển EN ↔ VI")

        # TAB 4: AI DATA LOADER & OFFLINE KNOWLEDGE HUB
        self.kb_panel = KnowledgeBasePanel(self.kb, parent=self)
        self.kb_panel.kbUpdated.connect(self._refresh_kb_indicator)
        self.kb_panel.syncAppDataRequested.connect(lambda force: self._run_ai_data_sync(force=force, manual=True))
        self.tabs.addTab(self.kb_panel, "AI Data (RAG)")

        # TAB 5: COMPARE 2 AIs SIDE-BY-SIDE
        self.compare_panel = CompareAiPanel(self.kb, lambda: self.settings, parent=self)
        self.compare_panel.sendToBuilderRequested.connect(self._load_project_from_compare)
        self.tabs.addTab(self.compare_panel, "Compare 2 AIs")

        # TAB 6: SAVED SESSIONS
        sess_w = QWidget()
        sl = QVBoxLayout(sess_w)
        sl.setContentsMargins(10, 10, 10, 10)
        sbar = QHBoxLayout()
        btn_open_s = QPushButton("Open Selected Session")
        btn_open_s.setObjectName("PrimaryBtn")
        btn_open_s.clicked.connect(self._on_open_session)
        btn_del_s = QPushButton("Delete Selected")
        btn_del_s.clicked.connect(self._on_delete_session)
        btn_ref_s = QPushButton("Refresh")
        btn_ref_s.clicked.connect(self._refresh_sessions_table)
        sbar.addWidget(btn_open_s)
        sbar.addWidget(btn_del_s)
        sbar.addWidget(btn_ref_s)
        sbar.addStretch(1)
        sl.addLayout(sbar)

        self.tbl_sessions = QTableWidget(0, 5)
        self.tbl_sessions.setAlternatingRowColors(True)
        self.tbl_sessions.verticalHeader().setDefaultSectionSize(28)
        self.tbl_sessions.setHorizontalHeaderLabels(["Session Title", "Project", "Mode", "Files", "Saved At"])
        self.tbl_sessions.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_sessions.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_sessions.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_sessions.doubleClicked.connect(self._on_open_session)
        sl.addWidget(self.tbl_sessions, 1)
        self.tabs.addTab(sess_w, "Saved Sessions")

        self.tabs.currentChanged.connect(self._on_main_tab_changed)
        root.addWidget(self.tabs, 1)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self._sync_header_combos()
        self._refresh_kb_indicator()
        self._update_ollama_pill()
        self.status.showMessage(f"Personal AI Studio v{APP_VERSION} ready — Embedded Ollama, LOP & Portage Bill, Code IDE, EN↔VI & RAG active.")

    def _sync_header_combos(self) -> None:
        self.cb_provider.blockSignals(True)
        self.cb_mode.blockSignals(True)
        try:
            pi = self.cb_provider.findData(self.settings.get("active_provider", "auto"))
            if pi >= 0:
                self.cb_provider.setCurrentIndex(pi)
            mi = self.cb_mode.findData(self.settings.get("work_mode", "software_builder"))
            if mi >= 0:
                self.cb_mode.setCurrentIndex(mi)
            self.chk_use_rag.setChecked(bool(self.settings.get("use_kb_rag", True)))
        finally:
            self.cb_provider.blockSignals(False)
            self.cb_mode.blockSignals(False)

    def _on_provider_changed(self) -> None:
        self.settings["active_provider"] = str(self.cb_provider.currentData() or "auto")
        save_settings(self.settings)

    def _on_mode_changed(self) -> None:
        self.settings["work_mode"] = str(self.cb_mode.currentData() or "software_builder")
        save_settings(self.settings)

    def _on_rag_toggled(self, checked: bool) -> None:
        self.settings["use_kb_rag"] = checked
        save_settings(self.settings)

    def _refresh_kb_indicator(self) -> None:
        stats = self.kb.get_stats()
        self.lbl_kb_badge.setText(f"Data: {stats['active_docs']} mục • {stats['chunks']} đoạn")
        cats = self.kb.list_categories()
        cur = self.cb_chat_kb_cat.currentText()
        self.cb_chat_kb_cat.blockSignals(True)
        self.cb_chat_kb_cat.clear()
        self.cb_chat_kb_cat.addItem("Tất cả (All)")
        for c in cats:
            self.cb_chat_kb_cat.addItem(c)
        if cur:
            idx = self.cb_chat_kb_cat.findText(cur)
            if idx >= 0:
                self.cb_chat_kb_cat.setCurrentIndex(idx)
        self.cb_chat_kb_cat.blockSignals(False)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.restored_backup:
                self.settings = load_settings()
                self.workspace = load_workspace_state()
                self._sync_header_combos()
                self.kb_panel.refresh_table()
                self.dict_panel.refresh_all()
                self.ollama_panel.refresh_status()
                self._refresh_kb_indicator()
                self._restore_workspace()
                self._refresh_sessions_table()
                self.status.showMessage("Đã khôi phục toàn bộ dữ liệu Studio từ bản sao lưu.")
                return
            self.settings = dlg.get_settings()
            save_settings(self.settings)
            self._sync_header_combos()
            self.ollama_panel.refresh_status()
            self._update_ollama_pill()
            px = self.settings.get("proxy") or {}
            px_msg = f" (Proxy: {px.get('url')})" if px.get("enabled") and px.get("url") else ""
            self.status.showMessage(f"Đã lưu cấu hình AI Engine{px_msg}.")




    # ==========================================================
    # AUTO-SYNC ALL UPGRADES & APP DATA -> AI DATA (RAG KB)
    # ==========================================================
    def _schedule_ai_data_sync(self) -> None:
        if self.settings.get("auto_sync_ai_data", True):
            self._ai_sync_debounce.start()

    def _run_ai_data_sync(self, force: bool = False, manual: bool = False) -> None:
        if not manual and not self.settings.get("auto_sync_ai_data", True):
            return
        if self._ai_sync_worker is not None and self._ai_sync_worker.isRunning():
            return
        self._manual_sync_flag = bool(manual)
        lop_eng = getattr(self.lop_panel, "engine", None) if hasattr(self, "lop_panel") else None
        lop_prof = getattr(self.lop_panel, "profile", None) if hasattr(self, "lop_panel") else None
        pb_mgr = getattr(self.portage_panel, "mgr", None) if hasattr(self, "portage_panel") else None
        if manual:
            self.status.showMessage("Đang đồng bộ toàn bộ dữ liệu nâng cấp, LOP, IMO & Portage Bill vào AI Data...")
        self._ai_sync_worker = _AiDataAutoSyncWorker(
            self.kb,
            lop_engine=lop_eng,
            lop_profile=lop_prof,
            portage_mgr=pb_mgr,
            force=force,
        )
        self._ai_sync_worker.finished_sync.connect(self._on_ai_data_sync_done)
        self._ai_sync_worker.start()

    def _on_ai_data_sync_done(self, res: Dict[str, Any]) -> None:
        self.kb_panel.refresh_table()
        self._refresh_kb_indicator()
        n_upd = int(res.get("updated_count", 0) or 0)
        stats = res.get("stats") or self.kb.get_stats()
        if n_upd > 0:
            self.status.showMessage(
                f"✓ Đã tự động cập nhật {n_upd} nhóm dữ liệu mới vào AI Data (Tổng: {stats['active_docs']} mục • {stats['chunks']} đoạn • {stats['qas']} Q&A).",
                8000,
            )
        if getattr(self, "_manual_sync_flag", False):
            self._manual_sync_flag = False
            docs_list = "\n• ".join(res.get("updated_docs") or ["Tất cả dữ liệu hệ thống đã ở bản mới nhất"])
            QMessageBox.information(
                self,
                "Đồng bộ AI Data hoàn tất",
                f"Đã đồng bộ dữ liệu nâng cấp & hệ thống vào Kho AI Data (v{APP_VERSION}):\n\n• {docs_list}\n\n"
                f"Tổng kho AI Data hiện tại: {stats['active_docs']} mục đang bật • {stats['chunks']:,} đoạn kiến thức • {stats['qas']} cặp Hỏi–Đáp chuẩn.",
            )

    # ==========================================================
    # SOFTWARE SELF-UPDATE (GITHUB RELEASES & LOCAL PACKAGE)
    # ==========================================================
    def _on_updater_config_saved(self, new_ucfg: Dict[str, Any]) -> None:
        self.settings["updater"] = dict(new_ucfg)
        save_settings(self.settings)

    def _open_update_dialog(self) -> None:
        dlg = SoftwareUpdateDialog(lambda: self.settings, parent=self)
        dlg.updaterConfigSaved.connect(self._on_updater_config_saved)
        dlg.requestAppExit.connect(self.close)
        dlg.exec()

    def _maybe_auto_check_update(self) -> None:
        ucfg = self.settings.get("updater") or {}
        if not ucfg.get("auto_check_on_start", True):
            return
        repo = str(ucfg.get("github_repo", "") or "").strip()
        if not repo or "/" not in repo:
            return
        cfg_snap = dict(self.settings)

        class _BgReleaseCheck(QThread):
            found = Signal(dict)

            def run(self) -> None:
                try:
                    info = check_github_release(repo, cfg_snap, timeout=8)
                    if info.get("has_update"):
                        self.found.emit(info)
                except Exception:
                    pass

        self._rel_chk_worker = _BgReleaseCheck(self)
        self._rel_chk_worker.found.connect(self._on_background_update_found)
        self._rel_chk_worker.start()

    def _on_background_update_found(self, info: Dict[str, Any]) -> None:
        latest = str(info.get("latest_version") or "")
        if latest and is_newer_version(latest, APP_VERSION):
            self.status.showMessage(f"Có phiên bản mới {latest} (hiện tại v{APP_VERSION}) — bấm nút 'Update' trên thanh trên cùng để nâng cấp.")

    # ==========================================================
    # EMBEDDED OLLAMA LIFECYCLE & SYNC
    # ==========================================================
    def _maybe_autostart_ollama(self) -> None:
        ol_cfg = self.settings.get("ollama") or {}
        if not ol_cfg.get("auto_start", True):
            return
        exe_p, _ = self.ollama_mgr.find_ollama_executable(self.settings)
        if not exe_p:
            return
        if self._ollama_boot_worker is not None and self._ollama_boot_worker.isRunning():
            return
        self.status.showMessage("Đang tự động khởi động động cơ Ollama chạy ngầm...")
        self._ollama_boot_worker = _OllamaAutoStartWorker(self.ollama_mgr, self.settings)
        self._ollama_boot_worker.finished_msg.connect(self._on_ollama_autostart_done)
        self._ollama_boot_worker.start()

    def _update_ollama_pill(self) -> None:
        base_url = str((self.settings.get("ollama") or {}).get("base_url", "http://localhost:11434") or "http://localhost:11434")
        running, ver = self.ollama_mgr.check_server_status(base_url, timeout=0.6)
        if running:
            self.lbl_ollama_pill.setText(f"● Ollama v{ver}")
            self.lbl_ollama_pill.setStyleSheet(
                "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981; "
                "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
            )
        else:
            exe_p, _ = self.ollama_mgr.find_ollama_executable(self.settings)
            if exe_p:
                self.lbl_ollama_pill.setText("◐ Ollama Ready")
                self.lbl_ollama_pill.setStyleSheet(
                    "background-color: #451A03; color: #FCD34D; border: 1px solid #D97706; "
                    "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
                )
            else:
                self.lbl_ollama_pill.setText("○ Ollama Offline")
                self.lbl_ollama_pill.setStyleSheet(
                    "background-color: #1E293B; color: #94A3B8; border: 1px solid #334155; "
                    "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
                )

    def _on_ollama_autostart_done(self, ok: bool, msg: str) -> None:
        self.ollama_panel.refresh_status()
        self._update_ollama_pill()
        if ok:
            self.status.showMessage(msg, 6000)

    def _on_ollama_config_updated(self, new_ol_cfg: Dict[str, Any]) -> None:
        self.settings["ollama"] = dict(new_ol_cfg)
        save_settings(self.settings)

    def _on_activate_ollama_model(self, model_name: str) -> None:
        ol_cfg = dict(self.settings.get("ollama") or {})
        ol_cfg["model"] = model_name
        self.settings["ollama"] = ol_cfg
        self.settings["active_provider"] = "ollama"
        save_settings(self.settings)
        self._sync_header_combos()
        self.status.showMessage(f"Đã chuyển sang Ollama Offline AI với Model: {model_name}")
        self._update_ollama_pill()

    # ==========================================================
    # IDE FIND & REPLACE (Ctrl+F / Ctrl+H)
    # ==========================================================
    def _open_find_bar(self, focus_replace: bool = False) -> None:
        if self.tabs.currentIndex() != 0:
            return
        self.find_bar.setVisible(True)
        selected = self.code_editor.textCursor().selectedText()
        if selected and "\u2029" not in selected:
            self.le_find.setText(selected)
        if focus_replace:
            self.le_replace.setFocus()
            self.le_replace.selectAll()
        else:
            self.le_find.setFocus()
            self.le_find.selectAll()

    def _close_find_bar_if_open(self) -> None:
        if self.find_bar.isVisible():
            self.find_bar.setVisible(False)
            self.code_editor.setFocus()

    def _find_in_code(self, backward: bool = False) -> bool:
        needle = self.le_find.text()
        if not needle:
            self.lbl_find_info.setText("")
            return False
        flags = QTextDocument.FindFlag(0)
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        if self.chk_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively

        found = self.code_editor.find(needle, flags)
        if not found:
            # Wrap around cleanly
            cur = self.code_editor.textCursor()
            cur.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            self.code_editor.setTextCursor(cur)
            found = self.code_editor.find(needle, flags)

        full_txt = self.code_editor.toPlainText()
        cnt = full_txt.count(needle) if self.chk_case.isChecked() else full_txt.lower().count(needle.lower())
        self.lbl_find_info.setText(f"{cnt} khớp" if cnt else "Không thấy")
        return found

    def _replace_one_in_code(self) -> None:
        needle = self.le_find.text()
        if not needle:
            return
        rep = self.le_replace.text()
        cur = self.code_editor.textCursor()
        sel = cur.selectedText()
        match = (sel == needle) if self.chk_case.isChecked() else (sel.lower() == needle.lower())
        if match:
            cur.insertText(rep)
            self._mark_dirty()
        self._find_in_code(backward=False)

    def _replace_all_in_code(self) -> None:
        needle = self.le_find.text()
        if not needle:
            return
        rep = self.le_replace.text()
        content = self.code_editor.toPlainText()
        if self.chk_case.isChecked():
            count = content.count(needle)
            new_content = content.replace(needle, rep)
        else:
            import re as _re
            new_content, count = _re.subn(_re.escape(needle), lambda _: rep, content, flags=_re.IGNORECASE)
        if count > 0:
            self.code_editor.setPlainText(new_content)
            self._mark_dirty()
            self.lbl_find_info.setText(f"Đã thay {count} vị trí")
        else:
            self.lbl_find_info.setText("Không thấy")

    # ==========================================================
    # MARKDOWN STREAMING CHAT, STOP & REPORT EXPORT (DOCX/PDF/MD)
    # ==========================================================
    def _build_bubble_html(self, sender: str, text: str, is_user: bool = False, tag: str = "") -> str:
        body_html = html.escape(text).replace("\n", "<br>") if is_user else markdown_to_html(text)
        tag_h = f" <span style='color:#0F766E; font-size:8pt;'>[{html.escape(tag)}]</span>" if tag else ""
        if is_user:
            return (
                f"<div style='margin:6px 0 6px 32px; padding:8px 10px; background:#DBEAFE; "
                f"border:1px solid #93C5FD; border-radius:6px;'>"
                f"<b style='color:#1E3A8A;'>{html.escape(sender)}</b><br>{body_html}</div>"
            )
        return (
            f"<div style='margin:6px 24px 6px 0; padding:8px 10px; background:#F8FAFC; "
            f"border:1px solid #CBD5E1; border-radius:6px;'>"
            f"<b style='color:#0F172A;'>{html.escape(sender)}</b>{tag_h}"
            f"<div style='margin-top:4px;'>{body_html}</div></div>"
        )

    def _render_chat(self, streaming_text: Optional[str] = None) -> None:
        blocks: List[str] = []
        if not self.chat_history and streaming_text is None:
            blocks.append(
                self._build_bubble_html(
                    f"Personal AI Studio v{APP_VERSION}",
                    f"### Chào bạn! Phiên bản **v{APP_VERSION}** đã sẵn sàng:\n"
                    "- **Chat Markdown đẹp & `Ctrl+Enter`:** Hiển thị tiêu đề, bảng, danh sách, khung mã nền tối trực tiếp khi Streaming + nút **Stop**.\n"
                    "- **IDE nâng cấp (`Ctrl+F` & Auto-Save 30s):** Mở thư mục dự án, tìm/thay thế nhanh, tô màu cú pháp & nút `+ Setup EXE Kit`.\n"
                    "- **Dịch file Word theo lô giữ định dạng** & **Xuất Báo cáo ra Word / PDF / Markdown**.\n"
                    "- **HTTP/HTTPS Proxy** trong `AI Settings` cho mạng có tường lửa.\n- **Tự động lưu liên tục (`✓ Auto-Saved`):** Tự lưu mọi thay đổi sau 2 giây (không làm đơ giao diện) & khôi phục nguyên trạng khi mở lại.\n- **Tích hợp MV QUEEN BAY Portage Bill Studio v6.8:** Tab `Portage Bill (MV QUEEN BAY)` quản lý lương 22 thuyền viên, Bond Store, Provisions, nhập hóa đơn PDF & xuất Excel/PDF.",
                    is_user=False,
                    tag=f"v{APP_VERSION} Ready",
                )
            )
        else:
            for msg in self.chat_history:
                is_u = msg.get("role") == "user"
                blocks.append(
                    self._build_bubble_html(
                        "Bạn" if is_u else "AI Studio",
                        str(msg.get("content", "") or ""),
                        is_user=is_u,
                        tag=str(msg.get("tag", "") or ""),
                    )
                )
            if streaming_text is not None:
                blocks.append(
                    self._build_bubble_html(
                        "AI Studio",
                        streaming_text + " ▌",
                        is_user=False,
                        tag="Đang trả lời (Streaming)...",
                    )
                )
        self.chat_view.setHtml("".join(blocks))
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_attach_image(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Attach Technical Diagram / Screenshot", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self.attached_image_path = p
            self._refresh_attach_label()

    def _on_attach_file(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Attach Source Code / Text File", "", "Text & Code (*.py *.cs *.js *.html *.css *.json *.txt *.md *.yml *.xml *.log);;All Files (*.*)")
        if p:
            self.attached_text_path = p
            self._refresh_attach_label()

    def _clear_attachments(self) -> None:
        self.attached_image_path = ""
        self.attached_text_path = ""
        self._refresh_attach_label()

    def _refresh_attach_label(self) -> None:
        parts = []
        if self.attached_image_path:
            parts.append(f"Ảnh: {os.path.basename(self.attached_image_path)}")
        if self.attached_text_path:
            parts.append(f"Tệp: {os.path.basename(self.attached_text_path)}")
        self.lbl_attach.setText("  |  ".join(parts) if parts else "Không có tệp đính kèm")

    def _fill_and_send(self, prompt_text: str) -> None:
        self.txt_prompt.setPlainText(prompt_text)
        self._on_send_clicked()

    def _on_send_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        prompt = self.txt_prompt.toPlainText().strip()
        if not prompt:
            return
        self.txt_prompt.clear()

        self.chat_history.append({"role": "user", "content": prompt, "tag": ""})
        self._mark_dirty()
        self._stream_buf = ""
        self._stream_dirty = False
        self._render_chat(streaming_text="Đang kết nối AI...")

        pid = str(self.cb_provider.currentData() or "auto")
        mode = str(self.cb_mode.currentData() or "software_builder")
        rag_ctx = ""
        self._last_rag_sources = []
        if self.chk_use_rag.isChecked():
            cat_f = self.cb_chat_kb_cat.currentText()
            rag_ctx, hits = self.kb.build_rag_context(
                prompt,
                top_k=int(self.settings.get("rag_top_k", 6) or 6),
                category_filter=cat_f,
            )
            if hits:
                seen_src = []
                for h in hits:
                    lbl = f"{h['filename']} ({h['location']})"
                    if lbl not in seen_src:
                        seen_src.append(lbl)
                self._last_rag_sources = seen_src
                self.status.showMessage(f"Đã truy xuất {len(hits)} đoạn từ Kho Data AI: {', '.join(seen_src[:3])}")

        self.btn_send.setEnabled(False)
        self.btn_send.setText("Streaming...")
        self.btn_stop.setEnabled(True)
        self._stream_timer.start()

        self._worker = _StudioAiWorker(
            provider_id=pid,
            prompt=prompt,
            settings=self.settings,
            work_mode=mode,
            chat_history=self.chat_history[:-1],
            rag_context=rag_ctx,
            project_files=self.project_files,
            image_path=self.attached_image_path,
            attached_file=self.attached_text_path,
        )
        self._worker.chunk_received.connect(self._on_stream_chunk)
        self._worker.done.connect(self._on_ai_done)
        self._worker.failed.connect(self._on_ai_failed)
        self._worker.start()

    def _on_stop_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
        self.btn_stop.setEnabled(False)
        self.status.showMessage("Đang dừng phản hồi AI...")

    def _on_stream_chunk(self, delta: str) -> None:
        self._stream_buf += delta
        self._stream_dirty = True

    def _flush_stream_render(self) -> None:
        if self._stream_dirty:
            self._stream_dirty = False
            self._render_chat(streaming_text=self._stream_buf)

    def _on_ai_done(self, res: Dict[str, Any]) -> None:
        self._stream_timer.stop()
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Send to AI\n(Ctrl+Enter)")
        self.btn_stop.setEnabled(False)
        self._clear_attachments()

        text = str(res.get("text", "") or self._stream_buf or "")
        if res.get("cancelled"):
            text = (text + "\n\n*[Đã dừng theo yêu cầu người dùng]*").strip()
        if self._last_rag_sources:
            src_line = " | ".join(self._last_rag_sources[:4])
            text = f"> **Nguồn Data đã dùng:** {src_line}\n\n{text}"
        if res.get("fallback_note"):
            text = f"> *{res['fallback_note']}*\n\n{text}"

        tag = f"{res.get('provider_label', 'AI')} • {res.get('elapsed_sec', 0)}s"
        if res.get("cancelled"):
            tag += " • Stopped"

        self.chat_history.append({"role": "assistant", "content": text, "tag": tag})
        self._render_chat(streaming_text=None)

        files = res.get("files") or {}
        if files:
            if res.get("project_name"):
                self.le_proj_name.setText(res["project_name"])
            self.project_files.update(files)
            self._refresh_project_list(select_path=next(iter(files.keys())))
            self.status.showMessage(
                f"AI ({res.get('provider_label')}) đã tạo/cập nhật {len(files)} tệp mã nguồn trong IDE ({res.get('elapsed_sec')}s)."
            )
        else:
            self.status.showMessage(f"Hoàn tất phản hồi từ {res.get('provider_label')} ({res.get('elapsed_sec')}s).")

        self._save_all_state(manual=False)

    def _on_ai_failed(self, err: str) -> None:
        self._stream_timer.stop()
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Send to AI\n(Ctrl+Enter)")
        self.btn_stop.setEnabled(False)
        self.chat_history.append({"role": "assistant", "content": f"**Lỗi:** {err}", "tag": "Error"})
        self._render_chat(streaming_text=None)

    def _on_export_chat_report(self) -> None:
        if not self.chat_history:
            QMessageBox.information(self, "Trống", "Chưa có nội dung hội thoại nào để xuất báo cáo.")
            return
        pname = sanitize_rel_path(self.le_proj_name.text().strip()) or "AI_Studio_Report"
        base = self.settings.get("last_export_dir", "") or os.path.expanduser("~/Documents")
        suggested = os.path.join(base, f"{pname}_Report.docx")
        out_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Xuất Báo cáo Hội thoại & Kỹ thuật (Word / PDF / Markdown)",
            suggested,
            "Word Document (*.docx);;PDF Document (*.pdf);;Markdown Document (*.md)",
        )
        if not out_path:
            return
        try:
            low = out_path.lower()
            if low.endswith(".pdf") or "PDF Document" in selected_filter:
                if not low.endswith(".pdf"):
                    out_path += ".pdf"
                export_chat_to_pdf(out_path, f"Personal AI Studio — {pname}", self.chat_history, self.project_files)
            elif low.endswith(".md") or "Markdown" in selected_filter:
                if not low.endswith(".md"):
                    out_path += ".md"
                export_chat_to_markdown(out_path, f"Personal AI Studio — {pname}", self.chat_history, self.project_files)
            else:
                if not low.endswith(".docx"):
                    out_path += ".docx"
                export_chat_to_word(out_path, f"Personal AI Studio — {pname}", self.chat_history, self.project_files)
            self.settings["last_export_dir"] = os.path.dirname(out_path)
            save_settings(self.settings)
            QMessageBox.information(self, "Xuất Báo cáo thành công", f"Đã xuất báo cáo tại:\n{out_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi xuất báo cáo", str(exc))

    def _on_new_chat(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
        self.chat_history = []
        self.project_files = {}
        self.active_file_path = ""
        self.le_proj_name.setText("MySoftwareProject")
        self._refresh_project_list()
        self._render_chat()
        self._save_all_state(manual=False)

    # ==========================================================
    # MULTI-FILE CODE & SOFTWARE BUILDER IDE
    # ==========================================================
    def _refresh_project_list(self, select_path: str = "") -> None:
        self.lst_files.blockSignals(True)
        self.lst_files.clear()
        for rp in sorted(self.project_files.keys()):
            self.lst_files.addItem(QListWidgetItem(rp))
        self.lst_files.blockSignals(False)

        self.lbl_ide_status.setText(f"{len(self.project_files)} file(s) in project.")
        if not self.project_files:
            self._editor_guard = True
            self.active_file_path = ""
            self.code_editor.clear()
            self._editor_guard = False
            return

        target = select_path if select_path in self.project_files else sorted(self.project_files.keys())[0]
        for i in range(self.lst_files.count()):
            if self.lst_files.item(i).text() == target:
                self.lst_files.setCurrentRow(i)
                self._load_file_into_editor(target)
                break

    def _update_ide_metrics(self) -> None:
        n_files = len(self.project_files)
        if not self.active_file_path or self.active_file_path not in self.project_files:
            self.lbl_ide_status.setText(f"{n_files} file(s) in project.")
            return
        txt = self.project_files[self.active_file_path]
        n_lines = txt.count("\n") + 1 if txt else 0
        self.lbl_ide_status.setText(
            f"{n_files} file(s) in project   |   Active: {self.active_file_path} ({n_lines:,} lines, {len(txt):,} chars)"
        )

    def _on_copy_active_code(self) -> None:
        from PySide6.QtWidgets import QApplication
        txt = self.code_editor.toPlainText()
        if txt:
            QApplication.clipboard().setText(txt)
            self.status.showMessage(f"Đã sao chép mã nguồn '{self.active_file_path}' vào Clipboard.", 3000)

    def _load_file_into_editor(self, rel_path: str) -> None:
        self._editor_guard = True
        try:
            self.active_file_path = rel_path
            self.code_highlighter.set_language_by_filename(rel_path)
            self.code_editor.setPlainText(self.project_files.get(rel_path, ""))
            self._update_ide_metrics()
        finally:
            self._editor_guard = False

    def _on_file_selected(self, current: Optional[QListWidgetItem], _prev) -> None:
        if current is None:
            return
        self._load_file_into_editor(current.text())

    def _on_code_edited(self) -> None:
        if self._editor_guard or not self.active_file_path:
            return
        self.project_files[self.active_file_path] = self.code_editor.toPlainText()
        self._update_ide_metrics()
        self._mark_dirty()

    def _on_open_project_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Chọn thư mục mã nguồn dự án có sẵn trên máy", self.settings.get("last_export_dir", "")
        )
        if not folder:
            return
        try:
            pname, loaded = load_project_from_folder(folder)
            if not loaded:
                QMessageBox.warning(self, "Không tìm thấy mã nguồn", "Thư mục này không chứa tệp mã nguồn văn bản hỗ trợ.")
                return
            self.le_proj_name.setText(pname)
            self.project_files = loaded
            self._refresh_project_list()
            self._save_all_state(manual=False)
            self.status.showMessage(f"Đã mở dự án '{pname}' ({len(loaded)} tệp) — Bạn có thể yêu cầu AI đọc, sửa lỗi hoặc nâng cấp ngay.")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi mở thư mục dự án", str(exc))

    def _on_generate_installer_kit(self) -> None:
        pname = self.le_proj_name.text().strip() or "MySoftwareProject"
        bundle = generate_windows_build_bundle(pname, self.project_files)
        self.project_files.update(bundle)
        self._refresh_project_list(select_path="installer.iss")
        self._save_all_state(manual=False)
        QMessageBox.information(
            self,
            "Đã tạo Bộ Build Windows EXE",
            f"Đã tự động thêm {len(bundle)} tệp đóng gói vào dự án '{pname}':\n• "
            + "\n• ".join(sorted(bundle.keys()))
            + "\n\nBạn chỉ cần bấm 'Export .ZIP (GitHub)' và tải lên GitHub để biên dịch bộ cài Setup .exe & Portable .exe.",
        )

    def _on_add_project_file(self) -> None:
        name, ok = QInputDialog.getText(self, "Add New File", "Relative path (e.g. core/utils.py):")
        if not ok or not name.strip():
            return
        clean = sanitize_rel_path(name)
        if not clean:
            return
        if clean not in self.project_files:
            self.project_files[clean] = ""
        self._refresh_project_list(select_path=clean)
        self._mark_dirty()

    def _on_delete_project_file(self) -> None:
        if not self.active_file_path:
            return
        self.project_files.pop(self.active_file_path, None)
        self._refresh_project_list()
        self._mark_dirty()

    def _on_check_python(self) -> None:
        checks = validate_python_files(self.project_files)
        if not checks:
            QMessageBox.information(self, "Python Check", "Không có tệp `.py` nào trong dự án hiện tại.")
            return
        ok_n = sum(1 for _, ok, _ in checks if ok)
        lines = [f"{'✓' if ok else '✗'}  {rp}: {msg}" for rp, ok, msg in checks]
        QMessageBox.information(self, f"Python Syntax Check ({ok_n}/{len(checks)} OK)", "\n".join(lines))

    def _on_run_active_py(self) -> None:
        if not self.active_file_path or not self.active_file_path.lower().endswith(".py"):
            QMessageBox.information(self, "Run Python", "Hãy chọn một tệp `.py` trong danh sách bên trái để chạy thử.")
            return
        py_exe = "python" if getattr(sys, "frozen", False) else sys.executable

        with tempfile.TemporaryDirectory() as tmp:
            export_project_to_folder(self.project_files, tmp)
            target = os.path.join(tmp, self.active_file_path)
            try:
                proc = subprocess.run([py_exe, target], cwd=tmp, capture_output=True, text=True, timeout=15)
                out = (proc.stdout or "") + ("\n[STDERR]\n" + proc.stderr if proc.stderr else "")
                QMessageBox.information(
                    self, f"Run Output (exit={proc.returncode})", (out.strip() or "(No console output)")[:3500]
                )
            except FileNotFoundError:
                QMessageBox.warning(self, "Python Not Found", "Cần cài Python trên Windows để chạy trực tiếp, hoặc xuất ZIP đẩy lên GitHub Actions để biên dịch .exe.")
            except subprocess.TimeoutExpired:
                QMessageBox.information(self, "Timeout", "Script chạy quá 15 giây (nếu là ứng dụng GUI, hãy bấm 'Save Folder' để chạy trực tiếp hoặc 'Export .ZIP' để build .exe).")
            except Exception as exc:
                QMessageBox.critical(self, "Run Error", str(exc))

    def _on_export_folder(self) -> None:
        if not self.project_files:
            QMessageBox.warning(self, "Empty Project", "Chưa có tệp mã nguồn nào để xuất.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder to Save Project", self.settings.get("last_export_dir", ""))
        if not folder:
            return
        target = os.path.join(folder, sanitize_rel_path(self.le_proj_name.text().strip()) or "MySoftwareProject")
        n = export_project_to_folder(self.project_files, target)
        self.settings["last_export_dir"] = folder
        save_settings(self.settings)
        QMessageBox.information(self, "Project Saved", f"Đã lưu {n} tệp mã nguồn vào thư mục:\n{target}")

    def _on_export_zip(self) -> None:
        if not self.project_files:
            QMessageBox.warning(self, "Empty Project", "Chưa có tệp mã nguồn nào để đóng gói ZIP.")
            return
        pname = sanitize_rel_path(self.le_proj_name.text().strip()) or "MySoftwareProject"
        base = self.settings.get("last_export_dir", "") or os.path.expanduser("~/Documents")
        suggested = os.path.join(base, f"{pname}.zip")
        out_zip, _ = QFileDialog.getSaveFileName(self, "Export Software Project (.zip)", suggested, "ZIP Archive (*.zip)")
        if not out_zip:
            return
        n = export_project_to_zip(self.project_files, out_zip)
        self.settings["last_export_dir"] = os.path.dirname(out_zip)
        save_settings(self.settings)
        QMessageBox.information(self, "ZIP Exported", f"Đã đóng gói {n} tệp dự án sẵn sàng tải lên GitHub:\n{out_zip}")

    def _load_project_from_compare(self, proj_name: str, files_map: Dict[str, str]) -> None:
        if proj_name:
            self.le_proj_name.setText(proj_name)
        self.project_files.update(files_map)
        self._refresh_project_list(select_path=next(iter(files_map.keys())))
        self.tabs.setCurrentIndex(0)
        self._save_all_state(manual=False)
        self.status.showMessage(f"Đã chuyển {len(files_map)} tệp mã nguồn từ tab Compare sang Software Builder.")

    # ==========================================================
    # SAVED SESSIONS & PERSISTENT WORKSPACE
    # ==========================================================
    def _on_save_session_snapshot(self) -> None:
        title, ok = QInputDialog.getText(
            self, "Save Session Snapshot", "Tên phiên làm việc:", text=self.le_proj_name.text().strip() or "Session"
        )
        if not ok or not title.strip():
            return
        save_session_snapshot(
            title=title.strip(),
            work_mode=str(self.cb_mode.currentData() or "software_builder"),
            project_name=self.le_proj_name.text().strip(),
            chat_history=self.chat_history,
            project_files=self.project_files,
        )
        self._refresh_sessions_table()
        self.status.showMessage(f"Đã lưu phiên '{title.strip()}' vào Saved Sessions.")

    def _refresh_sessions_table(self) -> None:
        self._sessions_cache = list_saved_sessions()
        self.tbl_sessions.setRowCount(len(self._sessions_cache))
        for ri, s in enumerate(self._sessions_cache):
            self.tbl_sessions.setItem(ri, 0, QTableWidgetItem(str(s.get("title", ""))))
            self.tbl_sessions.setItem(ri, 1, QTableWidgetItem(str(s.get("project_name", ""))))
            self.tbl_sessions.setItem(ri, 2, QTableWidgetItem(str(s.get("work_mode", ""))))
            self.tbl_sessions.setItem(ri, 3, QTableWidgetItem(str(s.get("file_count", 0))))
            self.tbl_sessions.setItem(ri, 4, QTableWidgetItem(str(s.get("saved_at", ""))))

    def _on_open_session(self) -> None:
        row = self.tbl_sessions.currentRow()
        if row < 0 or row >= len(self._sessions_cache):
            return
        s = self._sessions_cache[row]
        self.chat_history = list(s.get("chat_history") or [])
        self.project_files = dict(s.get("project_files") or {})
        self.le_proj_name.setText(str(s.get("project_name", "MySoftwareProject") or "MySoftwareProject"))
        self._render_chat()
        self._refresh_project_list()
        self.tabs.setCurrentIndex(0)
        self._save_all_state(manual=False)

    def _on_delete_session(self) -> None:
        row = self.tbl_sessions.currentRow()
        if row < 0 or row >= len(self._sessions_cache):
            return
        delete_session_snapshot(self._sessions_cache[row].get("_filepath", ""))
        self._refresh_sessions_table()

    def _restore_workspace(self) -> None:
        self.chat_history = list(self.workspace.get("chat_history") or [])
        self.project_files = dict(self.workspace.get("project_files") or {})
        self.le_proj_name.setText(str(self.workspace.get("project_name", "MySoftwareProject") or "MySoftwareProject"))
        sizes = self.workspace.get("splitter_sizes", [540, 780])
        if isinstance(sizes, list) and len(sizes) == 2 and sum(sizes) > 200:
            self.main_splitter.setSizes([int(sizes[0]), int(sizes[1])])
        tab_i = int(self.workspace.get("active_tab", 0) or 0)
        if 0 <= tab_i < self.tabs.count():
            self.tabs.setCurrentIndex(tab_i)
        self._render_chat()
        self._refresh_project_list()
        self._dirty = False

    def _on_main_tab_changed(self, _idx: int) -> None:
        if hasattr(self, "portage_panel") and self.portage_panel is not None:
            try:
                self.portage_panel.save_now_from_host()
            except Exception:
                pass
        self._mark_dirty()

    def _on_unified_save_shortcut(self) -> None:
        pb_msg = ""
        if hasattr(self, "portage_panel") and self.portage_panel is not None:
            if self.tabs.currentWidget() is self.portage_panel or (
                getattr(self.portage_panel, "mgr", None) and self.portage_panel.mgr.dirty
            ):
                if self.portage_panel.save_now_from_host():
                    pb_msg = " + Portage Bill Excel"
        self._save_all_state(manual=True, extra_note=pb_msg)

    def _save_all_state(self, manual: bool = False, extra_note: str = "") -> None:
        ws = {
            "active_tab": self.tabs.currentIndex(),
            "splitter_sizes": self.main_splitter.sizes(),
            "chat_history": self.chat_history[-60:],
            "project_name": self.le_proj_name.text().strip() or "MySoftwareProject",
            "project_files": self.project_files,
        }
        save_workspace_state(ws)
        save_settings(self.settings)
        self._dirty = False
        ts = datetime.now().strftime("%H:%M:%S")
        if hasattr(self, "lbl_autosave_pill"):
            self.lbl_autosave_pill.setText(f"✓ Auto-Saved {ts[:5]}")
            self.lbl_autosave_pill.setStyleSheet(
                "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981; "
                "border-radius: 9px; padding: 1px 8px; font-size: 8pt; font-weight: bold;"
            )
        if manual:
            self.status.showMessage(f"Đã lưu toàn bộ phiên làm việc & mã nguồn{extra_note} lúc {ts}!")

    def _restore_geometry(self) -> None:
        from PySide6.QtWidgets import QApplication
        self.setMinimumSize(960, 600)
        g = self.settings.get("window_geometry") or {}
        w = max(960, int(g.get("width", 1280)))
        h = max(600, int(g.get("height", 760)))
        x = max(0, int(g.get("x", 30)))
        y = max(0, int(g.get("y", 20)))
        scr = QApplication.primaryScreen()
        if scr is not None:
            ag = scr.availableGeometry()
            w = min(w, ag.width())
            h = min(h, ag.height())
            x = min(max(ag.left(), x), max(ag.left(), ag.right() - w))
            y = min(max(ag.top(), y), max(ag.top(), ag.bottom() - h))
        self.resize(w, h)
        self.move(x, y)
        if g.get("maximized", False):
            self.showMaximized()

    def closeEvent(self, event) -> None:
        if hasattr(self, "_live_autosave_timer"):
            self._live_autosave_timer.stop()
        if hasattr(self, "_autosave_timer"):
            self._autosave_timer.stop()
        if hasattr(self, "lop_panel") and self.lop_panel is not None:
            try:
                self.lop_panel.flush_save_on_exit()
            except Exception:
                pass
        if hasattr(self, "portage_panel") and self.portage_panel is not None:
            if not self.portage_panel.flush_save_on_exit():
                event.ignore()
                return
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
        if (self.settings.get("ollama") or {}).get("stop_on_exit", True):
            self.ollama_mgr.stop_server()
        rect = self.normalGeometry() if self.isMaximized() else self.geometry()
        self.settings["window_geometry"] = {
            "width": rect.width(),
            "height": rect.height(),
            "x": rect.x(),
            "y": rect.y(),
            "maximized": self.isMaximized(),
        }
        self._save_all_state(manual=False)
        super().closeEvent(event)
