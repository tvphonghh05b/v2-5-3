import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QDate, QLocale, QTimer, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from maritime_lop_studio.core.auto_calc import (
    SHIP_TZ_OPTIONS,
    auto_calculate_table,
    convert_lt_to_utc,
    convert_utc_to_lt,
    fmt_dd_mmm_yy,
    now_ship_lt_and_utc,
)
from maritime_lop_studio.core.docx_engine import FieldSpec, FormSummary, MaritimeFormEngine
from maritime_lop_studio.core.pdf_engine import export_pdf
from maritime_lop_studio.core.storage import (
    delete_draft,
    increment_ref_counter,
    list_drafts,
    load_profile,
    load_workspace,
    preview_next_ref_no,
    resource_path,
    save_draft,
    save_profile,
    save_workspace,
)
from maritime_lop_studio.ui.ai_assistant_panel import AiAssistantPanel
from maritime_lop_studio.ui.auto_generate_dialog import AutoGenerateFormDialog
from maritime_lop_studio.ui.custom_form_dialog import CustomFormDialog
from maritime_lop_studio.ui.imo_update_dialog import ImoRulesUpdateDialog
from maritime_lop_studio.ui.profile_dialog import ShipProfileDialog


def open_file_default(path: str) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class DatePickerField(QWidget):
    """Text box + Calendar popup + Today (Ship TZ aware) + Clear formatted strictly as dd/MMM/yy."""

    valueChanged = Signal(str)

    def __init__(self, is_utc: bool = False, tz_provider: Optional[Callable[[], str]] = None, parent=None):
        super().__init__(parent)
        self.is_utc = is_utc
        self._tz_provider = tz_provider
        self._silent = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("DD/MMM/YY")
        self.edit.setFixedWidth(135)
        self.edit.textChanged.connect(self._on_text_changed)

        btn_cal = QPushButton("Calendar")
        btn_cal.setMinimumWidth(86)
        btn_cal.setToolTip("Open Calendar Picker")
        btn_cal.clicked.connect(self._open_calendar)

        btn_today = QPushButton("Today")
        btn_today.setMinimumWidth(68)
        btn_today.clicked.connect(self.set_today)

        btn_clear = QPushButton("Clear")
        btn_clear.setMinimumWidth(64)
        btn_clear.clicked.connect(lambda: self.set_value("", emit=True))

        lay.addWidget(self.edit)
        lay.addWidget(btn_cal)
        lay.addWidget(btn_today)
        lay.addWidget(btn_clear)
        lay.addStretch(1)

    def _now_dt(self) -> datetime:
        tz_str = self._tz_provider() if self._tz_provider else "UTC+00:00"
        lt_now, utc_now = now_ship_lt_and_utc(tz_str)
        return utc_now if self.is_utc else lt_now

    def _on_text_changed(self, txt: str) -> None:
        if not self._silent:
            self.valueChanged.emit(txt.strip())

    def _open_calendar(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Select Date (dd/MMM/yy)")
        v = QVBoxLayout(dlg)
        cal = QCalendarWidget()
        cal.setLocale(QLocale(QLocale.Language.English, QLocale.Country.UnitedKingdom))
        cal.setGridVisible(True)
        now = self._now_dt()
        cal.setSelectedDate(QDate(now.year, now.month, now.day))
        v.addWidget(cal)

        def on_pick(qdate: QDate):
            dt = datetime(qdate.year(), qdate.month(), qdate.day())
            self.set_value(fmt_dd_mmm_yy(dt), emit=True)
            dlg.accept()

        cal.clicked.connect(on_pick)
        btn_ok = QPushButton("Use Selected Date")
        btn_ok.clicked.connect(lambda: on_pick(cal.selectedDate()))
        v.addWidget(btn_ok)
        dlg.exec()

    def set_today(self) -> None:
        self.set_value(fmt_dd_mmm_yy(self._now_dt()), emit=True)

    def value(self) -> str:
        return self.edit.text().strip()

    def set_value(self, val: str, emit: bool = False) -> None:
        self._silent = not emit
        try:
            self.edit.setText(str(val or ""))
        finally:
            self._silent = False


class TimePickerField(QWidget):
    """Editable HH:MM dropdown (00:00..23:30) + Now LT/UTC (Ship TZ aware) + Clear buttons."""

    valueChanged = Signal(str)

    def __init__(
        self,
        options: List[str],
        is_utc: bool = False,
        tz_provider: Optional[Callable[[], str]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.is_utc = is_utc
        self._tz_provider = tz_provider
        self._silent = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setFixedWidth(135)
        self.combo.setMinimumContentsLength(6)
        self.combo.addItem("")
        for opt in options:
            self.combo.addItem(opt)
        self.combo.setCurrentText("")
        if self.combo.lineEdit():
            self.combo.lineEdit().setPlaceholderText("HH:MM")
        self.combo.currentTextChanged.connect(self._on_text_changed)

        btn_now = QPushButton("Now UTC" if is_utc else "Now LT")
        btn_now.setMinimumWidth(86)
        btn_now.clicked.connect(self.set_now)

        btn_clear = QPushButton("Clear")
        btn_clear.setMinimumWidth(64)
        btn_clear.clicked.connect(lambda: self.set_value("", emit=True))

        lay.addWidget(self.combo)
        lay.addWidget(btn_now)
        lay.addWidget(btn_clear)
        lay.addStretch(1)

    def _now_dt(self) -> datetime:
        tz_str = self._tz_provider() if self._tz_provider else "UTC+00:00"
        lt_now, utc_now = now_ship_lt_and_utc(tz_str)
        return utc_now if self.is_utc else lt_now

    def _on_text_changed(self, txt: str) -> None:
        le = self.combo.lineEdit()
        if le is not None and not le.hasFocus():
            le.setCursorPosition(0)
        if not self._silent:
            self.valueChanged.emit(txt.strip())

    def set_now(self) -> None:
        self.set_value(self._now_dt().strftime("%H:%M"), emit=True)

    def value(self) -> str:
        return self.combo.currentText().strip()

    def set_value(self, val: str, emit: bool = False) -> None:
        self._silent = not emit
        try:
            self.combo.setCurrentText(str(val or ""))
            le = self.combo.lineEdit()
            if le is not None:
                le.setCursorPosition(0)
        finally:
            self._silent = False


class MainWindow(QMainWindow):
    dataChanged = Signal()

    def __init__(self, embedded_mode: bool = False, studio_settings_provider: Optional[Callable[[], Dict[str, Any]]] = None, kb=None):
        super().__init__()
        self._embedded_mode = bool(embedded_mode)
        self._studio_settings_provider = studio_settings_provider
        self._kb = kb
        self.setWindowTitle("Maritime LOP & NOR Manager — Full Auto Mode")
        icon_path = resource_path(os.path.join("assets", "app_icon.ico"))
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.profile = load_profile()
        self.workspace = load_workspace()
        self.engine = MaritimeFormEngine()

        self.current_form: Optional[FormSummary] = None
        self.current_fields: List[FieldSpec] = []
        self.current_tables: List[Dict[str, Any]] = []
        self.field_widgets: Dict[str, Tuple[str, Any]] = {}
        self.table_widgets: Dict[str, QTableWidget] = {}
        self.active_draft_path: str = ""
        self._sync_guard: bool = False
        self._calc_guard: bool = False
        self._dirty: bool = False

        self._apply_stylesheet()
        self._build_ui()
        self._setup_shortcuts()
        self._setup_autosave_timer()
        self._restore_geometry()
        self._populate_tree()
        self._refresh_drafts_table()
        self._sync_quick_bar_from_profile()
        self._restore_last_session()

    def _setup_shortcuts(self) -> None:
        save_sc = QShortcut(QKeySequence.StandardKey.Save, self)
        save_sc.activated.connect(lambda: self._save_workspace(manual=True))

    def _setup_autosave_timer(self) -> None:
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(30000)  # silent safety auto-save every 30s if dirty
        self._autosave_timer.timeout.connect(self._on_autosave_tick)
        self._autosave_timer.start()

    def _on_autosave_tick(self) -> None:
        if self._dirty and self.current_form is not None:
            self._save_workspace(manual=False)
            self._dirty = False

    def _get_ship_tz(self) -> str:
        if hasattr(self, "qb_tz"):
            txt = self.qb_tz.currentText().strip()
            if txt:
                return txt
        return str(self.profile.get("ship_tz_offset", "UTC+00:00") or "UTC+00:00")

    def _is_auto_mode(self) -> bool:
        if hasattr(self, "qb_auto_mode"):
            return self.qb_auto_mode.isChecked()
        return bool(self.profile.get("auto_mode_enabled", True))

    def _apply_stylesheet(self) -> None:
        self.setStyleSheet("""
            QMainWindow { background-color: #F4F7FA; }
            QWidget { font-family: "Segoe UI", "Arial", sans-serif; font-size: 9.5pt; color: #1E293B; }
            QFrame#TopBar {
                background-color: #1B365D;
                border-bottom: 2px solid #0F2342;
            }
            QFrame#QuickBar {
                background-color: #EAF0F7;
                border-bottom: 1px solid #CBD5E1;
            }
            QLabel#AppTitle {
                color: #FFFFFF;
                font-size: 13pt;
                font-weight: bold;
            }
            QLabel#AppSubtitle {
                color: #BFDBFE;
                font-size: 8.5pt;
            }
            QLabel#QBLbl {
                color: #1B365D;
                font-weight: 700;
                font-size: 8.4pt;
            }
            QPushButton {
                background-color: #FFFFFF;
                color: #1B365D;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #EFF6FF;
                border-color: #2563EB;
            }
            QPushButton#SaveBtn {
                background-color: #15803D;
                color: #FFFFFF;
                border: 1px solid #166534;
            }
            QPushButton#SaveBtn:hover {
                background-color: #166534;
            }
            QPushButton#PrimaryBtn {
                background-color: #1D4ED8;
                color: #FFFFFF;
                border: 1px solid #1E40AF;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #1E40AF;
            }
            QPushButton#PdfBtn {
                background-color: #0F766E;
                color: #FFFFFF;
                border: 1px solid #115E59;
            }
            QPushButton#PdfBtn:hover {
                background-color: #115E59;
            }
            QPushButton#BothBtn {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: 1px solid #6D28D9;
            }
            QPushButton#BothBtn:hover {
                background-color: #6D28D9;
            }
            QPushButton#TopAction {
                background-color: #2C5282;
                color: #FFFFFF;
                border: 1px solid #4A6FA5;
            }
            QPushButton#TopAction:hover {
                background-color: #3B6998;
            }
            QPushButton#AddFormBtn {
                background-color: #15803D;
                color: #FFFFFF;
                border: 1px solid #166534;
            }
            QPushButton#AddFormBtn:hover {
                background-color: #166534;
            }
            QPushButton#AutoGenBtn {
                background-color: #D97706;
                color: #FFFFFF;
                border: 1px solid #B45309;
            }
            QPushButton#AutoGenBtn:hover {
                background-color: #B45309;
            }
            QPushButton#ImoBtn {
                background-color: #0284C7;
                color: #FFFFFF;
                border: 1px solid #0369A1;
            }
            QPushButton#ImoBtn:hover {
                background-color: #0369A1;
            }
            QPushButton#AiBtn {
                background-color: #7C3AED;
                color: #FFFFFF;
                border: 1px solid #6D28D9;
            }
            QPushButton#AiBtn:hover {
                background-color: #6D28D9;
            }
            QPushButton#DangerBtn {
                background-color: #FFFFFF;
                color: #B91C1C;
                border: 1px solid #FCA5A5;
            }
            QPushButton#DangerBtn:hover {
                background-color: #FEF2F2;
                border-color: #DC2626;
            }
            QTreeWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 4px;
            }
            QTreeWidget::item { padding: 4px 2px; }
            QTreeWidget::item:selected {
                background-color: #DBEAFE;
                color: #1B365D;
                font-weight: bold;
            }
            QGroupBox {
                font-weight: bold;
                color: #1B365D;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                margin-top: 10px;
                padding: 10px 10px 8px 10px;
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
            QLineEdit:focus, QComboBox:focus {
                border: 1.5px solid #2563EB;
            }
            QTabWidget::pane {
                border: 1px solid #CBD5E1;
                background: #F8FAFC;
                border-radius: 4px;
            }
            QTabBar::tab {
                background: #E2E8F0;
                color: #334E68;
                padding: 7px 16px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background: #FFFFFF;
                color: #1B365D;
                border-top: 2px solid #1B365D;
            }
            QTableWidget {
                background-color: #FFFFFF;
                gridline-color: #CBD5E1;
                border: 1px solid #CBD5E1;
            }
            QHeaderView::section {
                background-color: #1B365D;
                color: #FFFFFF;
                font-weight: bold;
                padding: 4px 6px;
                border: 1px solid #334E68;
            }
        """)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # ---- TOP MARITIME NAVY HEADER BAR ----
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(14, 9, 14, 9)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        lbl_title = QLabel("MARITIME LOP & NOR MANAGER")
        lbl_title.setObjectName("AppTitle")
        self.lbl_vessel_banner = QLabel()
        self.lbl_vessel_banner.setObjectName("AppSubtitle")
        self._update_vessel_banner()
        title_col.addWidget(lbl_title)
        title_col.addWidget(self.lbl_vessel_banner)
        top_lay.addLayout(title_col, 1)

        btn_ai = QPushButton("🤖 AI LOP")
        btn_ai.setObjectName("AiBtn")
        btn_ai.setToolTip("Built-in Online / Offline AI Assistant inside the software to draft any missing LOP form")
        btn_ai.clicked.connect(lambda: self._open_ai_assistant_tab(""))

        btn_auto_gen = QPushButton("⚡ Auto-Gen")
        btn_auto_gen.setObjectName("AutoGenBtn")
        btn_auto_gen.setToolTip("Quickly pick from 20 IMO blueprints or synthesize a missing form")
        btn_auto_gen.clicked.connect(lambda: self._open_auto_generate_dialog(""))

        btn_imo = QPushButton("⚖ IMO Rules")
        btn_imo.setObjectName("ImoBtn")
        btn_imo.setToolTip("Audit & update all forms to the latest IMO SOLAS / IMSBC 08-25 / MARPOL / Grain / ISO 8217:2024 rules")
        btn_imo.clicked.connect(self._open_imo_update_dialog)

        btn_add_form = QPushButton("＋ Import")
        btn_add_form.setObjectName("AddFormBtn")
        btn_add_form.setToolTip("Import an existing Word/Text LOP or manually create a custom form")
        btn_add_form.clicked.connect(self._open_add_custom_form_dialog)

        btn_profile = QPushButton("🚢 Ship Info")
        btn_profile.setObjectName("TopAction")
        btn_profile.setToolTip("Ship Particulars, Full Auto Mode Settings & Backup/Restore")
        btn_profile.clicked.connect(self._open_profile_dialog)

        btn_master = QPushButton("📚 Master")
        btn_master.setObjectName("TopAction")
        btn_master.setToolTip("Export complete Master Blank Form Library (.docx)")
        btn_master.clicked.connect(self._export_full_master)

        top_lay.addWidget(btn_ai)
        top_lay.addWidget(btn_auto_gen)
        top_lay.addWidget(btn_imo)
        top_lay.addWidget(btn_add_form)
        top_lay.addWidget(btn_profile)
        top_lay.addWidget(btn_master)
        main_lay.addWidget(top_bar)

        # ---- LIVE VOYAGE QUICK-SYNC BAR (FULL AUTO MODE) ----
        qb = QFrame()
        qb.setObjectName("QuickBar")
        qb_outer = QVBoxLayout(qb)
        qb_outer.setContentsMargins(10, 5, 10, 5)
        qb_outer.setSpacing(4)
        qb_r1 = QHBoxLayout()
        qb_r1.setSpacing(6)
        qb_r2 = QHBoxLayout()
        qb_r2.setSpacing(6)

        def _q_lbl(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("QBLbl")
            return lbl

        self.qb_vessel = QLineEdit()
        self.qb_vessel.setPlaceholderText("Vessel (e.g. QUEEN BAY)")
        self.qb_vessel.setMinimumWidth(120)
        self.qb_vessel.setMaximumWidth(165)

        self.qb_port = QLineEdit()
        self.qb_port.setPlaceholderText("Current Port")
        self.qb_port.setMinimumWidth(115)
        self.qb_port.setMaximumWidth(165)

        self.qb_voyage = QLineEdit()
        self.qb_voyage.setPlaceholderText("Voyage")
        self.qb_voyage.setFixedWidth(82)

        self.qb_cargo = QLineEdit()
        self.qb_cargo.setPlaceholderText("Cargo")
        self.qb_cargo.setMinimumWidth(90)
        self.qb_cargo.setMaximumWidth(135)

        self.qb_pos = QLineEdit()
        self.qb_pos.setPlaceholderText("Lat / Long Position")
        self.qb_pos.setMinimumWidth(155)
        self.qb_pos.setMaximumWidth(235)

        self.qb_tz = QComboBox()
        self.qb_tz.setEditable(True)
        self.qb_tz.setFixedWidth(104)
        for tz in SHIP_TZ_OPTIONS:
            self.qb_tz.addItem(tz)
        self.qb_tz.setToolTip("Ship's Local Time Zone offset relative to UTC (used for automatic LT ↔ UTC conversion)")

        self.qb_auto_mode = QCheckBox("Full Auto")
        self.qb_auto_mode.setChecked(bool(self.profile.get("auto_mode_enabled", True)))
        self.qb_auto_mode.setStyleSheet("font-weight: bold; color: #15803D;")
        self.qb_auto_mode.setToolTip("Live LT ↔ UTC conversion, same-form field mirroring, and automatic table math")

        btn_qb_apply = QPushButton("Sync to Form")
        btn_qb_apply.setStyleSheet("padding: 4px 10px; font-size: 8.5pt;")
        btn_qb_apply.clicked.connect(self._on_quick_bar_apply)

        self.qb_vessel.setMaximumWidth(220)
        self.qb_port.setMaximumWidth(220)
        self.qb_cargo.setMaximumWidth(220)
        self.qb_pos.setMaximumWidth(360)
        qb_r1.addWidget(_q_lbl("M/V:"))
        qb_r1.addWidget(self.qb_vessel, 1)
        qb_r1.addWidget(_q_lbl("Port:"))
        qb_r1.addWidget(self.qb_port, 1)
        qb_r1.addWidget(_q_lbl("Voy:"))
        qb_r1.addWidget(self.qb_voyage)
        qb_r1.addWidget(_q_lbl("Cargo:"))
        qb_r1.addWidget(self.qb_cargo, 1)

        qb_r2.addWidget(_q_lbl("Pos:"))
        qb_r2.addWidget(self.qb_pos, 1)
        qb_r2.addWidget(_q_lbl("TZ:"))
        qb_r2.addWidget(self.qb_tz)
        qb_r2.addWidget(self.qb_auto_mode)
        qb_r2.addWidget(btn_qb_apply)
        qb_outer.addLayout(qb_r1)
        qb_outer.addLayout(qb_r2)

        for le in (self.qb_vessel, self.qb_port, self.qb_voyage, self.qb_cargo, self.qb_pos):
            le.editingFinished.connect(self._on_quick_bar_edited)
        self.qb_tz.currentTextChanged.connect(self._on_quick_bar_tz_changed)
        self.qb_auto_mode.toggled.connect(self._on_auto_mode_toggled)

        main_lay.addWidget(qb)

        # ---- MAIN SPLITTER (LEFT TREE | RIGHT WORKSPACE) ----
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setContentsMargins(10, 8, 10, 6)

        # Left Panel: Search + 5-Group Form Library
        left_panel = QWidget()
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(6)

        self.le_search = QLineEdit()
        self.le_search.setPlaceholderText("Search all forms (e.g. 1.01, NOR, draft, rain, bunker)...")
        self.le_search.textChanged.connect(self._filter_tree)
        left_lay.addWidget(self.le_search)

        self.btn_search_autogen = QPushButton("+ Form not found — Ask AI to Create")
        self.btn_search_autogen.setObjectName("AiBtn")
        self.btn_search_autogen.setVisible(False)
        self.btn_search_autogen.clicked.connect(lambda: self._open_ai_assistant_tab(self.le_search.text().strip()))
        left_lay.addWidget(self.btn_search_autogen)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        left_lay.addWidget(self.tree, 1)
        left_panel.setMinimumWidth(240)
        left_panel.setMaximumWidth(450)
        self.splitter.addWidget(left_panel)

        # Right Panel: Selected Form Banner + Action Toolbar + Tabs
        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(6, 0, 0, 0)
        right_lay.setSpacing(7)

        # Form Title Header Card
        info_card = QFrame()
        info_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #CBD5E1; "
            "border-left: 5px solid #1B365D; border-radius: 4px; }"
        )
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(10, 7, 10, 7)
        info_lay.setSpacing(2)
        self.lbl_form_en = QLabel("Select a form on the left")
        self.lbl_form_en.setStyleSheet("font-size: 11pt; font-weight: bold; color: #1B365D; border: none;")
        self.lbl_form_en.setWordWrap(True)
        self.lbl_form_vn = QLabel("")
        self.lbl_form_vn.setStyleSheet("font-size: 9pt; color: #475569; border: none;")
        self.lbl_form_vn.setWordWrap(True)
        info_lay.addWidget(self.lbl_form_en)
        info_lay.addWidget(self.lbl_form_vn)
        right_lay.addWidget(info_card)

        # Action Bar
        act_lay = QHBoxLayout()
        act_lay.setSpacing(5)

        btn_save = QPushButton("💾 Save")
        btn_save.setObjectName("SaveBtn")
        btn_save.setToolTip("Save current work now — automatically restored next time you open the app")
        btn_save.clicked.connect(lambda: self._save_workspace(manual=True))

        btn_autofill = QPushButton("⚡ Auto-Fill")
        btn_autofill.setToolTip("Fill all Vessel, Officer, Position, Port, Contacts, Date & Time fields automatically")
        btn_autofill.clicked.connect(self._run_full_autofill_now)

        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_current_form)

        btn_save_draft = QPushButton("Draft")
        btn_save_draft.setToolTip("Save a snapshot copy to the Saved Drafts archive list")
        btn_save_draft.clicked.connect(self._save_current_draft)

        self.btn_edit_custom = QPushButton("Edit")
        self.btn_edit_custom.setToolTip("Edit template wording, header, or table of this custom LOP form")
        self.btn_edit_custom.clicked.connect(self._edit_current_custom_form)
        self.btn_edit_custom.setVisible(False)

        self.btn_del_custom = QPushButton("Delete")
        self.btn_del_custom.setObjectName("DangerBtn")
        self.btn_del_custom.setToolTip("Delete this user-added custom form")
        self.btn_del_custom.clicked.connect(self._delete_current_custom_form)
        self.btn_del_custom.setVisible(False)

        btn_export_docx = QPushButton("Word")
        btn_export_docx.setObjectName("PrimaryBtn")
        btn_export_docx.clicked.connect(self._export_current_docx)

        btn_export_pdf = QPushButton("PDF")
        btn_export_pdf.setObjectName("PdfBtn")
        btn_export_pdf.clicked.connect(self._export_current_pdf)

        btn_export_both = QPushButton("Word + PDF")
        btn_export_both.setObjectName("BothBtn")
        btn_export_both.setToolTip("Export both editable Microsoft Word (.docx) and ready-to-send PDF (.pdf) in one click")
        btn_export_both.clicked.connect(self._export_current_both)

        act_lay.addWidget(btn_save)
        act_lay.addWidget(btn_autofill)
        act_lay.addWidget(btn_clear)
        act_lay.addWidget(btn_save_draft)
        act_lay.addWidget(self.btn_edit_custom)
        act_lay.addWidget(self.btn_del_custom)
        act_lay.addStretch(1)
        act_lay.addWidget(btn_export_docx)
        act_lay.addWidget(btn_export_pdf)
        act_lay.addWidget(btn_export_both)
        right_lay.addLayout(act_lay)

        # Tabs: Editor | Live Preview | Saved Drafts
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Tab 1: Scrollable Form Editor
        self.editor_scroll = QScrollArea()
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.editor_container = QWidget()
        self.editor_layout = QVBoxLayout(self.editor_container)
        self.editor_layout.setContentsMargins(10, 10, 10, 14)
        self.editor_layout.setSpacing(10)
        self.editor_scroll.setWidget(self.editor_container)
        self.tabs.addTab(self.editor_scroll, "Form Editor  (Điền biểu mẫu)")

        # Tab 2: Live Preview
        preview_w = QWidget()
        prev_lay = QVBoxLayout(preview_w)
        prev_lay.setContentsMargins(10, 10, 10, 10)
        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        self.txt_preview.setFont(QFont("Consolas", 9.5))
        prev_lay.addWidget(self.txt_preview)
        self.tabs.addTab(preview_w, "Live Text Preview  (Xem trước)")

        # Tab 3: Saved Drafts
        drafts_w = QWidget()
        dr_lay = QVBoxLayout(drafts_w)
        dr_lay.setContentsMargins(10, 10, 10, 10)
        dr_lay.setSpacing(8)

        dr_btns = QHBoxLayout()
        btn_load_dr = QPushButton("Open Selected Draft")
        btn_load_dr.setObjectName("PrimaryBtn")
        btn_load_dr.clicked.connect(self._load_selected_draft)
        btn_del_dr = QPushButton("Delete Selected")
        btn_del_dr.clicked.connect(self._delete_selected_draft)
        btn_ref_dr = QPushButton("Refresh")
        btn_ref_dr.clicked.connect(self._refresh_drafts_table)
        dr_btns.addWidget(btn_load_dr)
        dr_btns.addWidget(btn_del_dr)
        dr_btns.addWidget(btn_ref_dr)
        dr_btns.addStretch(1)
        dr_lay.addLayout(dr_btns)

        self.tbl_drafts = QTableWidget(0, 5)
        self.tbl_drafts.setHorizontalHeaderLabels(["Form", "Title", "Voyage", "Port", "Saved At"])
        self.tbl_drafts.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_drafts.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_drafts.horizontalHeader().setStretchLastSection(True)
        self.tbl_drafts.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_drafts.doubleClicked.connect(self._load_selected_draft)
        dr_lay.addWidget(self.tbl_drafts, 1)

        self.tabs.addTab(drafts_w, "Saved Drafts  (Bản nháp đã lưu)")

        # Tab 4: Embedded Hybrid AI LOP Assistant (Online + Offline)
        self.ai_panel = AiAssistantPanel(self.engine, lambda: self.profile, studio_settings_provider=self._studio_settings_provider, kb=self._kb, parent=self)
        self.ai_panel.formSyncedRequested.connect(self._on_ai_form_synced)
        self.ai_panel.openExistingRequested.connect(self._on_ai_open_existing)
        self.ai_panel.settingsChanged.connect(self._on_ai_settings_changed)
        self.tabs.addTab(self.ai_panel, "AI LOP Assistant  (Online / Offline)")

        right_lay.addWidget(self.tabs, 1)

        self.splitter.addWidget(right_panel)
        saved_sizes = self.workspace.get("splitter_sizes", [340, 980])
        if isinstance(saved_sizes, list) and len(saved_sizes) == 2 and sum(saved_sizes) > 200:
            self.splitter.setSizes([int(saved_sizes[0]), int(saved_sizes[1])])
        else:
            self.splitter.setSizes([340, 980])
        main_lay.addWidget(self.splitter, 1)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage("Ready — Full Auto Mode active (100% offline).")

    # ==========================================================
    # QUICK-SYNC BAR & LIVE FULL AUTO MODE HANDLERS
    # ==========================================================
    def _sync_quick_bar_from_profile(self) -> None:
        self._sync_guard = True
        try:
            self.qb_vessel.setText(str(self.profile.get("vessel_name", "") or ""))
            self.qb_port.setText(str(self.profile.get("default_port", "") or ""))
            self.qb_voyage.setText(str(self.profile.get("default_voyage", "") or ""))
            self.qb_cargo.setText(str(self.profile.get("default_cargo", "") or ""))
            self.qb_pos.setText(str(self.profile.get("default_position", "") or ""))
            self.qb_tz.setCurrentText(str(self.profile.get("ship_tz_offset", "UTC+00:00") or "UTC+00:00"))
            self.qb_auto_mode.setChecked(bool(self.profile.get("auto_mode_enabled", True)))
        finally:
            self._sync_guard = False

    def _on_quick_bar_edited(self) -> None:
        if self._sync_guard:
            return
        v_clean = re.sub(
            r"^(?:M/[VT]|M\.[VT]\.|M[VT])\.?\s+", "", self.qb_vessel.text().strip(), flags=re.IGNORECASE
        ).strip()
        self.profile["vessel_name"] = v_clean
        self.profile["default_port"] = self.qb_port.text().strip()
        self.profile["default_voyage"] = self.qb_voyage.text().strip()
        self.profile["default_cargo"] = self.qb_cargo.text().strip()
        self.profile["default_position"] = self.qb_pos.text().strip()
        save_profile(self.profile)
        self._update_vessel_banner()
        if self._is_auto_mode():
            self._apply_ship_profile_to_current(quiet=True)
            self._dirty = True

    def _on_quick_bar_tz_changed(self, tz_txt: str) -> None:
        if self._sync_guard:
            return
        tz_clean = tz_txt.strip()
        if tz_clean:
            self.profile["ship_tz_offset"] = tz_clean
            save_profile(self.profile)
            self._update_vessel_banner()
            if self._is_auto_mode():
                self._recompute_utc_from_first_lt()

    def _on_auto_mode_toggled(self, checked: bool) -> None:
        if self._sync_guard:
            return
        self.profile["auto_mode_enabled"] = checked
        save_profile(self.profile)
        state = "ON (Live LT ↔ UTC, Mirroring & Auto-Math)" if checked else "OFF (Manual Entry)"
        self.status.showMessage(f"Full Auto Mode: {state}")

    def _on_quick_bar_apply(self) -> None:
        self._on_quick_bar_edited()
        self.dataChanged.emit()
        self._apply_ship_profile_to_current(quiet=False)
        self._save_workspace(manual=False)

    def _run_full_autofill_now(self) -> None:
        self._on_quick_bar_edited()
        self._apply_ship_profile_to_current(quiet=True)
        self._auto_fill_all_dates_and_times(quiet=False, force_all=True)
        self._dirty = True

    def _on_live_field_edited(self, src_fld: FieldSpec, new_val: str) -> None:
        """Full Auto Mode: live same-form mirroring + LT ↔ UTC conversion."""
        self._dirty = True
        if self._sync_guard or not self._is_auto_mode():
            return
        self._sync_guard = True
        try:
            # 1. Mirror duplicate Ship/Voyage fields inside the same form (e.g., M/V Letterhead <-> Body <-> Sig)
            mirror_keys = {"vessel_name", "default_port", "default_position", "default_voyage", "default_cargo"}
            if src_fld.autofill_key in mirror_keys and new_val.strip():
                val_clean = new_val.strip()
                if src_fld.autofill_key == "vessel_name":
                    val_clean = re.sub(
                        r"^(?:M/[VT]|M\.[VT]\.|M[VT])\.?\s+", "", val_clean, flags=re.IGNORECASE
                    ).strip()
                elif src_fld.autofill_key == "default_position":
                    if val_clean.lower() not in ("on", "at position", "position"):
                        val_clean = re.sub(r"^at\s+position\s+", "", val_clean, flags=re.IGNORECASE)
                        val_clean = re.sub(r"\s+on$", "", val_clean, flags=re.IGNORECASE).strip()

                if val_clean:
                    for other in self.current_fields:
                        if other.key == src_fld.key or other.autofill_key != src_fld.autofill_key:
                            continue
                        if other.key in self.field_widgets:
                            okind, ow = self.field_widgets[other.key]
                            if okind == "text":
                                ow.setText(val_clean)
                            elif okind == "combo" and other.autofill_key == "default_position":
                                if "anchor" in other.label.lower() or "port limit" in other.label.lower():
                                    ow.setCurrentText(f"at position {val_clean} on")
                                else:
                                    ow.setCurrentText(val_clean)

                    # Keep Quick-Sync Bar updated live
                    if src_fld.autofill_key == "vessel_name":
                        self.qb_vessel.setText(val_clean)
                        self.profile["vessel_name"] = val_clean
                    elif src_fld.autofill_key == "default_port":
                        self.qb_port.setText(val_clean)
                        self.profile["default_port"] = val_clean
                    elif src_fld.autofill_key == "default_position":
                        self.qb_pos.setText(val_clean)
                        self.profile["default_position"] = val_clean
                    elif src_fld.autofill_key == "default_voyage":
                        self.qb_voyage.setText(val_clean)
                        self.profile["default_voyage"] = val_clean
                    elif src_fld.autofill_key == "default_cargo":
                        self.qb_cargo.setText(val_clean)
                        self.profile["default_cargo"] = val_clean
                    self._update_vessel_banner()

            # 2. Live LT <-> UTC conversion for paired Date + Time fields in the same section
            if src_fld.kind in ("date", "time"):
                self._sync_lt_utc_for_field(src_fld)
        finally:
            self._sync_guard = False

    def _find_lt_utc_groups(self, section: str) -> Tuple[Optional[FieldSpec], Optional[FieldSpec], Optional[FieldSpec], Optional[FieldSpec]]:
        lt_d = lt_t = utc_d = utc_t = None
        for f in self.current_fields:
            if f.section != section:
                continue
            low = f.label.lower()
            if f.kind == "date":
                if "(utc)" in low and utc_d is None:
                    utc_d = f
                elif "(lt)" in low and lt_d is None:
                    lt_d = f
            elif f.kind == "time":
                if "(utc)" in low and utc_t is None:
                    utc_t = f
                elif "(lt)" in low and lt_t is None:
                    lt_t = f
        return lt_d, lt_t, utc_d, utc_t

    def _sync_lt_utc_for_field(self, src_fld: FieldSpec) -> None:
        tz_str = self._get_ship_tz()
        low = src_fld.label.lower()
        lt_d, lt_t, utc_d, utc_t = self._find_lt_utc_groups(src_fld.section)

        if "(lt)" in low and lt_d and lt_t and utc_d and utc_t:
            d_val = self.field_widgets[lt_d.key][1].value()
            t_val = self.field_widgets[lt_t.key][1].value()
            res = convert_lt_to_utc(d_val, t_val, tz_str)
            if res:
                u_d, u_t = res
                self.field_widgets[utc_d.key][1].set_value(u_d, emit=False)
                self.field_widgets[utc_t.key][1].set_value(u_t, emit=False)
                # Special NOR Form 1.01 sync: Body LT/UTC -> NOR TENDERED BY VESSEL LT/UTC!
                if self.current_form and self.current_form.code == "1.01" and src_fld.section == "Body & Options":
                    s_ld, s_lt, s_ud, s_ut = self._find_lt_utc_groups("Signatures & Receipt")
                    if s_ld and s_lt and s_ud and s_ut:
                        self.field_widgets[s_ld.key][1].set_value(d_val, emit=False)
                        self.field_widgets[s_lt.key][1].set_value(t_val, emit=False)
                        self.field_widgets[s_ud.key][1].set_value(u_d, emit=False)
                        self.field_widgets[s_ut.key][1].set_value(u_t, emit=False)
                self.status.showMessage(f"Auto-converted LT ({d_val} {t_val}) → UTC ({u_d} {u_t}) using {tz_str}.")

        elif "(utc)" in low and lt_d and lt_t and utc_d and utc_t:
            d_val = self.field_widgets[utc_d.key][1].value()
            t_val = self.field_widgets[utc_t.key][1].value()
            res = convert_utc_to_lt(d_val, t_val, tz_str)
            if res:
                l_d, l_t = res
                self.field_widgets[lt_d.key][1].set_value(l_d, emit=False)
                self.field_widgets[lt_t.key][1].set_value(l_t, emit=False)
                if self.current_form and self.current_form.code == "1.01" and src_fld.section == "Body & Options":
                    s_ld, s_lt, s_ud, s_ut = self._find_lt_utc_groups("Signatures & Receipt")
                    if s_ld and s_lt and s_ud and s_ut:
                        self.field_widgets[s_ld.key][1].set_value(l_d, emit=False)
                        self.field_widgets[s_lt.key][1].set_value(l_t, emit=False)
                        self.field_widgets[s_ud.key][1].set_value(d_val, emit=False)
                        self.field_widgets[s_ut.key][1].set_value(t_val, emit=False)
                self.status.showMessage(f"Auto-converted UTC ({d_val} {t_val}) → LT ({l_d} {l_t}) using {tz_str}.")

    def _recompute_utc_from_first_lt(self) -> None:
        if self._sync_guard:
            return
        self._sync_guard = True
        try:
            for sec in ("Header Details", "Body & Options", "Signatures & Receipt"):
                lt_d, lt_t, utc_d, utc_t = self._find_lt_utc_groups(sec)
                if lt_d and lt_t and utc_d and utc_t:
                    d_val = self.field_widgets[lt_d.key][1].value()
                    t_val = self.field_widgets[lt_t.key][1].value()
                    res = convert_lt_to_utc(d_val, t_val, self._get_ship_tz())
                    if res:
                        self.field_widgets[utc_d.key][1].set_value(res[0], emit=False)
                        self.field_widgets[utc_t.key][1].set_value(res[1], emit=False)
        finally:
            self._sync_guard = False

    def _on_table_cell_changed(self, t_key: str, headers: List[str], tw: QTableWidget) -> None:
        """Full Auto Mode: live maritime math inside data tables (Deadfreight, Draft Survey, Bunkers, Off-Hire, etc.)."""
        self._dirty = True
        if self._calc_guard or not self._is_auto_mode() or self.current_form is None:
            return
        grid: List[List[str]] = []
        for ri in range(tw.rowCount()):
            row_vals = []
            for ci in range(tw.columnCount()):
                it = tw.item(ri, ci)
                row_vals.append(it.text() if it else "")
            grid.append(row_vals)

        updated_grid, hint = auto_calculate_table(self.current_form.code, headers, grid)
        if updated_grid != grid:
            self._calc_guard = True
            try:
                for ri in range(min(tw.rowCount(), len(updated_grid))):
                    for ci in range(min(tw.columnCount(), len(updated_grid[ri]))):
                        cur = tw.item(ri, ci).text() if tw.item(ri, ci) else ""
                        if updated_grid[ri][ci] != cur:
                            tw.setItem(ri, ci, QTableWidgetItem(updated_grid[ri][ci]))
            finally:
                self._calc_guard = False
        if hint:
            self.status.showMessage(hint)

    # ==========================================================
    # SESSION RESTORE & WORKSPACE PERSISTENCE
    # ==========================================================
    def _restore_last_session(self) -> None:
        if not self.engine.forms:
            return
        last_code = str(self.workspace.get("last_form_code", "1.01") or "1.01")
        if last_code not in self.engine._forms_by_code:
            last_code = self.engine.forms[0].code

        self._select_form_by_code(last_code, block_signals=True)
        self._load_form(last_code, stash_previous=False)

        last_tab = int(self.workspace.get("last_tab_index", 0) or 0)
        if 0 <= last_tab < self.tabs.count():
            self.tabs.setCurrentIndex(last_tab)

        last_saved = str(self.workspace.get("last_saved_at", "") or "").strip()
        if last_saved:
            self.status.showMessage(f"Restored last session: Form {last_code} (last saved {last_saved}).")

    def _commit_active_editors(self) -> None:
        fw = QApplication.focusWidget()
        if fw is not None:
            for tw in self.table_widgets.values():
                if tw.isAncestorOf(fw):
                    fw.clearFocus()
                    break

    def _stash_current_form_state(self) -> None:
        if self.current_form is None:
            return
        if not self.field_widgets and not self.table_widgets:
            return
        self._commit_active_editors()
        f_vals, t_vals = self._collect_values()
        self._sync_profile_from_values(f_vals)
        forms_data = self.workspace.setdefault("forms_data", {})
        forms_data[self.current_form.code] = {
            "fields": f_vals,
            "tables": t_vals,
        }
        self.workspace["last_form_code"] = self.current_form.code
        self.workspace["last_tab_index"] = self.tabs.currentIndex()
        self.workspace["splitter_sizes"] = self.splitter.sizes()
        self.workspace["last_saved_at"] = datetime.now().strftime("%d/%b/%y %H:%M:%S")

    def _save_workspace(self, manual: bool = False) -> None:
        self._stash_current_form_state()
        save_workspace(self.workspace)
        save_profile(self.profile)
        self._dirty = False
        if manual:
            ts = datetime.now().strftime("%H:%M:%S")
            code = self.current_form.code if self.current_form else ""
            self.status.showMessage(
                f"Saved Form {code} at {ts} — your work will be restored next time you open the app."
            )

    def _update_vessel_banner(self) -> None:
        v = self.profile.get("vessel_name", "").strip()
        imo = self.profile.get("imo_no", "").strip()
        voy = self.profile.get("default_voyage", "").strip()
        tz = str(self.profile.get("ship_tz_offset", "UTC+00:00") or "UTC+00:00")
        total_n = len(self.engine.forms)
        custom_n = sum(1 for f in self.engine.forms if f.is_custom)
        count_txt = f"{total_n} Shipboard Forms ({custom_n} Custom)" if custom_n else f"{total_n} Standardized Forms"
        if v:
            parts = [f"M/V {v}"]
            if imo:
                parts.append(f"IMO: {imo}")
            if voy:
                parts.append(f"Voy: {voy}")
            parts.append(f"Ship TZ: {tz}")
            self.lbl_vessel_banner.setText("  |  ".join(parts) + f"   —   {count_txt}")
        else:
            self.lbl_vessel_banner.setText(f"{count_txt}   |   Ship TZ: {tz}   |   Fill Voyage Quick Bar below or Ship Particulars")

    def _populate_tree(self) -> None:
        self.tree.clear()
        group_nodes: Dict[int, QTreeWidgetItem] = {}
        for fs in self.engine.forms:
            if fs.group_num not in group_nodes:
                g_item = QTreeWidgetItem([f"{fs.group_vn}"])
                g_item.setData(0, Qt.ItemDataRole.UserRole, None)
                f = g_item.font(0)
                f.setBold(True)
                g_item.setFont(0, f)
                self.tree.addTopLevelItem(g_item)
                g_item.setExpanded(fs.group_num == 1)
                group_nodes[fs.group_num] = g_item
            tag = " [Custom]" if fs.is_custom else ""
            c_item = QTreeWidgetItem([f"{fs.code} — {fs.title_en}{tag}"])
            c_item.setData(0, Qt.ItemDataRole.UserRole, fs.code)
            c_item.setToolTip(0, f"{fs.code}: {fs.title_en}\n{fs.title_vn}\nIssuer: {fs.issuer}")
            group_nodes[fs.group_num].addChild(c_item)

    def _filter_tree(self, query: str) -> None:
        q = query.strip().lower()
        total_matches = 0
        for gi in range(self.tree.topLevelItemCount()):
            g_item = self.tree.topLevelItem(gi)
            any_visible = False
            for ci in range(g_item.childCount()):
                c_item = g_item.child(ci)
                code = c_item.data(0, Qt.ItemDataRole.UserRole)
                fs = self.engine.get_form(code)
                hay = f"{fs.code} {fs.title_en} {fs.title_vn} {fs.issuer}".lower()
                match = (not q) or (q in hay)
                c_item.setHidden(not match)
                if match:
                    any_visible = True
                    total_matches += 1
            g_item.setHidden(not any_visible)
            if q and any_visible:
                g_item.setExpanded(True)

        if q and total_matches == 0:
            short_q = query.strip()[:30]
            self.btn_search_autogen.setText(f"+ Ask AI to Create: '{short_q}'")
            self.btn_search_autogen.setVisible(True)
        else:
            self.btn_search_autogen.setVisible(False)

    def _select_form_by_code(self, target_code: str, block_signals: bool = False) -> None:
        if block_signals:
            self.tree.blockSignals(True)
        try:
            for gi in range(self.tree.topLevelItemCount()):
                g_item = self.tree.topLevelItem(gi)
                for ci in range(g_item.childCount()):
                    c_item = g_item.child(ci)
                    if c_item.data(0, Qt.ItemDataRole.UserRole) == target_code:
                        g_item.setExpanded(True)
                        self.tree.setCurrentItem(c_item)
                        return
        finally:
            if block_signals:
                self.tree.blockSignals(False)

    def _on_tree_selection(self) -> None:
        items = self.tree.selectedItems()
        if not items:
            return
        code = items[0].data(0, Qt.ItemDataRole.UserRole)
        if not code:
            return
        if self.current_form is not None and self.current_form.code == code:
            return
        self._load_form(code, stash_previous=True)

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _load_form(
        self,
        code: str,
        preset_values: Optional[Dict[str, Any]] = None,
        stash_previous: bool = True,
    ) -> None:
        if stash_previous and self.current_form is not None:
            self._save_workspace(manual=False)

        self.current_form = self.engine.get_form(code)
        self.active_draft_path = ""
        badge = "  [Custom Form]" if self.current_form.is_custom else ""
        self.lbl_form_en.setText(f"Form {self.current_form.code} — {self.current_form.title_en}{badge}")
        self.lbl_form_vn.setText(f"{self.current_form.title_vn}   |   Issuer: {self.current_form.issuer}")
        self.btn_edit_custom.setVisible(self.current_form.is_custom)
        self.btn_del_custom.setVisible(self.current_form.is_custom)

        self.current_fields, self.current_tables = self.engine.parse_form_fields(code)
        self.field_widgets.clear()
        self.table_widgets.clear()
        self._clear_layout(self.editor_layout)

        section_order = ["Letterhead", "Header Details", "Body & Options", "Signatures & Receipt"]
        grouped: Dict[str, List[FieldSpec]] = {s: [] for s in section_order}
        for fld in self.current_fields:
            grouped.setdefault(fld.section, []).append(fld)

        self._sync_guard = True
        self._calc_guard = True
        try:
            for sec_name in section_order:
                sec_fields = grouped.get(sec_name, [])
                if not sec_fields:
                    continue
                gb = QGroupBox(sec_name.replace("&", "&&"))
                flay = QFormLayout(gb)
                flay.setSpacing(7)
                flay.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                for fld in sec_fields:
                    if fld.kind == "date":
                        w = DatePickerField(is_utc=("utc" in fld.label.lower()), tz_provider=self._get_ship_tz)
                        w.valueChanged.connect(lambda val, f=fld: self._on_live_field_edited(f, val))
                        self.field_widgets[fld.key] = ("date", w)
                        flay.addRow(f"{fld.label}:", w)
                    elif fld.kind == "time":
                        w = TimePickerField(fld.options, is_utc=("utc" in fld.label.lower()), tz_provider=self._get_ship_tz)
                        w.valueChanged.connect(lambda val, f=fld: self._on_live_field_edited(f, val))
                        self.field_widgets[fld.key] = ("time", w)
                        flay.addRow(f"{fld.label}:", w)
                    elif fld.kind in ("dropdown", "combobox"):
                        cb = QComboBox()
                        cb.setEditable(fld.kind == "combobox")
                        cb.addItem("")
                        for opt in fld.options:
                            cb.addItem(opt)
                        if fld.options:
                            cb.setCurrentIndex(1)
                        cb.currentTextChanged.connect(lambda val, f=fld: self._on_live_field_edited(f, val))
                        self.field_widgets[fld.key] = ("combo", cb)
                        flay.addRow(f"{fld.label}:", cb)
                    elif fld.kind == "checkbox":
                        chk = QCheckBox(fld.label)
                        chk.toggled.connect(lambda _=False: setattr(self, "_dirty", True))
                        self.field_widgets[fld.key] = ("checkbox", chk)
                        flay.addRow("", chk)
                    else:
                        le = QLineEdit()
                        le.setPlaceholderText(fld.label)
                        le.editingFinished.connect(lambda l=le, f=fld: self._on_live_field_edited(f, l.text()))
                        self.field_widgets[fld.key] = ("text", le)
                        flay.addRow(f"{fld.label}:", le)

                self.editor_layout.addWidget(gb)

                if sec_name == "Body & Options" and self.current_tables:
                    for ti, dt in enumerate(self.current_tables, 1):
                        t_gb = QGroupBox(f"Data Table {ti}  (Auto-Calculation Enabled)")
                        t_lay = QVBoxLayout(t_gb)
                        headers = dt["headers"]
                        rows = dt["rows"]
                        tw = QTableWidget(len(rows), len(headers))
                        tw.setHorizontalHeaderLabels(headers)
                        tw.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
                        tw.setMinimumHeight(min(260, 44 + len(rows) * 34))
                        for ri, r_vals in enumerate(rows):
                            for ci, val in enumerate(r_vals):
                                tw.setItem(ri, ci, QTableWidgetItem(val))
                        tw.cellChanged.connect(
                            lambda _r, _c, k=dt["key"], h=headers, w=tw: self._on_table_cell_changed(k, h, w)
                        )
                        self.table_widgets[dt["key"]] = tw
                        t_lay.addWidget(tw)
                        self.editor_layout.addWidget(t_gb)

            self.editor_layout.addStretch(1)

            saved_for_form = self.workspace.get("forms_data", {}).get(code)
            if preset_values is not None:
                self._apply_saved_values(preset_values)
            elif isinstance(saved_for_form, dict) and (saved_for_form.get("fields") or saved_for_form.get("tables")):
                self._apply_saved_values(saved_for_form)
            else:
                self._apply_ship_profile_to_current(quiet=True)
                if self.profile.get("auto_fill_datetime", True) or self.current_form.is_custom:
                    self._auto_fill_all_dates_and_times(quiet=True, force_all=self.current_form.is_custom)
                else:
                    self._set_header_date_today(quiet=True)
        finally:
            self._sync_guard = False
            self._calc_guard = False

        self.workspace["last_form_code"] = code
        if self.tabs.currentIndex() == 1:
            f_vals, t_vals = self._collect_values()
            self.txt_preview.setPlainText(self.engine.render_plain_preview(code, f_vals, t_vals))

        self.status.showMessage(f"Loaded Form {code} — {len(self.current_fields)} fields, {len(self.current_tables)} data table(s).")

    def _collect_values(self) -> Tuple[Dict[str, Any], Dict[str, List[List[str]]]]:
        f_vals: Dict[str, Any] = {}
        for key, (kind, w) in self.field_widgets.items():
            if kind == "date":
                f_vals[key] = w.value()
            elif kind == "time":
                f_vals[key] = w.value()
            elif kind == "combo":
                f_vals[key] = w.currentText().strip()
            elif kind == "checkbox":
                f_vals[key] = w.isChecked()
            else:
                f_vals[key] = w.text().strip()

        t_vals: Dict[str, List[List[str]]] = {}
        for t_key, tw in self.table_widgets.items():
            grid: List[List[str]] = []
            for ri in range(tw.rowCount()):
                row_list: List[str] = []
                for ci in range(tw.columnCount()):
                    it = tw.item(ri, ci)
                    row_list.append(it.text() if it else "")
                grid.append(row_list)
            t_vals[t_key] = grid
        return f_vals, t_vals

    def _apply_saved_values(self, saved: Dict[str, Any]) -> None:
        f_vals = saved.get("fields", {})
        t_vals = saved.get("tables", {})
        for key, (kind, w) in self.field_widgets.items():
            if key not in f_vals:
                continue
            val = f_vals[key]
            if kind == "date":
                w.set_value(val, emit=False)
            elif kind == "time":
                w.set_value(val, emit=False)
            elif kind == "combo":
                w.setCurrentText(str(val or ""))
            elif kind == "checkbox":
                w.setChecked(bool(val))
            else:
                w.setText(str(val or ""))

        for t_key, tw in self.table_widgets.items():
            if t_key not in t_vals:
                continue
            grid = t_vals[t_key]
            for ri in range(min(tw.rowCount(), len(grid))):
                for ci in range(min(tw.columnCount(), len(grid[ri]))):
                    tw.setItem(ri, ci, QTableWidgetItem(str(grid[ri][ci])))

    def _sync_profile_from_values(self, f_vals: Dict[str, Any]) -> None:
        """Auto-learn vessel particulars, position, and contacts typed on any form."""
        changed = False
        sync_keys = {
            "vessel_name", "imo_no", "flag", "call_sign", "port_of_registry", "gt", "nt",
            "master_name", "chief_officer_name", "chief_engineer_name",
            "default_port", "default_voyage", "default_cargo", "default_position",
            "default_to", "default_cc",
        }
        for fld in self.current_fields:
            af = fld.autofill_key
            if af not in sync_keys:
                continue
            raw_val = str(f_vals.get(fld.key, "") or "").strip()
            if not raw_val or "____" in raw_val:
                continue
            if af == "vessel_name":
                cleaned = re.sub(r"^(?:M/[VT]|M\.[VT]\.|M[VT])\.?\s+", "", raw_val, flags=re.IGNORECASE).strip()
                if cleaned and cleaned != self.profile.get("vessel_name", ""):
                    self.profile["vessel_name"] = cleaned
                    changed = True
            elif af == "default_position":
                if raw_val.lower() in ("on", "at position", "position"):
                    continue
                cleaned_pos = re.sub(r"^at\s+position\s+", "", raw_val, flags=re.IGNORECASE)
                cleaned_pos = re.sub(r"\s+on$", "", cleaned_pos, flags=re.IGNORECASE).strip()
                if cleaned_pos and cleaned_pos != self.profile.get("default_position", ""):
                    self.profile["default_position"] = cleaned_pos
                    changed = True
            else:
                if raw_val != self.profile.get(af, ""):
                    self.profile[af] = raw_val
                    changed = True
        if changed:
            self._sync_quick_bar_from_profile()
            self._update_vessel_banner()

    def _apply_ship_profile_to_current(self, quiet: bool = False) -> None:
        prev_guard = self._sync_guard
        self._sync_guard = True
        filled = 0
        try:
            for fld in self.current_fields:
                if not fld.autofill_key:
                    continue
                if fld.autofill_key == "auto_ref_no":
                    p_val = preview_next_ref_no(self.profile, self.current_form.code if self.current_form else "1.01")
                else:
                    p_val = str(self.profile.get(fld.autofill_key, "") or "").strip()
                if not p_val:
                    continue
                if fld.key in self.field_widgets:
                    kind, w = self.field_widgets[fld.key]
                    if kind == "text":
                        w.setText(p_val)
                        filled += 1
                    elif kind == "combo" and fld.autofill_key == "default_position":
                        if "anchor" in fld.label.lower() or "port limit" in fld.label.lower():
                            val_out = p_val if p_val.lower().startswith("at position") else f"at position {p_val}"
                            if not val_out.lower().endswith(" on"):
                                val_out = f"{val_out} on"
                            w.setCurrentText(val_out)
                        else:
                            w.setCurrentText(p_val)
                        filled += 1
            cp_date = str(self.profile.get("default_cp_date", "") or "").strip()
            if cp_date:
                for fld in self.current_fields:
                    if "charter party date" in fld.label.lower() and fld.key in self.field_widgets:
                        kind, w = self.field_widgets[fld.key]
                        if kind == "combo":
                            w.setCurrentText(f"Charter Party dated {cp_date}")
                            filled += 1
        finally:
            self._sync_guard = prev_guard

        if not quiet:
            self.status.showMessage(f"Auto-filled {filled} ship, position & contact field(s) from saved profile.")

    def _auto_fill_all_dates_and_times(self, quiet: bool = False, force_all: bool = False) -> None:
        """Full Auto Mode: populate Date (dd/MMM/yy) and Time (HH:MM) using Ship TZ Offset + true UTC."""
        tz_str = self._get_ship_tz()
        now_lt, now_utc = now_ship_lt_and_utc(tz_str)
        today_lt = fmt_dd_mmm_yy(now_lt)
        today_utc = fmt_dd_mmm_yy(now_utc)
        time_lt = now_lt.strftime("%H:%M")
        time_utc = now_utc.strftime("%H:%M")

        skip_ref_words = ("prior", "moa", "damage report", "demanded", "voyage instructions")
        filled_dates = 0
        filled_times = 0
        prev_guard = self._sync_guard
        self._sync_guard = True
        try:
            for fld in self.current_fields:
                if fld.key not in self.field_widgets:
                    continue
                lbl_low = fld.label.lower()
                if not force_all and any(w in lbl_low for w in skip_ref_words):
                    continue
                is_utc = "utc" in lbl_low
                kind, w = self.field_widgets[fld.key]
                if kind == "date":
                    w.set_value(today_utc if is_utc else today_lt, emit=False)
                    filled_dates += 1
                elif kind == "time":
                    w.set_value(time_utc if is_utc else time_lt, emit=False)
                    filled_times += 1
        finally:
            self._sync_guard = prev_guard

        if not quiet:
            self.status.showMessage(
                f"Auto-filled {filled_dates} date(s) & {filled_times} time(s) — {today_lt} {time_lt} LT ({tz_str}) / {today_utc} {time_utc} UTC."
            )

    def _set_header_date_today(self, quiet: bool = False) -> None:
        now_lt, _ = now_ship_lt_and_utc(self._get_ship_tz())
        today_lt = fmt_dd_mmm_yy(now_lt)
        for fld in self.current_fields:
            if fld.section == "Header Details" and fld.kind == "date" and fld.label.upper() == "DATE":
                kind, w = self.field_widgets[fld.key]
                if kind == "date":
                    w.set_value(today_lt, emit=False)
        if not quiet:
            self.status.showMessage(f"Header DATE set to today ({today_lt}).")

    def _clear_current_form(self) -> None:
        self._sync_guard = True
        self._calc_guard = True
        try:
            for key, (kind, w) in self.field_widgets.items():
                if kind == "date":
                    w.set_value("", emit=False)
                elif kind == "time":
                    w.set_value("", emit=False)
                elif kind == "combo":
                    w.setCurrentIndex(0)
                elif kind == "checkbox":
                    w.setChecked(False)
                else:
                    w.setText("")
            for dt in self.current_tables:
                tw = self.table_widgets.get(dt["key"])
                if tw is not None:
                    for ri, r_vals in enumerate(dt["rows"]):
                        for ci, val in enumerate(r_vals):
                            tw.setItem(ri, ci, QTableWidgetItem(val))
        finally:
            self._sync_guard = False
            self._calc_guard = False
        if self.current_form is not None:
            self.workspace.get("forms_data", {}).pop(self.current_form.code, None)
            save_workspace(self.workspace)
        self.status.showMessage("Form fields cleared.")

    def _open_profile_dialog(self) -> None:
        self._on_quick_bar_edited()
        dlg = ShipProfileDialog(self.profile, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.restored_backup:
                self.profile = load_profile()
                self.workspace = load_workspace()
                self.engine.reload_custom_forms()
                self._sync_quick_bar_from_profile()
                self._update_vessel_banner()
                self._populate_tree()
                self._refresh_drafts_table()
                self.ai_panel.sync_mode_from_profile()
                self._restore_last_session()
                self.status.showMessage("Restored Ship Data Backup successfully.")
                return
            self.profile = dlg.get_profile()
            save_profile(self.profile)
            self._sync_quick_bar_from_profile()
            self._update_vessel_banner()
            self._apply_ship_profile_to_current(quiet=False)
            self._save_workspace(manual=False)

    def _on_tab_changed(self, idx: int) -> None:
        self.workspace["last_tab_index"] = idx
        if idx == 1 and self.current_form is not None:
            self._commit_active_editors()
            f_vals, t_vals = self._collect_values()
            txt = self.engine.render_plain_preview(self.current_form.code, f_vals, t_vals)
            self.txt_preview.setPlainText(txt)
        elif idx == 2:
            self._refresh_drafts_table()

    # ==========================================================
    # EXPORT (WORD / PDF / BOTH / FULL MASTER)
    # ==========================================================
    def _default_export_name(self, ext: str) -> str:
        assert self.current_form is not None
        code = self.current_form.code.replace(".", "_")
        short_title = "".join(c if c.isalnum() or c in " -_" else "" for c in self.current_form.title_en)[:36].strip().replace(" ", "_")
        now_lt, _ = now_ship_lt_and_utc(self._get_ship_tz())
        date_tag = now_lt.strftime("%d%b%y")
        base_dir = self.profile.get("last_export_dir", "") or os.path.expanduser("~/Documents")
        if not os.path.isdir(base_dir):
            base_dir = os.path.expanduser("~")
        return os.path.join(base_dir, f"Form_{code}_{short_title}_{date_tag}.{ext}")

    def _maybe_bump_ref_counter(self, f_vals: Dict[str, Any]) -> None:
        expected = preview_next_ref_no(self.profile, self.current_form.code if self.current_form else "1.01")
        for fld in self.current_fields:
            if fld.autofill_key == "auto_ref_no" and str(f_vals.get(fld.key, "")).strip() == expected:
                increment_ref_counter(self.profile)
                break

    def _export_current_docx(self) -> None:
        if not self.current_form:
            return
        self._save_workspace(manual=False)
        suggested = self._default_export_name("docx")
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Form to Microsoft Word (.docx)", suggested, "Word Document (*.docx)"
        )
        if not out_path:
            return
        if not out_path.lower().endswith(".docx"):
            out_path += ".docx"
        try:
            f_vals, t_vals = self._collect_values()
            self.engine.export_docx(
                self.current_form.code,
                out_path,
                f_vals,
                t_vals,
                clean_print_mode=bool(self.profile.get("export_clean_text", True)),
                stamp_image_path=str(self.profile.get("stamp_image_path", "") or ""),
            )
            self._maybe_bump_ref_counter(f_vals)
            self.profile["last_export_dir"] = os.path.dirname(out_path)
            save_profile(self.profile)
            self.status.showMessage(f"Exported Word document: {out_path}")
            if self.profile.get("auto_open_exported", True):
                open_file_default(out_path)
            else:
                QMessageBox.information(self, "Export Complete", f"Saved Word document:\n{out_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to export DOCX:\n{exc}")

    def _export_current_pdf(self) -> None:
        if not self.current_form:
            return
        self._save_workspace(manual=False)
        suggested = self._default_export_name("pdf")
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Form to PDF (.pdf)", suggested, "PDF Document (*.pdf)"
        )
        if not out_path:
            return
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        tmp_docx = None
        try:
            f_vals, t_vals = self._collect_values()
            stamp = str(self.profile.get("stamp_image_path", "") or "")
            fd, tmp_docx = tempfile.mkstemp(suffix=".docx")
            os.close(fd)
            self.engine.export_docx(
                self.current_form.code,
                tmp_docx,
                f_vals,
                t_vals,
                clean_print_mode=True,
                stamp_image_path=stamp,
            )
            export_pdf(tmp_docx, out_path, prefer_word=True, stamp_image_path=stamp)
            self._maybe_bump_ref_counter(f_vals)
            self.profile["last_export_dir"] = os.path.dirname(out_path)
            save_profile(self.profile)
            self.status.showMessage(f"Exported PDF document: {out_path}")
            if self.profile.get("auto_open_exported", True):
                open_file_default(out_path)
            else:
                QMessageBox.information(self, "Export Complete", f"Saved PDF document:\n{out_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to export PDF:\n{exc}")
        finally:
            if tmp_docx and os.path.exists(tmp_docx):
                try:
                    os.remove(tmp_docx)
                except Exception:
                    pass

    def _export_current_both(self) -> None:
        """1-Click Export: creates both .docx and .pdf side-by-side in the chosen folder."""
        if not self.current_form:
            return
        self._save_workspace(manual=False)
        suggested = self._default_export_name("docx")
        docx_path, _ = QFileDialog.getSaveFileName(
            self, "Export Both Word (.docx) & PDF (.pdf)", suggested, "Word Document (*.docx)"
        )
        if not docx_path:
            return
        if not docx_path.lower().endswith(".docx"):
            docx_path += ".docx"
        pdf_path = os.path.splitext(docx_path)[0] + ".pdf"
        try:
            f_vals, t_vals = self._collect_values()
            stamp = str(self.profile.get("stamp_image_path", "") or "")
            self.engine.export_docx(
                self.current_form.code,
                docx_path,
                f_vals,
                t_vals,
                clean_print_mode=bool(self.profile.get("export_clean_text", True)),
                stamp_image_path=stamp,
            )
            export_pdf(docx_path, pdf_path, prefer_word=True, stamp_image_path=stamp)
            self._maybe_bump_ref_counter(f_vals)
            self.profile["last_export_dir"] = os.path.dirname(docx_path)
            save_profile(self.profile)
            self.status.showMessage(f"Exported BOTH: {os.path.basename(docx_path)} & {os.path.basename(pdf_path)}")
            if self.profile.get("auto_open_exported", True):
                open_file_default(pdf_path)
            else:
                QMessageBox.information(self, "Export Complete", f"Saved both files:\n• {docx_path}\n• {pdf_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to export Word + PDF:\n{exc}")

    # ==========================================================
    # CUSTOM LOP FORMS (ADD / IMPORT / EDIT / DELETE)
    # ==========================================================
    def _open_ai_assistant_tab(self, initial_prompt: str = "") -> None:
        self._save_workspace(manual=False)
        self.tabs.setCurrentWidget(self.ai_panel)
        if initial_prompt.strip():
            self.ai_panel.submit_prompt(initial_prompt.strip())

    def _on_ai_settings_changed(self, new_ai_cfg: Dict[str, Any]) -> None:
        self.profile["ai_settings"] = dict(new_ai_cfg)
        save_profile(self.profile)
        self.status.showMessage(f"AI Assistant settings saved (mode: {new_ai_cfg.get('mode', 'auto')}).")

    def _on_ai_open_existing(self, code: str) -> None:
        if code in self.engine._forms_by_code:
            self.le_search.clear()
            self._select_form_by_code(code, block_signals=True)
            self._load_form(code, stash_previous=False)
            self.tabs.setCurrentIndex(0)
            self.status.showMessage(f"Opened existing Form {code} from AI Assistant.")

    def _on_ai_form_synced(self, spec: Dict[str, Any]) -> None:
        try:
            fs = self.engine.add_or_update_custom_form(spec)
            self.le_search.clear()
            self._populate_tree()
            self._update_vessel_banner()
            self._select_form_by_code(fs.code, block_signals=True)
            self._load_form(fs.code, stash_previous=False)
            self._save_workspace(manual=False)
            self.tabs.setCurrentIndex(0)
            self.dataChanged.emit()
            self.status.showMessage(
                f"AI-drafted Form {fs.code} ({fs.title_en}) synced into Group {fs.group_num} in Full Auto Mode!"
            )
        except Exception as exc:
            QMessageBox.critical(self, "AI Form Sync Error", f"Could not sync AI-drafted form:\n{exc}")

    def _open_imo_update_dialog(self) -> None:
        self._save_workspace(manual=False)
        cur_code = self.current_form.code if self.current_form else "1.01"
        dlg = ImoRulesUpdateDialog(self.engine, parent=self)
        dlg.exec()
        if dlg.did_modify:
            self._populate_tree()
            self._update_vessel_banner()
            target_code = dlg.newly_added_code or cur_code
            if target_code not in self.engine._forms_by_code:
                target_code = "1.01"
            self._select_form_by_code(target_code, block_signals=True)
            self._load_form(target_code, stash_previous=False)
            self._save_workspace(manual=False)
            self.dataChanged.emit()
            self.status.showMessage(f"IMO Rules synced — reloaded Form {target_code}.")

    def _open_auto_generate_dialog(self, initial_query: str = "") -> None:
        self._save_workspace(manual=False)
        dlg = AutoGenerateFormDialog(self.engine, initial_query=initial_query, profile=self.profile, studio_settings_provider=self._studio_settings_provider, kb=self._kb, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.open_existing_code and dlg.open_existing_code in self.engine._forms_by_code:
            self.le_search.clear()
            self._select_form_by_code(dlg.open_existing_code, block_signals=True)
            self._load_form(dlg.open_existing_code, stash_previous=False)
            self.tabs.setCurrentIndex(0)
            self.status.showMessage(f"Opened existing Form {dlg.open_existing_code}.")
            return
        if dlg.generated_spec:
            try:
                fs = self.engine.add_or_update_custom_form(dlg.generated_spec)
                self.le_search.clear()
                self._populate_tree()
                self._update_vessel_banner()
                self._select_form_by_code(fs.code, block_signals=True)
                self._load_form(fs.code, stash_previous=False)
                self._save_workspace(manual=False)
                self.tabs.setCurrentIndex(0)
                self.dataChanged.emit()
                self.status.showMessage(
                    f"Auto-generated & synced Form {fs.code} ({fs.title_en}) in Full Auto Mode."
                )
            except Exception as exc:
                QMessageBox.critical(self, "Auto-Generate Error", f"Could not generate form:\n{exc}")

    def _open_add_custom_form_dialog(self) -> None:
        self._save_workspace(manual=False)
        dlg = CustomFormDialog(
            self.engine,
            existing_meta=None,
            known_vessel=str(self.profile.get("vessel_name", "") or ""),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dlg.get_spec()
        if not spec:
            return
        try:
            fs = self.engine.add_or_update_custom_form(spec)
            self._populate_tree()
            self._update_vessel_banner()
            self._select_form_by_code(fs.code, block_signals=True)
            self._load_form(fs.code, stash_previous=False)
            self._save_workspace(manual=False)
            self.tabs.setCurrentIndex(0)
            self.dataChanged.emit()
            self.status.showMessage(
                f"Added & synced custom Form {fs.code} ({fs.title_en}) into Group {fs.group_num} in Full Auto Mode."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Add Custom Form Error", f"Failed to add custom form:\n{exc}")

    def _edit_current_custom_form(self) -> None:
        if not self.current_form or not self.current_form.is_custom:
            return
        old_code = self.current_form.code
        dlg = CustomFormDialog(
            self.engine,
            existing_meta=self.current_form.custom_meta,
            known_vessel=str(self.profile.get("vessel_name", "") or ""),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dlg.get_spec()
        if not spec:
            return
        try:
            fs = self.engine.add_or_update_custom_form(spec, old_code=old_code)
            self.workspace.get("forms_data", {}).pop(old_code, None)
            self.workspace.get("forms_data", {}).pop(fs.code, None)
            self._populate_tree()
            self._update_vessel_banner()
            self._select_form_by_code(fs.code, block_signals=True)
            self._load_form(fs.code, stash_previous=False)
            self._save_workspace(manual=False)
            self.dataChanged.emit()
            self.status.showMessage(f"Updated & re-synced custom Form {fs.code}.")
        except Exception as exc:
            QMessageBox.critical(self, "Edit Custom Form Error", f"Failed to update custom form:\n{exc}")

    def _delete_current_custom_form(self) -> None:
        if not self.current_form or not self.current_form.is_custom:
            return
        code = self.current_form.code
        title = self.current_form.title_en
        ans = QMessageBox.question(
            self,
            "Delete Custom Form",
            f"Permanently delete custom Form {code} ({title}) from the software?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self.engine.remove_custom_form(code)
            self.workspace.get("forms_data", {}).pop(code, None)
            self._populate_tree()
            self._update_vessel_banner()
            self._select_form_by_code("1.01", block_signals=True)
            self._load_form("1.01", stash_previous=False)
            self._save_workspace(manual=False)
            self.dataChanged.emit()
            self.status.showMessage(f"Deleted custom Form {code}.")
        except Exception as exc:
            QMessageBox.critical(self, "Delete Error", f"Could not delete custom form:\n{exc}")

    def _export_full_master(self) -> None:
        base_dir = self.profile.get("last_export_dir", "") or os.path.expanduser("~/Documents")
        total_n = len(self.engine.forms)
        suggested = os.path.join(base_dir, f"Maritime_LOP_Blank_Forms_{total_n}_Master.docx")
        out_path, _ = QFileDialog.getSaveFileName(
            self, f"Save Complete {total_n}-Form Master Blank Library (.docx)", suggested, "Word Document (*.docx)"
        )
        if not out_path:
            return
        try:
            self.engine.export_full_master_with_custom(out_path)
            self.status.showMessage(f"Saved complete {total_n}-form master DOCX: {out_path}")
            if self.profile.get("auto_open_exported", True):
                open_file_default(out_path)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Could not save master file:\n{exc}")

    # ==========================================================
    # SAVED DRAFTS & WINDOW GEOMETRY
    # ==========================================================
    def _save_current_draft(self) -> None:
        if not self.current_form:
            return
        self._save_workspace(manual=False)
        f_vals, t_vals = self._collect_values()
        voy = self.profile.get("default_voyage", "")
        port = self.profile.get("default_port", "")
        for fld in self.current_fields:
            if "voyage" in fld.label.lower() and f_vals.get(fld.key):
                voy = str(f_vals[fld.key])
            if "port" in fld.label.lower() and f_vals.get(fld.key):
                port = str(f_vals[fld.key])

        path = save_draft(
            form_code=self.current_form.code,
            form_title=self.current_form.title_en,
            values={"fields": f_vals, "tables": t_vals},
            voyage=voy,
            port=port,
            existing_path=self.active_draft_path,
        )
        self.active_draft_path = path
        self._refresh_drafts_table()
        self.status.showMessage(f"Draft saved for Form {self.current_form.code}.")

    def _refresh_drafts_table(self) -> None:
        self._drafts_cache = list_drafts()
        self.tbl_drafts.setRowCount(len(self._drafts_cache))
        for ri, d in enumerate(self._drafts_cache):
            self.tbl_drafts.setItem(ri, 0, QTableWidgetItem(str(d.get("form_code", ""))))
            self.tbl_drafts.setItem(ri, 1, QTableWidgetItem(str(d.get("form_title", ""))))
            self.tbl_drafts.setItem(ri, 2, QTableWidgetItem(str(d.get("voyage", ""))))
            self.tbl_drafts.setItem(ri, 3, QTableWidgetItem(str(d.get("port", ""))))
            self.tbl_drafts.setItem(ri, 4, QTableWidgetItem(str(d.get("saved_at", ""))))

    def _load_selected_draft(self) -> None:
        row = self.tbl_drafts.currentRow()
        if row < 0 or row >= len(self._drafts_cache):
            return
        d = self._drafts_cache[row]
        code = d.get("form_code")
        if code and code in self.engine._forms_by_code:
            self._select_form_by_code(code, block_signals=True)
            self._load_form(code, preset_values=d.get("values", {}), stash_previous=True)
            self.active_draft_path = d.get("_filepath", "")
            self.tabs.setCurrentIndex(0)
            self._save_workspace(manual=False)
            self.status.showMessage(f"Loaded saved draft for Form {code}.")

    def _delete_selected_draft(self) -> None:
        row = self.tbl_drafts.currentRow()
        if row < 0 or row >= len(self._drafts_cache):
            return
        d = self._drafts_cache[row]
        ans = QMessageBox.question(
            self,
            "Delete Draft",
            f"Delete saved draft for Form {d.get('form_code')} ({d.get('saved_at')})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            delete_draft(d.get("_filepath", ""))
            self._refresh_drafts_table()

    def _restore_geometry(self) -> None:
        g = self.profile.get("window_geometry", {})
        w = int(g.get("width", 1340))
        h = int(g.get("height", 860))
        x = int(g.get("x", 60))
        y = int(g.get("y", 30))
        self.resize(max(1020, w), max(660, h))
        self.move(max(0, x), max(0, y))
        if g.get("maximized", False):
            if not getattr(self, "_embedded_mode", False):
                self.showMaximized()

    def flush_save_on_exit(self) -> bool:
        try:
            if hasattr(self, 'save_workspace'):
                self.save_workspace()
        except Exception:
            pass
        return True

    def closeEvent(self, event) -> None:
        rect = self.normalGeometry() if self.isMaximized() else self.geometry()
        self.profile["window_geometry"] = {
            "width": rect.width(),
            "height": rect.height(),
            "x": rect.x(),
            "y": rect.y(),
            "maximized": self.isMaximized(),
        }
        self._save_workspace(manual=False)
        super().closeEvent(event)
