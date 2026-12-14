import os
import sys
import datetime
import json
import shutil
import subprocess

from PySide6.QtCore import (
    Qt,
    QAbstractTableModel,
    QModelIndex,
    QThread,
    QTimer,
    Signal,
    QPoint,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QBrush,
    QPen,
    QPainter,
    QPolygon,
    QKeySequence,
    QAction,
    QPixmap,
    QIcon,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QScrollArea,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QStyledItemDelegate,
    QComboBox,
    QLineEdit,
    QLabel,
    QPushButton,
    QCheckBox,
    QFileDialog,
    QMessageBox,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QRadioButton,
    QButtonGroup,
    QProgressDialog,
    QFrame,
    QAbstractItemView,
    QStatusBar,
    QSizePolicy,
    QPlainTextEdit,
)
from openpyxl.utils import get_column_letter

from workbook_manager import WorkbookManager, TEMPLATE_FILENAME, SIDEBAR_GROUPS
from pdf_importer import extract_invoice_items_from_pdf, match_pdf_items_to_workbook
from formula_engine import translate_excel_formula

APP_TITLE = "MV QUEEN BAY — Portage Bill Studio v6.8"
DEFAULT_WORK_DIR = os.path.join(os.path.expanduser("~"), "Documents", "MV_Queen_Bay_Portage_Bill")
DEFAULT_EXPORT_DIR = os.path.join(DEFAULT_WORK_DIR, "Exports")


def resource_path(relative_path: str) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    meipass = getattr(sys, "_MEIPASS", "")
    candidates = []
    if meipass:
        candidates.append(os.path.join(meipass, "portage_bill_studio", relative_path))
        candidates.append(os.path.join(meipass, relative_path))
    candidates.append(os.path.join(here, relative_path))
    candidates.append(os.path.join(os.path.dirname(here), relative_path))
    for c in candidates:
        if os.path.exists(c):
            return c
    return candidates[0]


def open_os_path(path: str):
    if sys.platform.startswith("win"):
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])


def make_dot_icon(hex_color: str) -> QIcon:
    pix = QPixmap(10, 10)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QBrush(QColor(hex_color or "#64748B")))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, 8, 8)
    p.end()
    return QIcon(pix)


def make_toolbar_icon(kind: str, color: str = "#FFFFFF") -> QIcon:
    """Draw crisp 16x16 vector toolbar icons with QPainter."""
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)

    if kind == "open":
        p.drawRoundedRect(2, 4, 12, 9, 1.5, 1.5)
        p.drawLine(2, 6, 7, 6)
        p.drawLine(2, 4, 5, 2)
        p.drawLine(5, 2, 8, 4)
    elif kind == "save":
        p.drawRoundedRect(2, 2, 12, 12, 1.5, 1.5)
        p.drawRect(5, 2, 6, 4)
        p.drawRect(5, 9, 6, 5)
    elif kind == "excel":
        p.drawRoundedRect(2, 2, 12, 12, 1.5, 1.5)
        p.drawLine(2, 6, 14, 6)
        p.drawLine(2, 10, 14, 10)
        p.drawLine(7, 2, 7, 14)
    elif kind == "pdf":
        p.drawRoundedRect(3, 1, 10, 14, 1.5, 1.5)
        p.drawLine(5, 6, 11, 6)
        p.drawLine(5, 9, 11, 9)
        p.drawLine(5, 12, 9, 12)
    elif kind == "fit":
        p.drawLine(2, 8, 14, 8)
        p.drawLine(2, 8, 5, 5)
        p.drawLine(2, 8, 5, 11)
        p.drawLine(14, 8, 11, 5)
        p.drawLine(14, 8, 11, 11)
    elif kind == "kpi":
        p.drawLine(3, 13, 3, 9)
        p.drawLine(8, 13, 8, 5)
        p.drawLine(13, 13, 13, 3)
    elif kind == "trash":
        p.drawLine(2, 4, 14, 4)
        p.drawLine(6, 2, 10, 2)
        p.drawRoundedRect(4, 4, 8, 10, 1.2, 1.2)
        p.drawLine(6.6, 7, 6.6, 11.5)
        p.drawLine(9.5, 7, 9.5, 11.5)
    p.end()
    return QIcon(pix)


FLUENT_APP_QSS = """
QMainWindow, QDialog { background-color: #F8FAFC; }
QScrollBar:vertical {
    background: #F1F5F9; width: 9px; margin: 0px; border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #CBD5E1; min-height: 28px; border-radius: 4px; margin: 1px;
}
QScrollBar::handle:vertical:hover { background: #94A3B8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar:horizontal {
    background: #F1F5F9; height: 9px; margin: 0px; border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #CBD5E1; min-width: 28px; border-radius: 4px; margin: 1px;
}
QScrollBar::handle:horizontal:hover { background: #94A3B8; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
QToolTip {
    background-color: #0F172A; color: #F8FAFC; border: 1px solid #334155;
    border-radius: 4px; padding: 5px 8px; font-size: 8.5pt;
}
"""


# =============================================================================
# BACKGROUND WORKERS (NON-BLOCKING SAVE & EXPORT — ZERO UI FREEZE!)
# =============================================================================
class BackgroundTaskWorker(QThread):
    finished_ok = Signal(object, object)
    failed = Signal(str)

    def __init__(self, task_fn):
        super().__init__()
        self.task_fn = task_fn

    def run(self):
        try:
            res = self.task_fn()
            if isinstance(res, tuple):
                self.finished_ok.emit(res[0], res[1])
            else:
                self.finished_ok.emit(str(res), "")
        except Exception as e:
            self.failed.emit(str(e))


# =============================================================================
# ULTRA-FAST CACHED QT TABLE MODEL (60 FPS SCROLLING + INSTANT EDIT)
# =============================================================================
class ExcelSheetModel(QAbstractTableModel):
    cell_edited = Signal(str, int, int)

    def __init__(self, manager: WorkbookManager, sheet_name: str, highlight_fn):
        super().__init__()
        self.mgr = manager
        self.sheet_name = sheet_name
        self.meta = manager.get_sheet_meta(sheet_name)
        self.highlight_fn = highlight_fn
        self.zoom_scale = 1.0
        self._font_cache = {}
        self._brush_cache = {}
        self._display_cache = {}
        self._needs_refresh = False

    def rowCount(self, parent=QModelIndex()):
        return self.meta.max_row

    def columnCount(self, parent=QModelIndex()):
        return self.meta.max_col

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return get_column_letter(section + 1) if orientation == Qt.Horizontal else str(section + 1)
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        r, c = index.row() + 1, index.column() + 1
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if (r, c) in self.meta.merged_slaves:
            return base
        if self.mgr.is_locked_formula(self.sheet_name, r, c):
            return base
        return base | Qt.ItemIsEditable

    def _get_brush(self, hex_color: str) -> QBrush:
        b = self._brush_cache.get(hex_color)
        if b is None:
            b = QBrush(QColor(hex_color))
            self._brush_cache[hex_color] = b
        return b

    def _get_font(self, fname: str, fsize: int, bold: bool, italic: bool) -> QFont:
        scaled = max(4.5, round(fsize * self.zoom_scale * 2.0) / 2.0)
        key = (fname, scaled, bold, italic)
        f = self._font_cache.get(key)
        if f is None:
            f = QFont(fname or "Segoe UI")
            f.setPointSizeF(scaled)
            f.setBold(bold)
            f.setItalic(italic)
            self._font_cache[key] = f
        return f

    def _get_cached_display(self, r: int, c: int) -> str:
        key = (r, c)
        val = self._display_cache.get(key)
        if val is None:
            val = self.mgr.get_display_value(self.sheet_name, r, c)
            self._display_cache[key] = val
        return val

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row() + 1, index.column() + 1
        st = self.meta.styles.get((r, c))

        if role == Qt.DisplayRole:
            if (r, c) in self.meta.merged_slaves:
                return ""
            return self._get_cached_display(r, c)

        if role == Qt.EditRole:
            return self.mgr.get_edit_value(self.sheet_name, r, c)

        if role == Qt.BackgroundRole:
            if st and st["bg"]:
                return self._get_brush(st["bg"])
            if self.highlight_fn():
                if self.mgr.is_formula(self.sheet_name, r, c):
                    return self._get_brush("#F8FAFC")  # Ultra-subtle crisp gray-white tint
                if (r, c) in self.meta.dropdowns:
                    return self._get_brush("#F0FDF4")
            return self._get_brush("#FFFFFF")

        if role == Qt.ForegroundRole:
            val_txt = self._get_cached_display(r, c)
            if val_txt in ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#CIRC!"):
                return self._get_brush("#DC2626")
            if st and st["fg"]:
                if st["fg"].upper() == "#FFFFFF" and (not st["bg"] or st["bg"].upper() == "#FFFFFF"):
                    return self._get_brush("#0F172A")
                return self._get_brush(st["fg"])
            return self._get_brush("#0F172A")

        if role == Qt.FontRole:
            if st:
                return self._get_font(st["fname"], st["fsize"], st["bold"], st["italic"])
            return self._get_font("Segoe UI", 9, False, False)

        if role == Qt.TextAlignmentRole:
            h_flag = Qt.AlignLeft
            v_flag = Qt.AlignVCenter
            if st and st["halign"]:
                ha = st["halign"].lower()
                if ha in ("center", "centercontinuous"):
                    h_flag = Qt.AlignHCenter
                elif ha == "right":
                    h_flag = Qt.AlignRight
            else:
                val = self.mgr.evaluator.get_value(self.sheet_name, r, c)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    h_flag = Qt.AlignRight
            if st and st["valign"]:
                va = st["valign"].lower()
                if va == "top":
                    v_flag = Qt.AlignTop
                elif va == "bottom":
                    v_flag = Qt.AlignBottom
            return int(h_flag | v_flag)

        if role == Qt.ToolTipRole:
            coord = f"{get_column_letter(c)}{r}"
            if self.mgr.is_editable_formula_cell(self.sheet_name, r, c):
                cur_expr = self.mgr.get_edit_value(self.sheet_name, r, c)
                return f"DAYS Editable Formula ({coord}): {cur_expr}\nDouble-click or use fx bar to enter an Excel formula (=...) or number"
            if self.mgr.is_locked_formula(self.sheet_name, r, c):
                return f"Locked Formula ({coord}): {self.mgr.get_formula(self.sheet_name, r, c)}"
            if (r, c) in self.meta.dropdowns:
                return f"Dropdown Input ({coord}) — Click or press Enter to select item"
            return f"Editable Input ({coord})"

        return None

    def setData(self, index: QModelIndex, value, role=Qt.EditRole):
        if not index.isValid() or role != Qt.EditRole:
            return False
        r, c = index.row() + 1, index.column() + 1
        if self.mgr.is_locked_formula(self.sheet_name, r, c):
            return False
        try:
            self.mgr.set_cell_input(self.sheet_name, r, c, str(value) if value is not None else "")
        except ValueError as ve:
            QMessageBox.warning(None, "Formula Protected", str(ve))
            return False
        except PermissionError:
            return False
        self._display_cache.clear()
        self.cell_edited.emit(self.sheet_name, r, c)
        return True

    def mark_dirty(self):
        self._display_cache.clear()
        self._needs_refresh = True

    def flush_refresh(self):
        self._display_cache.clear()
        self._needs_refresh = False
        if self.rowCount() > 0 and self.columnCount() > 0:
            tl = self.index(0, 0)
            br = self.index(self.rowCount() - 1, self.columnCount() - 1)
            self.dataChanged.emit(tl, br, [Qt.DisplayRole, Qt.ForegroundRole])


# =============================================================================
# CLEAN CELL DELEGATE (CRISP BORDERS + INSTANT EDITOR + DROPDOWN)
# =============================================================================
class ExcelCellDelegate(QStyledItemDelegate):
    def __init__(self, manager: WorkbookManager, sheet_name: str, highlight_fn, parent=None):
        super().__init__(parent)
        self.mgr = manager
        self.sheet_name = sheet_name
        self.meta = manager.get_sheet_meta(sheet_name)
        self.highlight_fn = highlight_fn

    def paint(self, painter: QPainter, option, index: QModelIndex):
        super().paint(painter, option, index)
        r, c = index.row() + 1, index.column() + 1
        rect = option.rect
        st = self.meta.styles.get((r, c))

        painter.save()
        if st and any(st["borders"]):
            b_left, b_right, b_top, b_bottom = st["borders"]
            painter.setPen(QPen(QColor("#94A3B8"), 1))
            if b_left:
                painter.drawLine(rect.topLeft(), rect.bottomLeft())
            if b_right:
                painter.drawLine(rect.topRight(), rect.bottomRight())
            if b_top:
                painter.drawLine(rect.topLeft(), rect.topRight())
            if b_bottom:
                painter.drawLine(rect.bottomLeft(), rect.bottomRight())

        if self.highlight_fn() and (r, c) not in self.meta.merged_slaves:
            if self.mgr.is_editable_formula_cell(self.sheet_name, r, c):
                tri = QPolygon([
                    rect.topLeft(),
                    QPoint(rect.left() + 5, rect.top()),
                    QPoint(rect.left(), rect.top() + 5),
                ])
                painter.setBrush(QBrush(QColor("#F59E0B")))
                painter.setPen(Qt.NoPen)
                painter.drawPolygon(tri)
            elif self.mgr.is_locked_formula(self.sheet_name, r, c):
                tri = QPolygon([
                    rect.topLeft(),
                    QPoint(rect.left() + 4, rect.top()),
                    QPoint(rect.left(), rect.top() + 4),
                ])
                painter.setBrush(QBrush(QColor("#3B82F6")))
                painter.setPen(Qt.NoPen)
                painter.drawPolygon(tri)
            elif (r, c) in self.meta.dropdowns:
                tri = QPolygon([
                    QPoint(rect.right() - 9, rect.center().y() - 2),
                    QPoint(rect.right() - 3, rect.center().y() - 2),
                    QPoint(rect.right() - 6, rect.center().y() + 2),
                ])
                painter.setBrush(QBrush(QColor("#16A34A")))
                painter.setPen(Qt.NoPen)
                painter.drawPolygon(tri)
        painter.restore()

    def createEditor(self, parent, option, index: QModelIndex):
        r, c = index.row() + 1, index.column() + 1
        if self.mgr.is_locked_formula(self.sheet_name, r, c):
            return None
        opts = self.mgr.get_dropdown_options(self.sheet_name, r, c)
        if opts is not None:
            cb = QComboBox(parent)
            cb.setEditable(False)
            cb.addItems(opts)
            cb.setStyleSheet("QComboBox { background: #FFFFFF; border: 2px solid #2563EB; font-size: 9.5pt; padding: 1px 4px; }")
            return cb
        ed = QLineEdit(parent)
        ed.setStyleSheet("QLineEdit { background: #FFFFFF; border: 2px solid #2563EB; padding: 1px 5px; font-size: 9.5pt; color: #0F172A; }")
        return ed

    def setEditorData(self, editor, index: QModelIndex):
        raw = index.data(Qt.EditRole) or ""
        if isinstance(editor, QComboBox):
            idx = editor.findText(str(raw), Qt.MatchFixedString)
            editor.setCurrentIndex(idx if idx >= 0 else 0)
            editor.showPopup()
        elif isinstance(editor, QLineEdit):
            editor.setText(str(raw))
            editor.selectAll()

    def setModelData(self, editor, model, index: QModelIndex):
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText(), Qt.EditRole)
        elif isinstance(editor, QLineEdit):
            model.setData(index, editor.text(), Qt.EditRole)


# =============================================================================
# SILKY-SMOOTH EXCEL TABLE VIEW (ENTER MOVES DOWN, SAFE COPY/PASTE/DELETE)
# =============================================================================
class ExcelSheetView(QTableView):
    status_notice = Signal(str)

    def __init__(self, manager: WorkbookManager, sheet_name: str, model: ExcelSheetModel, highlight_fn):
        super().__init__()
        self.mgr = manager
        self.sheet_name = sheet_name
        self.sheet_model = model
        self.meta = manager.get_sheet_meta(sheet_name)

        self.setModel(model)
        self.setItemDelegate(ExcelCellDelegate(manager, sheet_name, highlight_fn, self))
        self.setShowGrid(True)
        self.setWordWrap(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed
        )
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet(
            "QTableView { background: #FFFFFF; gridline-color: #E2E8F0; selection-background-color: #DBEAFE; selection-color: #0F172A; outline: none; }"
            "QTableView::item:focus { border: 2px solid #2563EB; }"
            "QHeaderView::section { background-color: #F1F5F9; color: #475569; font-weight: 600; font-size: 8.5pt; border: none; border-right: 1px solid #CBD5E1; border-bottom: 1px solid #CBD5E1; padding: 3px; }"
            "QTableCornerButton::section { background-color: #F1F5F9; border: none; border-right: 1px solid #CBD5E1; border-bottom: 1px solid #CBD5E1; }"
        )

        # Allow columns & rows to shrink cleanly down to 25%-30% zoom
        self.horizontalHeader().setMinimumSectionSize(12)
        self.verticalHeader().setMinimumSectionSize(10)

        for (r1, c1, rspan, cspan) in self.meta.merges:
            if rspan > 1 or cspan > 1:
                self.setSpan(r1 - 1, c1 - 1, rspan, cspan)

        self._applied_zoom = 1.0
        self._applying_zoom = False
        self.horizontalHeader().sectionResized.connect(self._on_col_resized)
        self.verticalHeader().sectionResized.connect(self._on_row_resized)
        self.apply_zoom(1.0)

    zoom_wheel_step = Signal(int)
    layout_resized = Signal(str, str, int, int)

    def _on_col_resized(self, logical_idx: int, _old_size: int, new_size: int):
        if self._applying_zoom or new_size <= 0 or self.isColumnHidden(logical_idx):
            return
        scale = max(0.25, self._applied_zoom)
        base_w = max(20, min(600, int(round(new_size / scale))))
        self.meta.col_widths[logical_idx + 1] = base_w
        self.layout_resized.emit(self.sheet_name, "col", logical_idx + 1, base_w)

    def _on_row_resized(self, logical_idx: int, _old_size: int, new_size: int):
        if self._applying_zoom or new_size <= 0 or self.isRowHidden(logical_idx):
            return
        scale = max(0.25, self._applied_zoom)
        base_h = max(14, min(300, int(round(new_size / scale))))
        self.meta.row_heights[logical_idx + 1] = base_h
        self.layout_resized.emit(self.sheet_name, "row", logical_idx + 1, base_h)

    def compute_fit_width_pct(self) -> int:
        total_base_w = sum(w for w in self.meta.col_widths.values() if w > 0)
        if total_base_w <= 0:
            return 100
        avail = max(300, self.viewport().width() - 18)
        pct = int(round((avail / total_base_w) * 100.0))
        return max(30, min(150, pct))

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = 10 if event.angleDelta().y() > 0 else -10
            self.zoom_wheel_step.emit(delta)
            event.accept()
            return
        super().wheelEvent(event)

    def apply_zoom(self, scale: float):
        scale = max(0.25, min(2.0, float(scale)))
        self._applied_zoom = scale
        self.sheet_model.zoom_scale = scale
        self.sheet_model._font_cache.clear()
        hdr_pt = max(6.0, round(8.5 * min(1.0, max(0.65, scale)) * 2.0) / 2.0)
        h_font = QFont("Segoe UI")
        h_font.setPointSizeF(hdr_pt)
        h_font.setBold(True)
        self.horizontalHeader().setFont(h_font)
        self.verticalHeader().setFont(h_font)

        self._applying_zoom = True
        self.setUpdatesEnabled(False)
        for c, w in self.meta.col_widths.items():
            if w == 0:
                self.setColumnHidden(c - 1, True)
            else:
                self.setColumnHidden(c - 1, False)
                self.setColumnWidth(c - 1, max(14, int(round(w * scale))))
        for r, h in self.meta.row_heights.items():
            if h == 0:
                self.setRowHidden(r - 1, True)
            else:
                self.setRowHidden(r - 1, False)
                self.setRowHeight(r - 1, max(10, int(round(h * scale))))
        self.setUpdatesEnabled(True)
        self._applying_zoom = False

        if self.sheet_model.rowCount() > 0 and self.sheet_model.columnCount() > 0:
            tl = self.sheet_model.index(0, 0)
            br = self.sheet_model.index(self.sheet_model.rowCount() - 1, self.sheet_model.columnCount() - 1)
            self.sheet_model.dataChanged.emit(tl, br, [Qt.FontRole])
        self.viewport().update()

    def closeEditor(self, editor, hint):
        super().closeEditor(editor, hint)
        # Smooth Excel behavior: pressing Enter commits & moves cleanly down 1 row
        if hint == QAbstractItemView.SubmitModelCache:
            cur = self.currentIndex()
            if cur.isValid() and cur.row() + 1 < self.sheet_model.rowCount():
                nxt = self.sheet_model.index(cur.row() + 1, cur.column())
                self.setCurrentIndex(nxt)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self._copy_selection()
            return
        if event.matches(QKeySequence.Paste):
            self._paste_selection()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.state() != QAbstractItemView.EditingState:
            cur = self.currentIndex()
            if cur.isValid() and cur.row() + 1 < self.sheet_model.rowCount():
                self.setCurrentIndex(self.sheet_model.index(cur.row() + 1, cur.column()))
            return
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.state() != QAbstractItemView.EditingState:
            indexes = self.selectedIndexes()
            if not indexes:
                return
            cleared = 0
            skipped = 0
            for idx in indexes:
                r, c = idx.row() + 1, idx.column() + 1
                if self.mgr.is_locked_formula(self.sheet_name, r, c) or (r, c) in self.meta.merged_slaves:
                    skipped += 1
                else:
                    self.mgr.set_cell_input(self.sheet_name, r, c, "")
                    cleared += 1
            if cleared > 0:
                self.sheet_model.mark_dirty()
                self.sheet_model.cell_edited.emit(self.sheet_name, indexes[0].row() + 1, indexes[0].column() + 1)
            if skipped > 0:
                self.status_notice.emit(f"Cleared {cleared} cell(s). Protected {skipped} locked formula cell(s).")
            return
        super().keyPressEvent(event)

    def _copy_selection(self):
        indexes = self.selectedIndexes()
        if not indexes:
            return
        rows = sorted({i.row() for i in indexes})
        cols = sorted({i.column() for i in indexes})
        lines = []
        for r in rows:
            row_vals = []
            for c in cols:
                rr, cc = r + 1, c + 1
                if self.mgr.is_editable_formula_cell(self.sheet_name, rr, cc):
                    row_vals.append(self.mgr.get_edit_value(self.sheet_name, rr, cc))
                else:
                    row_vals.append(self.mgr.get_display_value(self.sheet_name, rr, cc))
            lines.append("\t".join(row_vals))
        clip_text = "\n".join(lines)
        QApplication.clipboard().setText(clip_text)
        self._last_copy = (self.sheet_name, rows[0] + 1, cols[0] + 1, clip_text)
        self.status_notice.emit(f"Copied {len(rows)}x{len(cols)} cell(s).")

    def _paste_selection(self):
        cur = self.currentIndex()
        if not cur.isValid():
            return
        text = QApplication.clipboard().text()
        if not text:
            return
        src_origin = getattr(self, "_last_copy", None)
        use_formula_shift = (
            src_origin is not None
            and src_origin[0] == self.sheet_name
            and src_origin[3] == text
        )

        lines = text.splitlines()
        selected = self.selectedIndexes()
        pasted = 0
        skipped = 0

        # Smart Excel fill-down: if 1 single cell was copied and user selected multiple cells (e.g. G10:G30), fill all of them!
        if len(lines) == 1 and "\t" not in lines[0] and len(selected) > 1:
            raw_val = lines[0]
            for idx in selected:
                r, c = idx.row() + 1, idx.column() + 1
                if self.mgr.is_locked_formula(self.sheet_name, r, c) or (r, c) in self.meta.merged_slaves:
                    skipped += 1
                    continue
                val_to_set = raw_val
                if use_formula_shift and raw_val.strip().startswith("="):
                    val_to_set = translate_excel_formula(raw_val.strip(), r - src_origin[1], c - src_origin[2])
                try:
                    self.mgr.set_cell_input(self.sheet_name, r, c, val_to_set)
                    pasted += 1
                except Exception:
                    skipped += 1
            if pasted > 0:
                self.sheet_model.mark_dirty()
                self.sheet_model.cell_edited.emit(self.sheet_name, cur.row() + 1, cur.column() + 1)
            self.status_notice.emit(f"Filled {pasted} cell(s). Protected {skipped} locked formula cell(s).")
            return

        start_r, start_c = cur.row() + 1, cur.column() + 1
        for dr, line in enumerate(lines):
            for dc, cell_txt in enumerate(line.split("\t")):
                r, c = start_r + dr, start_c + dc
                if r > self.meta.max_row or c > self.meta.max_col:
                    continue
                if self.mgr.is_locked_formula(self.sheet_name, r, c) or (r, c) in self.meta.merged_slaves:
                    skipped += 1
                    continue
                val_to_set = cell_txt
                if use_formula_shift and cell_txt.strip().startswith("="):
                    val_to_set = translate_excel_formula(cell_txt.strip(), r - (src_origin[1] + dr), c - (src_origin[2] + dc))
                try:
                    self.mgr.set_cell_input(self.sheet_name, r, c, val_to_set)
                    pasted += 1
                except Exception:
                    skipped += 1
        if pasted > 0:
            self.sheet_model.mark_dirty()
            self.sheet_model.cell_edited.emit(self.sheet_name, start_r, start_c)
        self.status_notice.emit(f"Pasted {pasted} cell(s). Protected {skipped} locked formula cell(s).")


# =============================================================================
# EXPORT PDF DIALOG
# =============================================================================
# =============================================================================
# PREVIOUS MONTH DIALOG (OPEN ARCHIVED MONTH OR STEP DATE BACK 1 MONTH)
# =============================================================================
class PreviousMonthDialog(QDialog):
    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Previous Month — Open Archive or Step Back")
        self.resize(540, 420)
        self.action = None          # "open_file" | "step_date" | "browse"
        self.selected_path = None

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        cur_str = info["cur_dt"].strftime("%d %b %Y")
        prev_str = info["prev_dt"].strftime("%d %b %Y")
        prev_label = info["prev_dt"].strftime("%b %Y").upper()

        hdr = QLabel(f"Current Active Month:  <b>{cur_str}</b>   &rarr;   Previous Month:  <b>{prev_str} ({prev_label})</b>")
        hdr.setStyleSheet("background: #EFF6FF; color: #1E3A8A; border: 1px solid #BFDBFE; border-radius: 5px; padding: 8px 10px; font-size: 9pt;")
        lay.addWidget(hdr)

        lbl_hint = QLabel("Saved / Archived Excel workbooks in your Portage Bill folder (double-click to open):")
        lbl_hint.setStyleSheet("color: #334155; font-weight: 600; font-size: 8.5pt;")
        lay.addWidget(lbl_hint)

        self.list_w = QListWidget()
        self.list_w.setStyleSheet("QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 5px; padding: 4px; font-size: 9pt; }")

        for fn, fp, mtime in info["exact_matches"]:
            ts = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else ""
            it = QListWidgetItem(f"[MATCH {prev_label}]  {fn}   ({ts})")
            it.setData(Qt.UserRole, fp)
            it.setForeground(QBrush(QColor("#166534")))
            self.list_w.addItem(it)

        for fn, fp, mtime in info["other_files"]:
            ts = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else ""
            it = QListWidgetItem(f"{fn}   ({ts})")
            it.setData(Qt.UserRole, fp)
            self.list_w.addItem(it)

        if self.list_w.count() == 0:
            it = QListWidgetItem(f"(No archived file found for {prev_label} yet — use Step Date Back or Browse below)")
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(QBrush(QColor("#64748B")))
            self.list_w.addItem(it)
        else:
            self.list_w.setCurrentRow(0)

        self.list_w.itemDoubleClicked.connect(self._on_open_selected)
        lay.addWidget(self.list_w, 1)

        # Action buttons
        row1 = QHBoxLayout()
        btn_open = QPushButton("Open Selected File")
        btn_open.setEnabled(len(info["exact_matches"]) + len(info["other_files"]) > 0)
        btn_open.setStyleSheet("background: #2563EB; color: white; font-weight: 700; padding: 7px 14px; border-radius: 5px; border: none;")
        btn_open.clicked.connect(self._on_open_selected)
        row1.addWidget(btn_open)

        btn_step = QPushButton(f"Step Current Date Back to {prev_str}")
        btn_step.setStyleSheet("background: #D97706; color: white; font-weight: 700; padding: 7px 14px; border-radius: 5px; border: none;")
        btn_step.clicked.connect(self._on_step_date)
        row1.addWidget(btn_step)

        btn_browse = QPushButton("Browse .xlsx...")
        btn_browse.setStyleSheet("background: #F1F5F9; color: #1E293B; font-weight: 600; padding: 7px 12px; border-radius: 5px; border: 1px solid #CBD5E1;")
        btn_browse.clicked.connect(self._on_browse)
        row1.addWidget(btn_browse)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        row2.addWidget(btn_cancel)
        lay.addLayout(row2)

    def _on_open_selected(self):
        it = self.list_w.currentItem()
        if not it:
            return
        fp = it.data(Qt.UserRole)
        if not fp:
            return
        self.action = "open_file"
        self.selected_path = fp
        self.accept()

    def _on_step_date(self):
        self.action = "step_date"
        self.accept()

    def _on_browse(self):
        self.action = "browse"
        self.accept()




# =============================================================================
# NEXT MONTH DIALOG (OPEN EXISTING NEXT MONTH, SYNC OPENING ROB, OR FRESH ROLLOVER)
# =============================================================================
class NextMonthDialog(QDialog):
    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Next Month — Switch Safely Without Losing Data")
        self.resize(620, 460)
        self.action = None          # "open_existing" | "sync_opening" | "fresh_rollover"
        self.selected_path = None

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        cur_str = info["cur_dt"].strftime("%d %b %Y")
        nxt_str = info["next_dt"].strftime("%d %b %Y")
        nxt_label = info["next_dt"].strftime("%b %Y").upper()

        hdr = QLabel(
            f"Current Month: <b>{cur_str}</b>  &rarr;  Next Month: <b>{nxt_str} ({nxt_label})</b><br>"
            f"<span style='color:#166534;'><b>Existing {nxt_label} file(s) found!</b> "
            f"Choose <b>Open Existing</b> to keep all data you already entered for {nxt_label}.</span>"
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet("background: #F0FDF4; color: #14532D; border: 1px solid #86EFAC; border-radius: 6px; padding: 9px 10px; font-size: 9pt;")
        lay.addWidget(hdr)

        lbl_list = QLabel(f"Existing {nxt_label} workbook(s) in your Portage Bill folder (double-click to open safely):")
        lbl_list.setStyleSheet("color: #1E293B; font-weight: 700; font-size: 8.5pt;")
        lay.addWidget(lbl_list)

        self.list_w = QListWidget()
        self.list_w.setStyleSheet("QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 5px; padding: 4px; font-size: 9pt; }")

        for fn, fp, mtime in info["exact_matches"]:
            ts = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else ""
            up = fn.upper()
            if up.startswith("ARCHIVE_") or up.startswith("BACKUP_"):
                tag_lbl = f"[BACKUP {nxt_label}]"
                col = "#64748B"
            else:
                tag_lbl = f"[LIVE {nxt_label}]"
                col = "#166534"
            it = QListWidgetItem(f"{tag_lbl}  {fn}   (Saved: {ts})")
            it.setData(Qt.UserRole, fp)
            it.setForeground(QBrush(QColor(col)))
            self.list_w.addItem(it)

        if self.list_w.count() > 0:
            self.list_w.setCurrentRow(0)
        self.list_w.itemDoubleClicked.connect(self._on_open_existing)
        lay.addWidget(self.list_w, 1)

        # Action 1 (Recommended Default): Open Existing Next Month (100% Data Preserved!)
        btn_open = QPushButton(f"Open Selected {nxt_label} File (Keep ALL {nxt_label} Data — Recommended)")
        btn_open.setEnabled(self.list_w.count() > 0)
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setStyleSheet("background: #16A34A; color: white; font-weight: 700; padding: 9px 14px; border-radius: 5px; border: none; font-size: 9pt;")
        btn_open.clicked.connect(self._on_open_existing)
        lay.addWidget(btn_open)

        # Action 2: Sync Opening Balances Only (Preserve all DEC purchases, PDFs, payroll!)
        btn_sync = QPushButton(f"Sync Opening Balances from {info['cur_dt'].strftime('%b %Y').upper()} into {nxt_label} (Keep All {nxt_label} Inputs)")
        btn_sync.setEnabled(self.list_w.count() > 0)
        btn_sync.setCursor(Qt.PointingHandCursor)
        btn_sync.setToolTip("Updates ONLY Opening Stock / Cash ROB in the selected next-month file; keeps all next-month purchases & PDF inputs untouched.")
        btn_sync.setStyleSheet("background: #2563EB; color: white; font-weight: 700; padding: 8px 14px; border-radius: 5px; border: none; font-size: 8.5pt;")
        btn_sync.clicked.connect(self._on_sync_opening)
        lay.addWidget(btn_sync)

        # Action 3 (Secondary Warning): Create Fresh Rollover (Auto-backups old file first!)
        row_bot = QHBoxLayout()
        btn_reset = QPushButton(f"Overwrite & Create Blank {nxt_label} Rollover (Auto-Backup First)")
        btn_reset.setCursor(Qt.PointingHandCursor)
        btn_reset.setStyleSheet("background: #FEF2F2; color: #B91C1C; font-weight: 600; padding: 6px 12px; border-radius: 5px; border: 1px solid #FCA5A5; font-size: 8pt;")
        btn_reset.clicked.connect(self._on_fresh_rollover)
        row_bot.addWidget(btn_reset)
        row_bot.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        row_bot.addWidget(btn_cancel)
        lay.addLayout(row_bot)

    def _on_open_existing(self):
        it = self.list_w.currentItem()
        if not it:
            return
        fp = it.data(Qt.UserRole)
        if not fp:
            return
        self.action = "open_existing"
        self.selected_path = fp
        self.accept()

    def _on_sync_opening(self):
        it = self.list_w.currentItem()
        if not it:
            return
        fp = it.data(Qt.UserRole)
        if not fp:
            return
        self.action = "sync_opening"
        self.selected_path = fp
        self.accept()

    def _on_fresh_rollover(self):
        ans = QMessageBox.warning(
            self,
            "Confirm Overwrite Existing Month",
            "WARNING: Creating a fresh rollover will reset the target next-month file to blank monthly inputs!\n\n"
            "(A safety BACKUP copy of your existing file will be saved automatically first.)\n\n"
            "If you want to keep your entered data, click 'No' and choose 'Open Selected File' instead.\n\n"
            "Do you still want to create a blank fresh rollover?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.action = "fresh_rollover"
        self.accept()


# =============================================================================
# INPUT DATA FROM EXTERNAL EXCEL FILE DIALOG (100% FORMULA-PROTECTED)
# =============================================================================
class ImportExcelDataDialog(QDialog):
    def __init__(self, mgr: WorkbookManager, current_sheet: str, src_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Input Data from Excel File (Formulas Stay 100% Locked)")
        self.resize(580, 540)
        self.mgr = mgr
        self.current_sheet = current_sheet
        self.src_path = src_path
        self.src_sheets = []
        self.matched_pairs = []

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # Source file picker row
        r_file = QHBoxLayout()
        r_file.addWidget(QLabel("Source Excel:"))
        self.ed_src = QLineEdit(src_path)
        self.ed_src.setReadOnly(True)
        r_file.addWidget(self.ed_src, 1)
        b_br = QPushButton("Change File...")
        b_br.clicked.connect(self._on_browse)
        r_file.addWidget(b_br)
        lay.addLayout(r_file)

        # Mode selector: Auto-Match Multi-Sheet vs Single Sheet Mapping
        mode_row = QHBoxLayout()
        self.rb_auto = QRadioButton("Auto-Match Sheets (Import Multiple Matching Sheets)")
        self.rb_single = QRadioButton("Map 1 Source Sheet -> 1 Target Sheet")
        self.rb_auto.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.rb_auto)
        bg.addButton(self.rb_single)
        self.rb_auto.toggled.connect(self._toggle_mode)
        mode_row.addWidget(self.rb_auto)
        mode_row.addWidget(self.rb_single)
        lay.addLayout(mode_row)

        # Panel A: Auto-match checklist
        self.panel_auto = QFrame()
        pa_lay = QVBoxLayout(self.panel_auto)
        pa_lay.setContentsMargins(0, 0, 0, 0)
        pa_lay.setSpacing(6)

        pre_row = QHBoxLayout()
        for lbl, act in [("Select All Matched", "all"), ("Current Sheet Only", "current"), ("Clear", "none")]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, a=act: self._preset_auto(a))
            pre_row.addWidget(b)
        pre_row.addStretch()
        pa_lay.addLayout(pre_row)

        self.list_match = QListWidget()
        pa_lay.addWidget(self.list_match, 1)
        lay.addWidget(self.panel_auto, 1)

        # Panel B: Single-sheet custom mapping
        self.panel_single = QFrame()
        ps_lay = QVBoxLayout(self.panel_single)
        ps_lay.setContentsMargins(0, 6, 0, 6)
        ps_lay.setSpacing(8)
        ps_lay.addWidget(QLabel("Copy input data from this sheet in the source Excel file:"))
        self.cb_src_sheet = QComboBox()
        ps_lay.addWidget(self.cb_src_sheet)
        ps_lay.addWidget(QLabel("Into this sheet of the active MV QUEEN BAY workbook (non-formula cells only):"))
        self.cb_tgt_sheet = QComboBox()
        for sn in self.mgr.wb.sheetnames:
            self.cb_tgt_sheet.addItem(sn.strip(), sn)
        idx_cur = self.cb_tgt_sheet.findData(current_sheet)
        if idx_cur >= 0:
            self.cb_tgt_sheet.setCurrentIndex(idx_cur)
        ps_lay.addWidget(self.cb_tgt_sheet)
        ps_lay.addStretch()
        self.panel_single.setVisible(False)
        lay.addWidget(self.panel_single, 1)

        # Safety options
        opt_box = QFrame()
        opt_box.setStyleSheet("QFrame { background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 5px; padding: 6px; }")
        ob_lay = QVBoxLayout(opt_box)
        ob_lay.setSpacing(4)
        self.chk_non_empty = QCheckBox("Only import non-empty cells (keep existing inputs where source is blank)")
        self.chk_non_empty.setChecked(True)
        self.chk_calc_vals = QCheckBox("Read calculated values from source Excel (recommended)")
        self.chk_calc_vals.setChecked(True)
        chk_lock = QCheckBox("Strictly protect all formula cells (Formulas in active workbook will NEVER be overwritten)")
        chk_lock.setChecked(True)
        chk_lock.setEnabled(False)
        chk_lock.setStyleSheet("color: #166534; font-weight: 700;")
        ob_lay.addWidget(self.chk_non_empty)
        ob_lay.addWidget(self.chk_calc_vals)
        ob_lay.addWidget(chk_lock)
        lay.addWidget(opt_box)

        # Bottom OK / Cancel
        br = QHBoxLayout()
        br.addStretch()
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Import Data Now")
        b_ok.setStyleSheet("background: #0D9488; color: white; font-weight: 700; padding: 8px 18px; border-radius: 5px; border: none;")
        b_ok.clicked.connect(self.accept)
        br.addWidget(b_cancel)
        br.addWidget(b_ok)
        lay.addLayout(br)

        self._load_source_info(src_path)

    def _on_browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Source Excel File (.xlsx)", os.path.dirname(self.src_path), "Excel Files (*.xlsx)")
        if p:
            self.src_path = p
            self.ed_src.setText(p)
            self._load_source_info(p)

    def _load_source_info(self, path: str):
        try:
            self.src_sheets, self.matched_pairs = self.mgr.inspect_external_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "Read Error", f"Could not inspect source Excel file:\n{e}")
            self.src_sheets, self.matched_pairs = [], []

        self.list_match.clear()
        for src_sn, tgt_sn in self.matched_pairs:
            it = QListWidgetItem(f"{src_sn.strip()}   \u2192   {tgt_sn.strip()}")
            it.setData(Qt.UserRole, (src_sn, tgt_sn))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.list_match.addItem(it)

        self.cb_src_sheet.clear()
        for s in self.src_sheets:
            self.cb_src_sheet.addItem(s.strip(), s)

        # If no sheet names matched automatically, switch to Single Sheet Mapping mode automatically!
        if not self.matched_pairs and self.src_sheets:
            self.rb_single.setChecked(True)
            self._toggle_mode()

    def _toggle_mode(self):
        auto = self.rb_auto.isChecked()
        self.panel_auto.setVisible(auto)
        self.panel_single.setVisible(not auto)

    def _preset_auto(self, act: str):
        for i in range(self.list_match.count()):
            it = self.list_match.item(i)
            _, tgt_sn = it.data(Qt.UserRole)
            if act == "all":
                it.setCheckState(Qt.Checked)
            elif act == "none":
                it.setCheckState(Qt.Unchecked)
            elif act == "current":
                it.setCheckState(Qt.Checked if tgt_sn == self.current_sheet else Qt.Unchecked)

    def get_config(self):
        if self.rb_auto.isChecked():
            mappings = [
                self.list_match.item(i).data(Qt.UserRole)
                for i in range(self.list_match.count())
                if self.list_match.item(i).checkState() == Qt.Checked
            ]
        else:
            src_sn = self.cb_src_sheet.currentData()
            tgt_sn = self.cb_tgt_sheet.currentData()
            mappings = [(src_sn, tgt_sn)] if (src_sn and tgt_sn) else []
        return {
            "src_path": self.src_path,
            "mappings": mappings,
            "non_empty_only": self.chk_non_empty.isChecked(),
            "read_calculated_values": self.chk_calc_vals.isChecked(),
        }


# =============================================================================
# INPUT PROVISION & BOND STORE PURCHASES FROM SUPPLIER PDF INVOICE
# =============================================================================
class ImportPdfPurchaseDialog(QDialog):
    def __init__(self, mgr: WorkbookManager, pdf_path: str, default_mode: str = "auto", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Input PDF Invoice — Auto-Update Bond Store & Provision Stock")
        self.resize(1040, 650)
        self.mgr = mgr
        self.pdf_path = pdf_path
        self.bond_catalog = mgr.get_bond_catalog()
        self.prov_catalog = mgr.get_provision_catalog()
        self.raw_pdf_items = []
        self.invoice_total_usd = None
        self.extracted_total_usd = 0.0
        self._raw_preview_text = ""
        self._building_table = False

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # Row 1: PDF File selector + Target Routing Mode
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("PDF File:"))
        self.ed_pdf = QLineEdit(pdf_path)
        self.ed_pdf.setReadOnly(True)
        r1.addWidget(self.ed_pdf, 1)
        b_ch = QPushButton("Change PDF...")
        b_ch.clicked.connect(self._on_change_pdf)
        r1.addWidget(b_ch)

        r1.addWidget(QLabel("Target:"))
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("Auto (Bond Store + Provision)", "auto")
        self.cb_mode.addItem("Bond Store Summary Only", "bond")
        self.cb_mode.addItem("Provision Stock Only", "provision")
        idx_m = self.cb_mode.findData(default_mode)
        if idx_m >= 0:
            self.cb_mode.setCurrentIndex(idx_m)
        self.cb_mode.currentIndexChanged.connect(self._rematch_and_render)
        r1.addWidget(self.cb_mode)
        lay.addLayout(r1)

        # Row 2: Update Mode (Add vs Replace) + Discounts
        r2 = QHBoxLayout()
        self.rb_add = QRadioButton("Add to Existing Month Purchase (C\u1ed9ng d\u1ed3n mua th\u00eam)")
        self.rb_replace = QRadioButton("Replace Existing Purchase (Ghi \u0111\u00e8)")
        self.rb_add.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.rb_add)
        bg.addButton(self.rb_replace)
        r2.addWidget(self.rb_add)
        r2.addWidget(self.rb_replace)
        r2.addStretch()

        r2.addWidget(QLabel("Bond Price Mode (Col H):"))
        self.cb_bond_disc = QComboBox()
        self.cb_bond_disc.addItem("1.00 (Exact PDF Price)", "1.0")
        self.cb_bond_disc.addItem("0.90 (Apply 10% off PDF)", "0.9")
        self.cb_bond_disc.addItem("Keep Sheet Col H", "keep")
        self.cb_bond_disc.currentIndexChanged.connect(self._update_summary)
        r2.addWidget(self.cb_bond_disc)

        r2.addWidget(QLabel("Prov Factor:"))
        self.ed_prov_factor = QLineEdit("1.00")
        self.ed_prov_factor.setFixedWidth(52)
        self.ed_prov_factor.setToolTip("1.00 = exact PDF amount, 0.90 = apply 10% discount to Provision PDF amounts")
        self.ed_prov_factor.textChanged.connect(self._update_summary)
        r2.addWidget(self.ed_prov_factor)
        lay.addLayout(r2)

        # Info Banner
        self.lbl_info = QLabel("Parsing PDF...")
        self.lbl_info.setStyleSheet("background: #EFF6FF; color: #1E3A8A; border: 1px solid #BFDBFE; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt;")
        lay.addWidget(self.lbl_info)

        # Quick table selection controls
        r_ctl = QHBoxLayout()
        for txt, cb in [
            ("Check All (100%)", lambda: self._bulk_check("all")),
            ("Matched Only", lambda: self._bulk_check("matched")),
            ("Uncheck All", lambda: self._bulk_check("none")),
            ("Swap Qty <-> Price", self._swap_qty_price_all),
            ("+ Add Manual Line", self._add_manual_row),
            ("View Raw PDF Text", self._show_raw_pdf_text),
        ]:
            b = QPushButton(txt)
            b.clicked.connect(cb)
            r_ctl.addWidget(b)
        r_ctl.addStretch()
        self.lbl_summary = QLabel("Selected: 0 Bond Store | 0 Provision")
        self.lbl_summary.setStyleSheet("font-weight: 700; color: #0F172A; font-size: 9pt;")
        r_ctl.addWidget(self.lbl_summary)
        lay.addLayout(r_ctl)

        # Editable Preview Table
        self.tbl = QTableWidget(0, 9)
        self.tbl.setHorizontalHeaderLabels([
            "Use", "PDF Item Description", "Unit", "Qty", "Unit $", "Total USD",
            "Target Sheet", "Matched Row in Excel", "Match %"
        ])
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.Fixed)
        hdr.setSectionResizeMode(6, QHeaderView.Fixed)
        hdr.setSectionResizeMode(7, QHeaderView.Stretch)
        hdr.setSectionResizeMode(8, QHeaderView.Fixed)
        self.tbl.setColumnWidth(0, 42)
        self.tbl.setColumnWidth(2, 54)
        self.tbl.setColumnWidth(3, 68)
        self.tbl.setColumnWidth(4, 74)
        self.tbl.setColumnWidth(5, 84)
        self.tbl.setColumnWidth(6, 145)
        self.tbl.setColumnWidth(8, 66)
        self.tbl.verticalHeader().setDefaultSectionSize(28)
        self.tbl.itemChanged.connect(self._on_table_item_changed)
        lay.addWidget(self.tbl, 1)

        # Bottom Action Row
        r_bot = QHBoxLayout()
        lbl_safe = QLabel("All Excel formulas remain 100% locked — updates only Purchased Qty/Price cells.")
        lbl_safe.setStyleSheet("color: #166534; font-weight: 600; font-size: 8.5pt;")
        r_bot.addWidget(lbl_safe)
        r_bot.addStretch()
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Apply to Bond Store & Provision")
        b_ok.setStyleSheet("background: #7C3AED; color: white; font-weight: 700; padding: 8px 18px; border-radius: 5px; border: none;")
        b_ok.clicked.connect(self.accept)
        r_bot.addWidget(b_cancel)
        r_bot.addWidget(b_ok)
        lay.addLayout(r_bot)

        self._parse_pdf(pdf_path)

    def _on_change_pdf(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Supplier Invoice PDF", os.path.dirname(self.pdf_path), "PDF Files (*.pdf)")
        if p:
            self.pdf_path = p
            self.ed_pdf.setText(p)
            self._parse_pdf(p)

    def _parse_pdf(self, path: str):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            parsed = extract_invoice_items_from_pdf(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "PDF Read Error", f"Could not read PDF file:\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()

        self.raw_pdf_items = parsed["items"]
        self.invoice_total_usd = parsed.get("invoice_total_usd")
        self.extracted_total_usd = parsed.get("extracted_total_usd", 0.0)
        self._raw_preview_text = parsed.get("raw_text_preview", "")
        # Auto-align software discount factors so Software Price == PDF Invoice Price!
        disc_pct = float(parsed.get("detected_discount_pct") or 0.0)
        if self.invoice_total_usd and self.extracted_total_usd > 0 and disc_pct > 0:
            net_with_disc = round(self.extracted_total_usd * (1.0 - disc_pct / 100.0), 2)
            if abs(net_with_disc - self.invoice_total_usd) < abs(self.extracted_total_usd - self.invoice_total_usd) and abs(net_with_disc - self.invoice_total_usd) <= max(1.0, 0.01 * self.invoice_total_usd):
                factor = round(1.0 - disc_pct / 100.0, 4)
                self.ed_prov_factor.setText(f"{factor:.2f}")
                if abs(disc_pct - 10.0) < 0.1:
                    idx_09 = self.cb_bond_disc.findData("0.9")
                    if idx_09 >= 0:
                        self.cb_bond_disc.setCurrentIndex(idx_09)
            else:
                # Line items are ALREADY net prices matching PDF Grand Total -> exact 1.00!
                self.ed_prov_factor.setText("1.00")
                idx_10 = self.cb_bond_disc.findData("1.0")
                if idx_10 >= 0:
                    self.cb_bond_disc.setCurrentIndex(idx_10)
        else:
            self.ed_prov_factor.setText("1.00")
            idx_10 = self.cb_bond_disc.findData("1.0")
            if idx_10 >= 0:
                self.cb_bond_disc.setCurrentIndex(idx_10)
        if parsed["is_scanned"]:
            self.lbl_info.setText(
                "WARNING: This PDF appears to be a SCANNED IMAGE (no selectable text). "
                "Please convert it to searchable PDF/Excel first, or add items manually below."
            )
            self.lbl_info.setStyleSheet("background: #FEF2F2; color: #991B1B; border: 1px solid #FECACA; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt; font-weight: 600;")
        elif not self.raw_pdf_items:
            self.lbl_info.setText(
                f"Read text via {parsed['engine']}, but no standard tabular line items were detected automatically. "
                "You can click '+ Add Manual Line' or convert the invoice to Excel and use 'Input Data Excel'."
            )
            self.lbl_info.setStyleSheet("background: #FFFBEB; color: #92400E; border: 1px solid #FDE68A; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt; font-weight: 600;")
        else:
            disc_note = f"  |  Discount: {parsed['detected_discount_pct']:g}%" if parsed["detected_discount_pct"] > 0 else ""
            if self.invoice_total_usd is not None:
                diff = round(self.extracted_total_usd - self.invoice_total_usd, 2)
                if abs(diff) <= 0.50:
                    self.lbl_info.setText(
                        f"MATCHED!  PDF Invoice Total: USD {self.invoice_total_usd:,.2f}  |  "
                        f"Extracted: USD {self.extracted_total_usd:,.2f} ({len(self.raw_pdf_items)} items via {parsed['engine']}{disc_note})  |  Diff: {diff:+.2f}"
                    )
                    self.lbl_info.setStyleSheet("background: #F0FDF4; color: #166534; border: 1px solid #86EFAC; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt; font-weight: 700;")
                else:
                    self.lbl_info.setText(
                        f"CHECK TOTAL: PDF Printed Total = USD {self.invoice_total_usd:,.2f}  |  "
                        f"Extracted = USD {self.extracted_total_usd:,.2f} ({len(self.raw_pdf_items)} items)  |  Diff = {diff:+,.2f}  "
                        f"(Verify lines or add missing items below)"
                    )
                    self.lbl_info.setStyleSheet("background: #FEF2F2; color: #991B1B; border: 1px solid #FECACA; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt; font-weight: 700;")
            else:
                self.lbl_info.setText(
                    f"Extracted {len(self.raw_pdf_items)} item(s) totaling USD {self.extracted_total_usd:,.2f} via {parsed['engine']}{disc_note}. "
                    "New items automatically create new Provision rows — zero items dropped."
                )
                self.lbl_info.setStyleSheet("background: #EFF6FF; color: #1E3A8A; border: 1px solid #BFDBFE; border-radius: 5px; padding: 6px 10px; font-size: 8.5pt;")

        self._rematch_and_render()

    def _rematch_and_render(self):
        mode = self.cb_mode.currentData() or "auto"
        matched = match_pdf_items_to_workbook(self.raw_pdf_items, self.bond_catalog, self.prov_catalog, mode=mode)
        self._building_table = True
        self.tbl.setRowCount(0)
        for m in matched:
            self._append_row_widget(m)
        self._building_table = False
        self._update_summary()

    def _populate_row_combo(self, cb_row: QComboBox, target_sheet: str, selected_row):
        cb_row.blockSignals(True)
        cb_row.clear()
        if target_sheet == "Bond Store Summary":
            cb_row.addItem("[+ Auto New Bond Slot (Rows 37-39)]", None)
            for r, nm in self.bond_catalog:
                label = f"Row {r} (#{r-19}): {nm}" if nm else f"Row {r} (#{r-19}): [Empty Slot]"
                cb_row.addItem(label, r)
        elif target_sheet == " PROVISION":
            cb_row.addItem("[+ Auto Blank Provision Slot]", None)
            for r, nm in self.prov_catalog:
                label = f"Row {r} (#{r-7}): {nm}" if nm else f"Row {r} (#{r-7}): [Empty Slot]"
                cb_row.addItem(label, r)
        else:
            cb_row.addItem("-- Skipped --", None)

        if selected_row is not None:
            idx = cb_row.findData(selected_row)
            if idx >= 0:
                cb_row.setCurrentIndex(idx)
        cb_row.blockSignals(False)

    def _append_row_widget(self, m: dict):
        r_i = self.tbl.rowCount()
        self.tbl.insertRow(r_i)

        # Col 0: Include checkbox
        chk_item = QTableWidgetItem()
        chk_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        chk_item.setCheckState(Qt.Checked if m.get("include") else Qt.Unchecked)
        self.tbl.setItem(r_i, 0, chk_item)

        # Col 1..5: Desc, Unit, Qty, Unit $, Total USD
        self.tbl.setItem(r_i, 1, QTableWidgetItem(str(m.get("description", ""))))
        self.tbl.setItem(r_i, 2, QTableWidgetItem(str(m.get("unit", "PCS"))))

        it_qty = QTableWidgetItem(f"{float(m.get('qty', 0)):g}")
        it_qty.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tbl.setItem(r_i, 3, it_qty)

        it_up = QTableWidgetItem(f"{float(m.get('unit_price', 0)):.4f}".rstrip("0").rstrip("."))
        it_up.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tbl.setItem(r_i, 4, it_up)

        it_tot = QTableWidgetItem(f"{float(m.get('total_usd', 0)):.2f}")
        it_tot.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tbl.setItem(r_i, 5, it_tot)

        # Col 6: Target Sheet Combo
        cb_sheet = QComboBox()
        cb_sheet.addItem("Bond Store Summary", "Bond Store Summary")
        cb_sheet.addItem("PROVISION", " PROVISION")
        cb_sheet.addItem("Skip", "")
        idx_s = cb_sheet.findData(m.get("target_sheet", " PROVISION"))
        cb_sheet.setCurrentIndex(idx_s if idx_s >= 0 else 1)

        # Col 7: Matched Row Combo
        cb_row = QComboBox()
        cb_row.setMaxVisibleItems(18)
        self._populate_row_combo(cb_row, cb_sheet.currentData(), m.get("matched_row"))

        def on_sheet_changed(_idx, cbs=cb_sheet, cbr=cb_row):
            self._populate_row_combo(cbr, cbs.currentData(), None)
            self._update_summary()

        cb_sheet.currentIndexChanged.connect(on_sheet_changed)
        cb_row.currentIndexChanged.connect(lambda _i: self._update_summary())

        self.tbl.setCellWidget(r_i, 6, cb_sheet)
        self.tbl.setCellWidget(r_i, 7, cb_row)

        # Col 8: Match % badge
        sc = float(m.get("score", 0.0))
        it_sc = QTableWidgetItem(f"{sc:.0f}%" if m.get("matched_row") is not None else "NEW")
        it_sc.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it_sc.setTextAlignment(Qt.AlignCenter)
        if m.get("matched_row") is not None and sc >= 75:
            it_sc.setBackground(QBrush(QColor("#DCFCE7")))
            it_sc.setForeground(QBrush(QColor("#166534")))
        elif m.get("matched_row") is not None:
            it_sc.setBackground(QBrush(QColor("#FEF9C3")))
            it_sc.setForeground(QBrush(QColor("#854D0E")))
        else:
            it_sc.setBackground(QBrush(QColor("#FEE2E2")))
            it_sc.setForeground(QBrush(QColor("#991B1B")))
        self.tbl.setItem(r_i, 8, it_sc)

    def _show_raw_pdf_text(self):
        d = QDialog(self)
        d.setWindowTitle("Extracted Raw Text Preview from PDF")
        d.resize(760, 480)
        v = QVBoxLayout(d)
        info = QLabel("Raw lines extracted from your PDF (use this to check if your PDF has text or is a scanned image):")
        info.setStyleSheet("font-weight: 600; color: #1E293B;")
        v.addWidget(info)
        te = QPlainTextEdit()
        te.setReadOnly(True)
        te.setPlainText(self._raw_preview_text or "(No selectable text found in PDF)")
        te.setStyleSheet("font-family: Consolas, monospace; font-size: 9pt;")
        v.addWidget(te, 1)
        b_ok = QPushButton("Close")
        b_ok.clicked.connect(d.accept)
        v.addWidget(b_ok, alignment=Qt.AlignRight)
        d.exec()

    def _add_manual_row(self):
        self._building_table = True
        mode = self.cb_mode.currentData()
        tgt = "Bond Store Summary" if mode == "bond" else " PROVISION"
        self._append_row_widget({
            "include": True,
            "description": "NEW ITEM",
            "unit": "KG" if tgt == " PROVISION" else "PCS",
            "qty": 1,
            "unit_price": 0.0,
            "total_usd": 0.0,
            "target_sheet": tgt,
            "matched_row": None,
            "score": 0.0,
        })
        self._building_table = False
        self._update_summary()

    def _bulk_check(self, mode: str):
        self._building_table = True
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            sc_it = self.tbl.item(r, 8)
            if not it:
                continue
            if mode == "all":
                it.setCheckState(Qt.Checked)
            elif mode == "none":
                it.setCheckState(Qt.Unchecked)
            elif mode == "matched":
                is_m = sc_it is not None and sc_it.text() != "NEW"
                it.setCheckState(Qt.Checked if is_m else Qt.Unchecked)
        self._building_table = False
        self._update_summary()

    def _on_table_item_changed(self, item: QTableWidgetItem):
        if self._building_table:
            return
        r, c = item.row(), item.column()
        if c in (3, 4):
            try:
                q = float((self.tbl.item(r, 3).text() or "0").replace(",", ""))
                p = float((self.tbl.item(r, 4).text() or "0").replace(",", ""))
                self._building_table = True
                self.tbl.item(r, 5).setText(f"{q * p:.2f}")
                self._building_table = False
            except Exception:
                pass
        elif c == 5:
            try:
                q = float((self.tbl.item(r, 3).text() or "0").replace(",", ""))
                t = float((self.tbl.item(r, 5).text() or "0").replace(",", ""))
                if q > 0:
                    self._building_table = True
                    self.tbl.item(r, 4).setText(f"{t / q:.4f}".rstrip("0").rstrip("."))
                    self._building_table = False
            except Exception:
                pass
        self._update_summary()

    def _get_prov_factor(self) -> float:
        try:
            v = float(self.ed_prov_factor.text().strip())
            return v if 0.1 <= v <= 2.0 else 1.0
        except Exception:
            return 1.0

    def _swap_qty_price_all(self):
        """Swap Qty (Col 3) and Unit Price (Col 4) for checked rows in case an invoice reverses those columns."""
        self._building_table = True
        swapped = 0
        for r in range(self.tbl.rowCount()):
            chk = self.tbl.item(r, 0)
            if not chk or chk.checkState() != Qt.Checked:
                continue
            q_it = self.tbl.item(r, 3)
            p_it = self.tbl.item(r, 4)
            if q_it and p_it:
                q_txt, p_txt = q_it.text(), p_it.text()
                q_it.setText(p_txt)
                p_it.setText(q_txt)
                swapped += 1
        self._building_table = False
        self._update_summary()

    def _update_summary(self):
        b_cnt = p_cnt = 0
        b_usd = p_usd = 0.0
        raw_sel = 0.0
        pf = self._get_prov_factor()
        bd_mode = self.cb_bond_disc.currentData() or "keep"
        bd_mult = 1.0 if bd_mode == "1.0" else 0.9

        for r in range(self.tbl.rowCount()):
            chk = self.tbl.item(r, 0)
            if not chk or chk.checkState() != Qt.Checked:
                continue
            cb_s = self.tbl.cellWidget(r, 6)
            tgt = cb_s.currentData() if cb_s else ""
            try:
                tot = float((self.tbl.item(r, 5).text() or "0").replace(",", ""))
            except Exception:
                tot = 0.0
            if tgt == "Bond Store Summary":
                b_cnt += 1
                b_usd += tot * bd_mult
                raw_sel += tot
            elif tgt == " PROVISION":
                p_cnt += 1
                p_usd += tot * pf
                raw_sel += tot
        soft_tot = round(b_usd + p_usd, 2)
        diff_txt = ""
        if self.invoice_total_usd is not None:
            d = round(soft_tot - self.invoice_total_usd, 2)
            diff_txt = f"   |   Software Total: ${soft_tot:,.2f} (Diff vs PDF: {d:+,.2f})"
        else:
            diff_txt = f"   |   Software Total: ${soft_tot:,.2f}"
        self.lbl_summary.setText(
            f"Selected: {b_cnt} Bond (${b_usd:,.2f}) | {p_cnt} Prov (${p_usd:,.2f}){diff_txt}"
        )

    def get_entries(self):
        entries = []
        for r in range(self.tbl.rowCount()):
            chk = self.tbl.item(r, 0)
            if not chk or chk.checkState() != Qt.Checked:
                continue
            cb_s = self.tbl.cellWidget(r, 6)
            cb_r = self.tbl.cellWidget(r, 7)
            tgt = cb_s.currentData() if cb_s else ""
            if tgt not in ("Bond Store Summary", " PROVISION"):
                continue
            try:
                qty = float((self.tbl.item(r, 3).text() or "0").replace(",", ""))
                uprice = float((self.tbl.item(r, 4).text() or "0").replace(",", ""))
                tot = float((self.tbl.item(r, 5).text() or "0").replace(",", ""))
            except Exception:
                continue
            entries.append({
                "target_sheet": tgt,
                "row": cb_r.currentData() if cb_r else None,
                "description": (self.tbl.item(r, 1).text() or "").strip(),
                "unit": (self.tbl.item(r, 2).text() or "PCS").strip(),
                "qty": qty,
                "unit_price": uprice,
                "total_usd": tot,
            })
        return {
            "entries": entries,
            "add_mode": self.rb_add.isChecked(),
            "bond_discount_mode": self.cb_bond_disc.currentData() or "keep",
            "prov_discount_factor": self._get_prov_factor(),
        }


# =============================================================================
# DELETE IMPORTED PDF DATA DIALOG (REMOVE SPECIFIC PDF, ALL PDFS, OR RESET MONTH)
# =============================================================================
class DeletePdfDataDialog(QDialog):
    def __init__(self, mgr: WorkbookManager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Delete PDF Data — Remove Imported PDF Purchases")
        self.resize(620, 480)
        self.mgr = mgr
        self.action = None          # "delete_one" | "delete_all" | "clear_purchases"
        self.selected_batch_id = None
        self.clear_opts = {}

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hdr = QLabel(
            "<b>Remove Data Imported from PDF Files</b><br>"
            "All Bond Store &amp; Provision values added by the selected PDF (including newly created rows) "
            "will be completely removed and all 20 sheets recalculated."
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet("background: #FEF2F2; color: #991B1B; border: 1px solid #FECACA; border-radius: 6px; padding: 8px 10px; font-size: 8.5pt;")
        lay.addWidget(hdr)

        lbl_hist = QLabel("Tracked PDF Invoices Imported into This Workbook:")
        lbl_hist.setStyleSheet("color: #1E293B; font-weight: 700; font-size: 9pt;")
        lay.addWidget(lbl_hist)

        self.list_w = QListWidget()
        self.list_w.setStyleSheet("QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 5px; padding: 4px; font-size: 9pt; }")

        history = mgr.get_pdf_import_history()
        if history:
            for b in reversed(history):
                b_cnt = len(b.get("bond_changes", []))
                p_cnt = len(b.get("prov_changes", []))
                e_cnt = len(b.get("prov_expanded_rows", []))
                b_usd = float(b.get("total_bond_usd", 0.0))
                p_usd = float(b.get("total_prov_usd", 0.0))
                exp_txt = f" | +{e_cnt} new rows" if e_cnt else ""
                label = (
                    f"{b.get('pdf_name', 'PDF')}   [{b.get('timestamp', '')}]\n"
                    f"   Bond: {b_cnt} item(s) (${b_usd:,.2f})   |   Provision: {p_cnt} item(s) (${p_usd:,.2f}){exp_txt}"
                )
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, b.get("id"))
                self.list_w.addItem(it)
            self.list_w.setCurrentRow(0)
        else:
            it = QListWidgetItem(
                "(No tracked PDF imports recorded yet for this workbook — use the Reset Monthly Purchases section below to clear older PDF data.)"
            )
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(QBrush(QColor("#64748B")))
            self.list_w.addItem(it)

        lay.addWidget(self.list_w, 1)

        # Tracked PDF Delete Buttons
        row_hist_btns = QHBoxLayout()
        btn_del_one = QPushButton("Delete Selected PDF Data")
        btn_del_one.setEnabled(bool(history))
        btn_del_one.setCursor(Qt.PointingHandCursor)
        btn_del_one.setStyleSheet("background: #DC2626; color: white; font-weight: 700; padding: 7px 14px; border-radius: 5px; border: none;")
        btn_del_one.clicked.connect(self._on_delete_one)
        row_hist_btns.addWidget(btn_del_one)

        btn_del_all = QPushButton(f"Delete ALL Tracked PDF Data ({len(history)})")
        btn_del_all.setEnabled(bool(history))
        btn_del_all.setCursor(Qt.PointingHandCursor)
        btn_del_all.setStyleSheet("background: #991B1B; color: white; font-weight: 700; padding: 7px 14px; border-radius: 5px; border: none;")
        btn_del_all.clicked.connect(self._on_delete_all)
        row_hist_btns.addWidget(btn_del_all)
        row_hist_btns.addStretch()
        lay.addLayout(row_hist_btns)

        # Fallback Section: Clear All Monthly Purchases (for untracked older imports)
        fb_box = QFrame()
        fb_box.setStyleSheet("QFrame { background: #FFFBEB; border: 1px solid #FDE68A; border-radius: 6px; padding: 8px; }")
        fb_lay = QVBoxLayout(fb_box)
        fb_lay.setSpacing(6)
        lbl_fb = QLabel("Full Monthly Purchase Reset (also clears untracked PDF data from earlier versions — Opening Stock & Formulas stay untouched):")
        lbl_fb.setWordWrap(True)
        lbl_fb.setStyleSheet("color: #92400E; font-weight: 700; font-size: 8.5pt; border: none;")
        fb_lay.addWidget(lbl_fb)

        chk_row = QHBoxLayout()
        self.chk_clear_prov = QCheckBox("Clear Provision Purchases (Cols O & Q)")
        self.chk_clear_prov.setChecked(True)
        self.chk_clear_bond = QCheckBox("Clear Bond Store Purchases (Cols F & G)")
        self.chk_clear_bond.setChecked(False)
        self.chk_rm_extra = QCheckBox("Remove extra expanded rows")
        self.chk_rm_extra.setChecked(True)
        chk_row.addWidget(self.chk_clear_prov)
        chk_row.addWidget(self.chk_clear_bond)
        chk_row.addWidget(self.chk_rm_extra)
        fb_lay.addLayout(chk_row)

        btn_clear_all = QPushButton("Clear Checked Monthly Purchases Now")
        btn_clear_all.setCursor(Qt.PointingHandCursor)
        btn_clear_all.setStyleSheet("background: #D97706; color: white; font-weight: 700; padding: 6px 14px; border-radius: 5px; border: none;")
        btn_clear_all.clicked.connect(self._on_clear_purchases)
        fb_lay.addWidget(btn_clear_all, alignment=Qt.AlignLeft)
        lay.addWidget(fb_box)

        # Bottom Close button
        r_close = QHBoxLayout()
        r_close.addStretch()
        b_cancel = QPushButton("Close")
        b_cancel.clicked.connect(self.reject)
        r_close.addWidget(b_cancel)
        lay.addLayout(r_close)

    def _on_delete_one(self):
        it = self.list_w.currentItem()
        if not it:
            return
        bid = it.data(Qt.UserRole)
        if not bid:
            return
        ans = QMessageBox.question(
            self,
            "Confirm Delete Selected PDF Data",
            "Remove ALL data imported from this PDF file from Bond Store Summary and Provision Stock?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.action = "delete_one"
        self.selected_batch_id = bid
        self.accept()

    def _on_delete_all(self):
        ans = QMessageBox.question(
            self,
            "Confirm Delete ALL PDF Data",
            "Remove ALL data from EVERY imported PDF file in this workbook?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.action = "delete_all"
        self.accept()

    def _on_clear_purchases(self):
        if not self.chk_clear_prov.isChecked() and not self.chk_clear_bond.isChecked():
            QMessageBox.warning(self, "Nothing Checked", "Please check Provision and/or Bond Store purchases to clear.")
            return
        ans = QMessageBox.question(
            self,
            "Confirm Clear Monthly Purchases",
            "Clear all checked monthly purchase columns? (Opening Balances and Excel formulas will remain 100% intact.)",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.action = "clear_purchases"
        self.clear_opts = {
            "clear_provision": self.chk_clear_prov.isChecked(),
            "clear_bond": self.chk_clear_bond.isChecked(),
            "remove_extra_prov_rows": self.chk_rm_extra.isChecked(),
        }
        self.accept()


class ExportPdfDialog(QDialog):
    def __init__(self, sheet_names: list, current_sheet: str, default_dir: str, default_base: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export PDF — Select Sheets")
        self.resize(520, 520)
        self.sheet_names = sheet_names
        self.current_sheet = current_sheet

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Folder:"))
        self.ed_dir = QLineEdit(default_dir)
        r1.addWidget(self.ed_dir, 1)
        b_br = QPushButton("Browse")
        b_br.clicked.connect(self._browse)
        r1.addWidget(b_br)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("File Name:"))
        self.ed_name = QLineEdit(default_base)
        r2.addWidget(self.ed_name, 1)
        lay.addLayout(r2)

        pr = QHBoxLayout()
        for lbl, mode in [("All 20", "all"), ("Current Sheet", "current"), ("Payroll + Slips", "payroll"), ("Bond Store", "bond"), ("Provision", "provision"), ("None", "none")]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, m=mode: self._apply_preset(m))
            pr.addWidget(b)
        lay.addLayout(pr)

        self.list_w = QListWidget()
        for sn in sheet_names:
            it = QListWidgetItem(sn.strip())
            it.setData(Qt.UserRole, sn)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.list_w.addItem(it)
        lay.addWidget(self.list_w, 1)

        mr = QHBoxLayout()
        self.rb_combined = QRadioButton("1 Combined PDF")
        self.rb_separate = QRadioButton("Separate PDF per Sheet")
        self.rb_combined.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.rb_combined)
        bg.addButton(self.rb_separate)
        mr.addWidget(self.rb_combined)
        mr.addWidget(self.rb_separate)
        lay.addLayout(mr)

        br = QHBoxLayout()
        br.addStretch()
        b_c = QPushButton("Cancel")
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("Export PDF")
        b_ok.setStyleSheet("background-color: #DC2626; color: white; font-weight: bold; padding: 7px 18px; border-radius: 5px; border: none;")
        b_ok.clicked.connect(self.accept)
        br.addWidget(b_c)
        br.addWidget(b_ok)
        lay.addLayout(br)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Select Export Folder", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)

    def _apply_preset(self, mode: str):
        sets = {
            "all": set(self.sheet_names),
            "current": {self.current_sheet},
            "payroll": {"Portage Bill", "SALARY SLIP", "Allowance Break-Ups", "Cah adv paid", "WIFI DATA CARD", "HRA 22 CREW "},
            "bond": {"Bond Store Summary", "Crew Account", "Owner Account", "Chrtr Account", "Crew Welfare Account", "Provision aCCOUNT"},
            "provision": {"VICT STATEMENT", "MANDAYS", "OUTPORT MESSING", " PROVISION"},
            "none": set(),
        }
        chosen = sets[mode]
        for i in range(self.list_w.count()):
            it = self.list_w.item(i)
            it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in chosen else Qt.Unchecked)

    def get_result(self):
        selected = [self.list_w.item(i).data(Qt.UserRole) for i in range(self.list_w.count()) if self.list_w.item(i).checkState() == Qt.Checked]
        return {
            "dir": self.ed_dir.text().strip() or DEFAULT_EXPORT_DIR,
            "base": self.ed_name.text().strip() or "MV_QUEEN_BAY_EXPORT",
            "sheets": selected,
            "separate": self.rb_separate.isChecked(),
        }


# =============================================================================
# MAIN WINDOW — MODERN FLUENT DESIGN + VERTICAL SIDEBAR + ZERO-LAG INPUT
# =============================================================================
class MainWindow(QMainWindow):
    dataChanged = Signal()

    def __init__(self, embedded_mode: bool = False):
        super().__init__()
        self._embedded_mode = bool(embedded_mode)
        self.setWindowTitle(APP_TITLE)
        self.resize(1320, 760)
        self.setMinimumSize(1024, 620)

        os.makedirs(DEFAULT_WORK_DIR, exist_ok=True)
        os.makedirs(DEFAULT_EXPORT_DIR, exist_ok=True)

        base_work_file = os.path.join(DEFAULT_WORK_DIR, TEMPLATE_FILENAME)
        if not os.path.exists(base_work_file):
            src = resource_path(TEMPLATE_FILENAME)
            if os.path.exists(src):
                shutil.copy2(src, base_work_file)
            else:
                QMessageBox.critical(self, "Missing Excel File", f"Template not found:\n{src}")
                sys.exit(1)

        ico_file = resource_path("app_icon.ico")
        if os.path.exists(ico_file):
            self.setWindowIcon(QIcon(ico_file))

        self._session_data = self._load_session_data()
        self._initial_work_file = self._resolve_startup_workbook(base_work_file)
        self.mgr = None
        self.models = {}
        self.views = {}
        self.sidebar_buttons = {}
        self.current_sheet = None
        self.zoom_pct = int(self._session_data.get("ui", {}).get("zoom_pct", 100))
        self._sheet_zooms = {}
        self._sheet_cells = {}
        self._sheet_scrolls = {}
        self._sheet_col_widths = {}
        self._sheet_row_heights = {}
        self._restored_sheets = set()
        self._start_maximized = False
        self._restoring_ui = False
        self._worker = None
        self._save_worker = None
        self._load_worker = None
        self._salary_single_mode = True
        self._crew_slips = []

        # Debounced background auto-save timer (runs 4s AFTER user stops typing — ZERO lag!)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(4000)
        self.autosave_timer.timeout.connect(self._trigger_background_autosave)

        # Debounced workspace layout/zoom session-save timer (runs 800ms after zoom/resize/scroll)
        self.session_save_timer = QTimer(self)
        self.session_save_timer.setSingleShot(True)
        self.session_save_timer.setInterval(800)
        self.session_save_timer.timeout.connect(self._save_full_session_state)

        self._build_ui()
        if getattr(self, "_embedded_mode", False):
            self.setStyleSheet(FLUENT_APP_QSS)
            ui = self._session_data.get("ui", {}) if isinstance(self._session_data, dict) else {}
            if isinstance(ui, dict):
                if "kpi_visible" in ui and hasattr(self, "kpi_strip"):
                    self.kpi_strip.setVisible(bool(ui["kpi_visible"]))
                if "highlight_locks" in ui and hasattr(self, "chk_highlight"):
                    self.chk_highlight.setChecked(bool(ui["highlight_locks"]))
        else:
            self._apply_saved_window_and_ui_prefs()
        # Show window immediately & load workbook on background thread (<0.2s window paint!)
        QTimer.singleShot(20, lambda: self._load_workbook_async(self._initial_work_file))

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        h_lay = QHBoxLayout(root)
        h_lay.setContentsMargins(0, 0, 0, 0)
        h_lay.setSpacing(0)

        # =====================================================================
        # 1. VERTICAL LEFT SIDEBAR (ALL SHEETS IN ONE CLEAN VERTICAL COLUMN)
        # =====================================================================
        sidebar_frame = QFrame()
        sidebar_frame.setFixedWidth(205)
        sidebar_frame.setStyleSheet("QFrame { background-color: #0F172A; border-right: 1px solid #1E293B; }")
        sb_outer = QVBoxLayout(sidebar_frame)
        sb_outer.setContentsMargins(0, 0, 0, 0)
        sb_outer.setSpacing(0)

        # Brand Header
        brand = QFrame()
        brand.setStyleSheet("background-color: #0B1120; border-bottom: 1px solid #1E293B;")
        b_lay = QVBoxLayout(brand)
        b_lay.setContentsMargins(14, 12, 14, 12)
        b_lay.setSpacing(2)
        lbl_v = QLabel("MV QUEEN BAY")
        lbl_v.setStyleSheet("color: #F8FAFC; font-weight: 700; font-size: 11.5pt; border: none;")
        lbl_s = QLabel("Portage Bill Studio v6.8 • Fast")
        lbl_s.setStyleSheet("color: #60A5FA; font-size: 8pt; font-weight: 600; border: none;")
        b_lay.addWidget(lbl_v)
        b_lay.addWidget(lbl_s)
        sb_outer.addWidget(brand)

        # Scrollable Vertical Sheet List
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background: #0F172A; }"
            "QScrollBar:vertical { background: #0F172A; width: 6px; }"
            "QScrollBar::handle:vertical { background: #334155; border-radius: 3px; }"
        )
        self.sb_content = QWidget()
        self.sb_content.setStyleSheet("background: #0F172A;")
        self.sb_list_lay = QVBoxLayout(self.sb_content)
        self.sb_list_lay.setContentsMargins(8, 8, 8, 12)
        self.sb_list_lay.setSpacing(2)
        scroll.setWidget(self.sb_content)
        sb_outer.addWidget(scroll, 1)

        # Bottom Sidebar Compact Actions
        sb_foot = QFrame()
        sb_foot.setStyleSheet("background-color: #0B1120; border-top: 1px solid #1E293B;")
        sf_lay = QVBoxLayout(sb_foot)
        sf_lay.setContentsMargins(10, 8, 10, 10)
        sf_lay.setSpacing(5)

        month_row = QHBoxLayout()
        month_row.setSpacing(5)
        self.btn_prev_month = QPushButton("< Prev Month")
        self.btn_prev_month.setCursor(Qt.PointingHandCursor)
        self.btn_prev_month.setToolTip("Open archived previous month file or step date back 1 month")
        self.btn_prev_month.setStyleSheet(
            "QPushButton { background-color: #334155; color: #F8FAFC; font-weight: 600; font-size: 8pt; border: none; border-radius: 5px; padding: 7px 4px; }"
            "QPushButton:hover { background-color: #475569; }"
        )
        self.btn_prev_month.clicked.connect(self.on_previous_month)
        month_row.addWidget(self.btn_prev_month)

        self.btn_rollover = QPushButton("Next Month >")
        self.btn_rollover.setCursor(Qt.PointingHandCursor)
        self.btn_rollover.setToolTip("Archive current month & roll closing balances into next month")
        self.btn_rollover.setStyleSheet(
            "QPushButton { background-color: #EA580C; color: white; font-weight: 600; font-size: 8pt; border: none; border-radius: 5px; padding: 7px 4px; }"
            "QPushButton:hover { background-color: #C2410C; }"
        )
        self.btn_rollover.clicked.connect(self.on_rollover_month)
        month_row.addWidget(self.btn_rollover)
        sf_lay.addLayout(month_row)

        b_open_xl = QPushButton("Open File in Excel")
        b_open_xl.setCursor(Qt.PointingHandCursor)
        b_open_xl.setStyleSheet(
            "QPushButton { background-color: #1E293B; color: #CBD5E1; font-weight: 600; font-size: 8.5pt; border: 1px solid #334155; border-radius: 5px; padding: 6px; }"
            "QPushButton:hover { background-color: #334155; color: white; }"
        )
        b_open_xl.clicked.connect(self.on_open_in_excel)
        sf_lay.addWidget(b_open_xl)
        sb_outer.addWidget(sb_foot)

        h_lay.addWidget(sidebar_frame)

        # =====================================================================
        # 2. RIGHT WORKSPACE (CLEAN COMPACT TOOLBAR + FORMULA BAR + SHEET VIEW)
        # =====================================================================
        right = QWidget()
        right.setStyleSheet("background-color: #F8FAFC;")
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(0)

        # Top Clean White Toolbar (2 Balanced Laptop-Friendly Rows — ZERO clipping!)
        toolbar = QFrame()
        toolbar.setStyleSheet("QFrame { background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0; }")
        tb_outer = QVBoxLayout(toolbar)
        tb_outer.setContentsMargins(10, 6, 10, 6)
        tb_outer.setSpacing(5)

        tb_r1 = QHBoxLayout()
        tb_r1.setSpacing(6)
        tb_r2 = QHBoxLayout()
        tb_r2.setSpacing(6)

        def mk_tb_btn(text, bg, fg, border, cb, icon_kind=None, tip=""):
            b = QPushButton(f" {text}" if icon_kind else text)
            b.setCursor(Qt.PointingHandCursor)
            if icon_kind:
                b.setIcon(make_toolbar_icon(icon_kind, fg))
            if tip:
                b.setToolTip(tip)
            b.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {border}; "
                f"border-radius: 5px; padding: 4px 9px; font-weight: 600; font-size: 8.4pt; }}"
                f"QPushButton:hover {{ border-color: #3B82F6; }}"
            )
            b.clicked.connect(cb)
            return b

        # Row 1: File, Import, Save & Export
        tb_r1.addWidget(mk_tb_btn("Open", "#F8FAFC", "#1E293B", "#CBD5E1", self.on_open_file, "open", "Open another Excel file (.xlsx)"))
        tb_r1.addWidget(mk_tb_btn("Input Excel", "#0D9488", "#FFFFFF", "#0D9488", self.on_import_excel_data, "excel", "Import data from another Excel file (formulas locked)"))
        tb_r1.addWidget(mk_tb_btn("Input PDF", "#7C3AED", "#FFFFFF", "#7C3AED", self.on_import_pdf_purchase, "pdf", "Import Provision & Bond Store supplier invoice PDF"))
        self.btn_del_pdf = mk_tb_btn("Delete PDF", "#E11D48", "#FFFFFF", "#E11D48", self.on_delete_pdf_data, "trash", "Delete all data imported from a PDF file")
        tb_r1.addWidget(self.btn_del_pdf)
        self.btn_save = mk_tb_btn("Save", "#2563EB", "#FFFFFF", "#2563EB", self.on_save_manual, "save", "Save workbook (Ctrl+S)")
        tb_r1.addWidget(self.btn_save)
        tb_r1.addStretch()
        tb_r1.addWidget(mk_tb_btn("Export Excel", "#16A34A", "#FFFFFF", "#16A34A", self.on_export_excel, "excel", "Export recalculated Excel (.xlsx)"))
        tb_r1.addWidget(mk_tb_btn("Export PDF", "#DC2626", "#FFFFFF", "#DC2626", self.on_export_pdf, "pdf", "Export selected sheets to PDF (.pdf)"))

        # Row 2: Search, Zoom, Fit, KPI & Formula Lock Highlights
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Find cell text (Ctrl+F)...")
        self.ed_search.setFixedWidth(185)
        self.ed_search.setStyleSheet("QLineEdit { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 5px; padding: 3px 8px; font-size: 8.4pt; } QLineEdit:focus { border-color: #2563EB; background: #FFFFFF; }")
        self.ed_search.returnPressed.connect(self.on_find_next)
        tb_r2.addWidget(self.ed_search)

        self.cb_zoom = QComboBox()
        self.cb_zoom.setEditable(True)
        self.cb_zoom.setInsertPolicy(QComboBox.NoInsert)
        self.cb_zoom.addItems(["30%", "40%", "50%", "60%", "70%", "80%", "90%", "100%", "110%", "120%", "150%"])
        self.cb_zoom.setCurrentText("100%")
        self.cb_zoom.setFixedWidth(72)
        self.cb_zoom.setToolTip("Zoom 25% - 200% (or hold Ctrl + Mouse Wheel)")
        self.cb_zoom.setStyleSheet("QComboBox { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 5px; padding: 3px 6px; font-size: 8.4pt; }")
        self.cb_zoom.currentTextChanged.connect(self._on_zoom_changed)
        tb_r2.addWidget(self.cb_zoom)

        tb_r2.addWidget(mk_tb_btn("Fit Width", "#F1F5F9", "#0F172A", "#CBD5E1", self.on_fit_width, "fit", "Auto-fit all columns of active sheet to screen width"))
        self.btn_kpi_toggle = mk_tb_btn("KPI Strip", "#EFF6FF", "#1D4ED8", "#BFDBFE", self._on_toggle_kpi, "kpi", "Show / Hide Live Financial Summary Strip")
        tb_r2.addWidget(self.btn_kpi_toggle)

        self.chk_highlight = QCheckBox("Formula Locks")
        self.chk_highlight.setChecked(True)
        self.chk_highlight.setToolTip("Show corner marks: Blue = Locked Formula, Amber = Editable DAYS Formula")
        self.chk_highlight.setStyleSheet("color: #475569; font-size: 8.4pt; font-weight: 600;")
        self.chk_highlight.toggled.connect(self._on_toggle_highlight)
        tb_r2.addWidget(self.chk_highlight)
        tb_r2.addStretch()

        tb_outer.addLayout(tb_r1)
        tb_outer.addLayout(tb_r2)

        r_lay.addWidget(toolbar)

        # Compact Formula Bar (fx)
        fbar = QFrame()
        fbar.setStyleSheet("QFrame { background-color: #F8FAFC; border-bottom: 1px solid #E2E8F0; }")
        fb = QHBoxLayout(fbar)
        fb.setContentsMargins(12, 4, 12, 4)
        fb.setSpacing(8)

        self.lbl_coord = QLabel("Portage Bill!A1")
        self.lbl_coord.setFixedWidth(165)
        self.lbl_coord.setAlignment(Qt.AlignCenter)
        self.lbl_coord.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8.5pt; color: #0F172A;")
        fb.addWidget(self.lbl_coord)

        self.lbl_badge = QLabel("INPUT")
        self.lbl_badge.setFixedWidth(120)
        self.lbl_badge.setAlignment(Qt.AlignCenter)
        self.lbl_badge.setStyleSheet("background: #DCFCE7; color: #166534; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8pt;")
        fb.addWidget(self.lbl_badge)

        lbl_fx = QLabel("fx")
        lbl_fx.setStyleSheet("font-style: italic; font-weight: 700; color: #64748B; font-size: 10pt;")
        fb.addWidget(lbl_fx)

        self.ed_formula = QLineEdit()
        self.ed_formula.setStyleSheet("QLineEdit { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; padding: 3px 8px; font-family: Consolas, monospace; font-size: 9.5pt; }")
        self.ed_formula.returnPressed.connect(self._on_formula_bar_commit)
        fb.addWidget(self.ed_formula, 1)

        r_lay.addWidget(fbar)

        # Contextual SALARY SLIP Quick-Navigator Bar (only visible when viewing SALARY SLIP!)
        self.slip_bar = QFrame()
        self.slip_bar.setStyleSheet("QFrame { background-color: #EFF6FF; border-bottom: 1px solid #BFDBFE; }")
        sb_h = QHBoxLayout(self.slip_bar)
        sb_h.setContentsMargins(12, 5, 12, 5)
        sb_h.setSpacing(8)

        lbl_ss = QLabel("Salary Slip (22 Crew Auto-Linked):")
        lbl_ss.setStyleSheet("color: #1E40AF; font-weight: 700; font-size: 8.5pt;")
        sb_h.addWidget(lbl_ss)

        btn_prev = QPushButton("< Prev")
        btn_prev.setCursor(Qt.PointingHandCursor)
        btn_prev.setStyleSheet("background: #FFFFFF; border: 1px solid #93C5FD; border-radius: 4px; padding: 3px 10px; font-weight: 600; color: #1E40AF;")
        btn_prev.clicked.connect(lambda: self._step_salary_slip(-1))
        sb_h.addWidget(btn_prev)

        self.cb_slip_crew = QComboBox()
        self.cb_slip_crew.setMinimumWidth(260)
        self.cb_slip_crew.setStyleSheet("QComboBox { background: #FFFFFF; border: 1px solid #93C5FD; border-radius: 4px; padding: 3px 8px; font-weight: 600; font-size: 8.5pt; }")
        self.cb_slip_crew.currentIndexChanged.connect(self._apply_salary_slip_filter)
        sb_h.addWidget(self.cb_slip_crew)

        btn_next = QPushButton("Next >")
        btn_next.setCursor(Qt.PointingHandCursor)
        btn_next.setStyleSheet("background: #FFFFFF; border: 1px solid #93C5FD; border-radius: 4px; padding: 3px 10px; font-weight: 600; color: #1E40AF;")
        btn_next.clicked.connect(lambda: self._step_salary_slip(1))
        sb_h.addWidget(btn_next)

        self.chk_show_all_slips = QCheckBox("Show All 22 Slips Together")
        self.chk_show_all_slips.setChecked(False)
        self.chk_show_all_slips.setStyleSheet("color: #1E3A8A; font-weight: 600; font-size: 8.5pt;")
        self.chk_show_all_slips.toggled.connect(self._apply_salary_slip_filter)
        sb_h.addWidget(self.chk_show_all_slips)
        sb_h.addStretch()

        self.slip_bar.setVisible(False)
        r_lay.addWidget(self.slip_bar)

        # Collapsible Live KPI Summary Strip
        self.kpi_strip = QFrame()
        self.kpi_strip.setStyleSheet("QFrame { background-color: #F1F5F9; border-bottom: 1px solid #E2E8F0; }")
        k_lay = QHBoxLayout(self.kpi_strip)
        k_lay.setContentsMargins(12, 6, 12, 6)
        k_lay.setSpacing(8)
        self.kpi_labels = {}
        kpi_defs = [
            ("period", "PERIOD", "#2563EB"),
            ("total_earnings", "TOTAL EARNINGS", "#0F766E"),
            ("home_allotment", "HOME ALLOTMENT", "#0284C7"),
            ("bond_rob", "BOND STORE ROB", "#DB2777"),
            ("vict_rate", "VICTUALLING / DAY", "#7C3AED"),
            ("mca_vridhi", "MCA VRIDHI ROB", "#D97706"),
        ]
        for key, title, accent in kpi_defs:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: #FFFFFF; border: 1px solid #E2E8F0; "
                f"border-left: 3px solid {accent}; border-radius: 5px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(8, 4, 8, 4)
            cl.setSpacing(1)
            lt = QLabel(title)
            lt.setStyleSheet("color: #64748B; font-size: 7pt; font-weight: 700; border: none;")
            lv = QLabel("--")
            lv.setStyleSheet("color: #0F172A; font-size: 9.5pt; font-weight: 700; border: none;")
            cl.addWidget(lt)
            cl.addWidget(lv)
            k_lay.addWidget(card, 1)
            self.kpi_labels[key] = lv
        r_lay.addWidget(self.kpi_strip)

        # Stacked Sheet Viewport (with instant Loading Card)
        self.stack = QStackedWidget()
        self.loading_page = QFrame()
        self.loading_page.setStyleSheet("background-color: #F8FAFC;")
        lp_lay = QVBoxLayout(self.loading_page)
        lp_lay.addStretch()
        load_card = QFrame()
        load_card.setFixedWidth(400)
        load_card.setStyleSheet("QFrame { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 10px; }")
        lc_lay = QVBoxLayout(load_card)
        lc_lay.setContentsMargins(24, 22, 24, 22)
        lc_lay.setSpacing(6)
        lbl_lt = QLabel("MV QUEEN BAY — Portage Bill Studio v6.8")
        lbl_lt.setAlignment(Qt.AlignCenter)
        lbl_lt.setStyleSheet("color: #0F172A; font-size: 11.5pt; font-weight: 700; border: none;")
        self.lbl_loading_msg = QLabel("Loading workbook & indexing formulas...")
        self.lbl_loading_msg.setAlignment(Qt.AlignCenter)
        self.lbl_loading_msg.setStyleSheet("color: #2563EB; font-size: 9pt; font-weight: 600; border: none;")
        lc_lay.addWidget(lbl_lt)
        lc_lay.addWidget(self.lbl_loading_msg)
        lp_lay.addWidget(load_card, alignment=Qt.AlignCenter)
        lp_lay.addStretch()
        self.stack.addWidget(self.loading_page)
        r_lay.addWidget(self.stack, 1)

        # Slim Status Bar with Excel-Style Live Selection Sum / Avg / Count Pill
        self.status = QStatusBar()
        self.status.setStyleSheet("QStatusBar { background: #F1F5F9; color: #475569; border-top: 1px solid #E2E8F0; font-size: 8.5pt; }")
        self.lbl_sel_stats = QLabel("")
        self.lbl_sel_stats.setStyleSheet("color: #0F172A; font-weight: 600; font-size: 8.5pt; padding: 0 10px;")
        self.status.addPermanentWidget(self.lbl_sel_stats)
        self.setStatusBar(self.status)

        h_lay.addWidget(right, 1)

        # Shortcuts
        act_save = QAction(self)
        act_save.setShortcut(QKeySequence("Ctrl+S"))
        act_save.triggered.connect(self.on_save_manual)
        self.addAction(act_save)

        act_find = QAction(self)
        act_find.setShortcut(QKeySequence("Ctrl+F"))
        act_find.triggered.connect(lambda: (self.ed_search.setFocus(), self.ed_search.selectAll()))
        self.addAction(act_find)

    @staticmethod
    def _session_file_path() -> str:
        return os.path.join(DEFAULT_WORK_DIR, ".last_session.json")

    @staticmethod
    def _norm_wb_key(filepath: str) -> str:
        return os.path.normcase(os.path.abspath(filepath))

    def _load_session_data(self) -> dict:
        sf = self._session_file_path()
        if os.path.exists(sf):
            try:
                with open(sf, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _apply_saved_window_and_ui_prefs(self):
        """Restore window size, screen position, maximized state, zoom, KPI bar, and Locks toggle."""
        self._restoring_ui = True
        try:
            win_cfg = self._session_data.get("window", {})
            if isinstance(win_cfg, dict):
                w = int(win_cfg.get("width", 1320))
                h = int(win_cfg.get("height", 760))
                w = max(1024, min(3840, w))
                h = max(620, min(2160, h))
                self.resize(w, h)
                if "x" in win_cfg and "y" in win_cfg:
                    x, y = int(win_cfg["x"]), int(win_cfg["y"])
                    # Ensure window opens inside an active monitor
                    on_screen = False
                    for scr in QApplication.screens():
                        ag = scr.availableGeometry()
                        if ag.contains(x + 60, y + 40):
                            on_screen = True
                            break
                    if on_screen:
                        self.move(x, y)
                self._start_maximized = bool(win_cfg.get("maximized", False))

            ui_cfg = self._session_data.get("ui", {})
            if isinstance(ui_cfg, dict):
                z = int(ui_cfg.get("zoom_pct", 100))
                if 25 <= z <= 200:
                    self.zoom_pct = z
                    self.cb_zoom.blockSignals(True)
                    self.cb_zoom.setCurrentText(f"{z}%")
                    self.cb_zoom.blockSignals(False)
                if "kpi_visible" in ui_cfg:
                    self.kpi_strip.setVisible(bool(ui_cfg["kpi_visible"]))
                if "highlight_locks" in ui_cfg:
                    self.chk_highlight.blockSignals(True)
                    self.chk_highlight.setChecked(bool(ui_cfg["highlight_locks"]))
                    self.chk_highlight.blockSignals(False)
                if "salary_slip_show_all" in ui_cfg:
                    self.chk_show_all_slips.blockSignals(True)
                    self.chk_show_all_slips.setChecked(bool(ui_cfg["salary_slip_show_all"]))
                    self.chk_show_all_slips.blockSignals(False)
        except Exception:
            pass
        finally:
            self._restoring_ui = False

    def _load_workbook_session_state(self, filepath: str):
        """Load per-workbook saved state (active sheet, per-sheet zoom %, scroll, cells, col/row sizes)."""
        wbs = self._session_data.get("workbooks", {})
        wb_cfg = wbs.get(self._norm_wb_key(filepath), {}) if isinstance(wbs, dict) else {}
        if not isinstance(wb_cfg, dict):
            wb_cfg = {}

        self._sheet_zooms = {
            str(k): max(25, min(200, int(v)))
            for k, v in wb_cfg.get("sheet_zooms", {}).items()
            if isinstance(v, (int, float))
        }
        self._sheet_cells = {
            str(k): [int(v[0]), int(v[1])]
            for k, v in wb_cfg.get("sheet_cells", {}).items()
            if isinstance(v, list) and len(v) == 2
        }
        self._sheet_scrolls = {
            str(k): [int(v[0]), int(v[1])]
            for k, v in wb_cfg.get("sheet_scrolls", {}).items()
            if isinstance(v, list) and len(v) == 2
        }
        self._sheet_col_widths = {
            str(sn): {str(ck): int(cw) for ck, cw in cmap.items() if isinstance(cw, (int, float))}
            for sn, cmap in wb_cfg.get("sheet_col_widths", {}).items()
            if isinstance(cmap, dict)
        }
        self._sheet_row_heights = {
            str(sn): {str(rk): int(rh) for rk, rh in rmap.items() if isinstance(rh, (int, float))}
            for sn, rmap in wb_cfg.get("sheet_row_heights", {}).items()
            if isinstance(rmap, dict)
        }
        self._restored_sheets = set()
        return wb_cfg.get("active_sheet")

    def _capture_active_views_state(self):
        """Snapshot live scroll positions, active cells, and zoom for all opened sheets."""
        if not self.mgr:
            return
        for sn, view in self.views.items():
            cur = view.currentIndex()
            if cur.isValid():
                self._sheet_cells[sn] = [cur.row() + 1, cur.column() + 1]
            self._sheet_scrolls[sn] = [
                view.verticalScrollBar().value(),
                view.horizontalScrollBar().value(),
            ]
            self._sheet_zooms[sn] = int(round(view._applied_zoom * 100.0))

    def _schedule_session_save(self):
        if not self._restoring_ui:
            self.session_save_timer.start()

    def _save_full_session_state(self, filepath_override: str = None):
        """Persist complete workspace state (workbook, window size/pos, per-sheet zoom/page-fit, scroll, cells, col/row sizes)."""
        target_fp = filepath_override or (self.mgr.filepath if self.mgr else self._initial_work_file)
        if not target_fp:
            return

        self._capture_active_views_state()

        data = dict(self._session_data) if isinstance(self._session_data, dict) else {}
        data["version"] = "6.8"
        if os.path.exists(target_fp):
            data["last_workbook"] = os.path.abspath(target_fp)

        # Window geometry & maximized state
        is_max = self.isMaximized()
        rect = self.normalGeometry() if is_max else self.geometry()
        if rect.width() >= 400 and rect.height() >= 300:
            data["window"] = {
                "maximized": is_max,
                "x": rect.x(),
                "y": rect.y(),
                "width": rect.width(),
                "height": rect.height(),
            }

        # Global UI preferences
        data["ui"] = {
            "kpi_visible": bool(self.kpi_strip.isVisible()),
            "highlight_locks": bool(self.chk_highlight.isChecked()),
            "zoom_pct": int(self.zoom_pct),
            "salary_slip_index": max(0, self.cb_slip_crew.currentIndex()),
            "salary_slip_show_all": bool(self.chk_show_all_slips.isChecked()),
        }

        # Per-workbook state (active sheet, per-sheet zoom %, cells, scrollbars, custom col/row sizes)
        wbs = data.get("workbooks")
        if not isinstance(wbs, dict):
            wbs = {}
        if self.mgr and self.mgr.filepath:
            wb_key = self._norm_wb_key(self.mgr.filepath)
            wbs[wb_key] = {
                "active_sheet": self.current_sheet,
                "sheet_zooms": dict(self._sheet_zooms),
                "sheet_cells": dict(self._sheet_cells),
                "sheet_scrolls": dict(self._sheet_scrolls),
                "sheet_col_widths": dict(self._sheet_col_widths),
                "sheet_row_heights": dict(self._sheet_row_heights),
            }
        data["workbooks"] = wbs
        self._session_data = data

        try:
            os.makedirs(DEFAULT_WORK_DIR, exist_ok=True)
            tmp_sf = self._session_file_path() + ".tmp"
            with open(tmp_sf, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_sf, self._session_file_path())
        except Exception:
            pass

    def _remember_last_file(self, filepath: str):
        if not filepath or not os.path.exists(filepath):
            return
        self._save_full_session_state(filepath_override=filepath)

    def _resolve_startup_workbook(self, fallback_path: str) -> str:
        # 1. Reopen last active workbook saved in .last_session.json (e.g. DEC 2026)
        last_p = self._session_data.get("last_workbook") if isinstance(self._session_data, dict) else None
        if last_p and os.path.exists(last_p):
            return os.path.abspath(last_p)
        # 2. Otherwise prefer most recently modified live monthly file (PORTAGE_BILL_MV_QUEEN_BAY_*.xlsx)
        if os.path.isdir(DEFAULT_WORK_DIR):
            live_cands = []
            for fn in os.listdir(DEFAULT_WORK_DIR):
                up = fn.upper()
                if not fn.lower().endswith(".xlsx") or fn.startswith("~$"):
                    continue
                if up.startswith("ARCHIVE_") or up.startswith("BACKUP_"):
                    continue
                if up.startswith("PORTAGE_BILL_MV_QUEEN_BAY_"):
                    fp = os.path.abspath(os.path.join(DEFAULT_WORK_DIR, fn))
                    try:
                        live_cands.append((os.path.getmtime(fp), fp))
                    except OSError:
                        pass
            if live_cands:
                live_cands.sort(key=lambda x: x[0], reverse=True)
                return live_cands[0][1]
        return os.path.abspath(fallback_path)

    def _load_workbook_async(self, filepath: str):
        if self.mgr:
            self._save_full_session_state()
        self.stack.setCurrentWidget(self.loading_page)
        self.lbl_loading_msg.setText(f"Loading {os.path.basename(filepath)}...")
        self.status.showMessage("Loading workbook...")

        saved_sheet = None
        wbs = self._session_data.get("workbooks", {})
        if isinstance(wbs, dict):
            wb_cfg = wbs.get(self._norm_wb_key(filepath), {})
            if isinstance(wb_cfg, dict):
                saved_sheet = wb_cfg.get("active_sheet")

        def _do_load():
            if self.mgr is None:
                m = WorkbookManager(filepath)
            else:
                self.mgr.reload(filepath)
                m = self.mgr
            if saved_sheet and saved_sheet in m.wb.sheetnames:
                first_sn = saved_sheet
            else:
                first_sn = "Portage Bill" if "Portage Bill" in m.wb.sheetnames else m.wb.sheetnames[0]
            m.get_sheet_meta(first_sn)
            m.get_live_kpi_summary()
            return ("OK", m)

        self._load_worker = BackgroundTaskWorker(_do_load)
        self._load_worker.finished_ok.connect(self._on_async_load_done)
        self._load_worker.failed.connect(self._on_async_load_failed)
        self._load_worker.start()

    def _on_async_load_done(self, _status, loaded_mgr):
        if loaded_mgr:
            self.mgr = loaded_mgr
        self._populate_workbook_ui()
        if self.mgr:
            self._remember_last_file(self.mgr.filepath)
        self._update_title()
        self.dataChanged.emit()

    def _on_async_load_failed(self, err: str):
        QMessageBox.critical(self, "Load Error", f"Failed to load Excel workbook:\n{err}")

    def _on_sheet_layout_resized(self, sheet_name: str, kind: str, idx_1based: int, base_size: int):
        if kind == "col":
            self._sheet_col_widths.setdefault(sheet_name, {})[str(idx_1based)] = base_size
        else:
            self._sheet_row_heights.setdefault(sheet_name, {})[str(idx_1based)] = base_size
        self._schedule_session_save()

    def _ensure_sheet_view(self, sheet_name: str):
        """LAZY SHEET CREATION: Build SheetMetadata + QTableView ONLY when clicked (~30 ms)!"""
        if sheet_name in self.views:
            return self.views[sheet_name]

        # Apply any user-saved custom column widths / row heights for this sheet before creating view
        meta = self.mgr.get_sheet_meta(sheet_name)
        for ck, cw in self._sheet_col_widths.get(sheet_name, {}).items():
            try:
                c_i = int(ck)
                if 1 <= c_i <= meta.max_col and meta.col_widths.get(c_i, 1) > 0:
                    meta.col_widths[c_i] = max(20, min(600, int(cw)))
            except Exception:
                pass
        for rk, rh in self._sheet_row_heights.get(sheet_name, {}).items():
            try:
                r_i = int(rk)
                if 1 <= r_i <= meta.max_row and meta.row_heights.get(r_i, 1) > 0:
                    meta.row_heights[r_i] = max(14, min(300, int(rh)))
            except Exception:
                pass

        model = ExcelSheetModel(self.mgr, sheet_name, lambda: self.chk_highlight.isChecked())
        model.cell_edited.connect(self._on_cell_edited)
        view = ExcelSheetView(self.mgr, sheet_name, model, lambda: self.chk_highlight.isChecked())
        view.status_notice.connect(lambda m: self.status.showMessage(m, 4000))
        view.zoom_wheel_step.connect(self._on_zoom_wheel)
        view.layout_resized.connect(self._on_sheet_layout_resized)
        view.selectionModel().currentChanged.connect(
            lambda cur, _prev, s=sheet_name: self._on_cell_selected(s, cur)
        )
        view.selectionModel().selectionChanged.connect(
            lambda _sel, _desel, s=sheet_name: self._update_selection_stats(s)
        )
        view.verticalScrollBar().valueChanged.connect(lambda _v: self._schedule_session_save())
        view.horizontalScrollBar().valueChanged.connect(lambda _v: self._schedule_session_save())

        target_zoom = self._sheet_zooms.get(sheet_name, self.zoom_pct)
        if abs(view._applied_zoom - (target_zoom / 100.0)) > 0.005:
            view.apply_zoom(target_zoom / 100.0)
        self.models[sheet_name] = model
        self.views[sheet_name] = view
        self.stack.addWidget(view)
        return view

    def _refresh_kpi_strip(self):
        if not self.mgr or not self.kpi_strip.isVisible():
            return
        k = self.mgr.get_live_kpi_summary()
        self.kpi_labels["period"].setText(k["period"])
        self.kpi_labels["total_earnings"].setText(f"$ {k['total_earnings']:,.2f}")
        self.kpi_labels["home_allotment"].setText(f"$ {k['home_allotment']:,.2f}")
        self.kpi_labels["bond_rob"].setText(f"$ {k['bond_rob']:,.2f}")
        self.kpi_labels["vict_rate"].setText(f"$ {k['vict_rate']:.2f} / day")
        self.kpi_labels["mca_vridhi"].setText(f"$ {k['mca_vridhi']:,.2f}")

    def _on_toggle_kpi(self):
        vis = not self.kpi_strip.isVisible()
        self.kpi_strip.setVisible(vis)
        if vis:
            self._refresh_kpi_strip()
        self._schedule_session_save()

    def _update_selection_stats(self, sheet_name: str):
        view = self.views.get(sheet_name)
        if not view or not self.mgr:
            return
        indexes = view.selectedIndexes()
        if len(indexes) <= 1:
            self.lbl_sel_stats.setText("")
            return
        nums = []
        non_empty = 0
        for idx in indexes:
            r, c = idx.row() + 1, idx.column() + 1
            v = self.mgr.evaluator.get_value(sheet_name, r, c)
            if v is not None and v != "":
                non_empty += 1
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                nums.append(float(v))
        if nums:
            total = sum(nums)
            avg = total / len(nums)
            self.lbl_sel_stats.setText(f"Count: {non_empty}   |   Avg: {avg:,.2f}   |   Sum: {total:,.2f}")
        elif non_empty > 0:
            self.lbl_sel_stats.setText(f"Count: {non_empty}")
        else:
            self.lbl_sel_stats.setText("")

    def _populate_workbook_ui(self):
        for i in range(self.stack.count() - 1, -1, -1):
            w = self.stack.widget(i)
            if w is not self.loading_page:
                self.stack.removeWidget(w)
                w.deleteLater()
        while self.sb_list_lay.count() > 0:
            item = self.sb_list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.models.clear()
        self.views.clear()
        self.sidebar_buttons.clear()

        placed = set()
        for grp_title, entries in SIDEBAR_GROUPS:
            present = [(sn, lbl) for sn, lbl in entries if sn in self.mgr.wb.sheetnames]
            if not present:
                continue
            g_lbl = QLabel(grp_title)
            g_lbl.setStyleSheet("color: #64748B; font-size: 7.5pt; font-weight: 700; padding: 10px 8px 3px 8px; background: transparent;")
            self.sb_list_lay.addWidget(g_lbl)
            for sn, disp_lbl in present:
                self._add_sidebar_button(sn, disp_lbl)
                placed.add(sn)

        extras = [sn for sn in self.mgr.wb.sheetnames if sn not in placed]
        if extras:
            g_lbl = QLabel("OTHER SHEETS")
            g_lbl.setStyleSheet("color: #64748B; font-size: 7.5pt; font-weight: 700; padding: 10px 8px 3px 8px; background: transparent;")
            self.sb_list_lay.addWidget(g_lbl)
            for sn in extras:
                self._add_sidebar_button(sn, sn.strip())

        self.sb_list_lay.addStretch()

        saved_active = self._load_workbook_session_state(self.mgr.filepath)
        if saved_active and saved_active in self.mgr.wb.sheetnames:
            default_sn = saved_active
        else:
            default_sn = "Portage Bill" if "Portage Bill" in self.mgr.wb.sheetnames else self.mgr.wb.sheetnames[0]
        self.btn_rollover.setEnabled(self.mgr.can_rollover())
        self.btn_prev_month.setEnabled(self.mgr.can_rollover())
        self._refresh_kpi_strip()
        self.switch_sheet(default_sn)

    def _add_sidebar_button(self, sheet_name: str, display_label: str):
        btn = QPushButton(f"  {display_label}")
        btn.setCursor(Qt.PointingHandCursor)
        tab_col = self.mgr.get_tab_color(sheet_name) or "#38BDF8"
        btn.setIcon(make_dot_icon(tab_col))
        btn.setStyleSheet(self._sidebar_btn_style(False))
        btn.clicked.connect(lambda _=False, s=sheet_name: self.switch_sheet(s))
        self.sb_list_lay.addWidget(btn)
        self.sidebar_buttons[sheet_name] = btn

    @staticmethod
    def _sidebar_btn_style(active: bool) -> str:
        if active:
            return (
                "QPushButton { text-align: left; background-color: #1E3A8A; color: #FFFFFF; "
                "font-weight: 700; font-size: 8.5pt; border: none; border-left: 3px solid #38BDF8; "
                "border-radius: 5px; padding: 6px 8px; }"
            )
        return (
            "QPushButton { text-align: left; background-color: transparent; color: #CBD5E1; "
            "font-weight: 500; font-size: 8.5pt; border: none; border-left: 3px solid transparent; "
            "border-radius: 5px; padding: 6px 8px; }"
            "QPushButton:hover { background-color: #1E293B; color: #FFFFFF; }"
        )

    def switch_sheet(self, sheet_name: str):
        if not self.mgr or sheet_name not in self.mgr.wb.sheetnames:
            return
        self.current_sheet = sheet_name
        view = self._ensure_sheet_view(sheet_name)
        model = self.models[sheet_name]

        if model._needs_refresh:
            model.flush_refresh()

        # Restore this sheet's saved zoom % (or fall back to current zoom)
        sheet_z = self._sheet_zooms.get(sheet_name, self.zoom_pct)
        self.zoom_pct = sheet_z
        self.cb_zoom.blockSignals(True)
        self.cb_zoom.setCurrentText(f"{sheet_z}%")
        self.cb_zoom.blockSignals(False)
        if abs(view._applied_zoom - (sheet_z / 100.0)) > 0.005:
            view.apply_zoom(sheet_z / 100.0)

        self.stack.setCurrentWidget(view)
        self.lbl_sel_stats.setText("")

        for sn, btn in self.sidebar_buttons.items():
            btn.setStyleSheet(self._sidebar_btn_style(sn == sheet_name))

        # Show/hide contextual Salary Slip crew bar
        is_ss = (sheet_name == "SALARY SLIP")
        self.slip_bar.setVisible(is_ss)
        if is_ss:
            self._refresh_salary_slip_dropdown()
            self._apply_salary_slip_filter()

        # Restore saved cell & scroll position the first time this sheet opens in this session
        if sheet_name not in self._restored_sheets:
            self._restored_sheets.add(sheet_name)
            saved_cell = self._sheet_cells.get(sheet_name)
            if saved_cell and len(saved_cell) == 2:
                sr = max(1, min(model.rowCount(), int(saved_cell[0])))
                sc = max(1, min(model.columnCount(), int(saved_cell[1])))
                view.setCurrentIndex(model.index(sr - 1, sc - 1))
            saved_scroll = self._sheet_scrolls.get(sheet_name)
            if saved_scroll and len(saved_scroll) == 2 and not (is_ss and not self.chk_show_all_slips.isChecked()):
                vs, hs = int(saved_scroll[0]), int(saved_scroll[1])
                QTimer.singleShot(
                    0,
                    lambda v=view, y=vs, x=hs: (
                        v.verticalScrollBar().setValue(y),
                        v.horizontalScrollBar().setValue(x),
                    ),
                )

        cur = view.currentIndex()
        if not cur.isValid():
            cur = model.index(0, 0)
        self._on_cell_selected(sheet_name, cur)
        self._schedule_session_save()

        f_cnt = sum(1 for (s, _, _) in self.mgr.evaluator.formula_map if s == sheet_name)
        self.status.showMessage(f"{sheet_name.strip()}  |  {f_cnt} protected formulas  |  Zoom {sheet_z}%  |  Ready")

    def _refresh_salary_slip_dropdown(self):
        self._crew_slips = self.mgr.get_salary_slip_crew_list()
        self.cb_slip_crew.blockSignals(True)
        prev = self.cb_slip_crew.currentIndex()
        self.cb_slip_crew.clear()
        for _, label, _, _ in self._crew_slips:
            self.cb_slip_crew.addItem(label)
        if self._crew_slips:
            saved_idx = int(self._session_data.get("ui", {}).get("salary_slip_index", 0))
            target_idx = prev if 0 <= prev < len(self._crew_slips) else (saved_idx if 0 <= saved_idx < len(self._crew_slips) else 0)
            self.cb_slip_crew.setCurrentIndex(target_idx)
        self.cb_slip_crew.blockSignals(False)

    def _step_salary_slip(self, delta: int):
        if not self._crew_slips:
            return
        nxt = max(0, min(len(self._crew_slips) - 1, self.cb_slip_crew.currentIndex() + delta))
        self.cb_slip_crew.setCurrentIndex(nxt)

    def _apply_salary_slip_filter(self):
        if "SALARY SLIP" not in self.views or not self._crew_slips:
            return
        view = self.views["SALARY SLIP"]
        meta = self.mgr.get_sheet_meta("SALARY SLIP")
        show_all = self.chk_show_all_slips.isChecked()
        idx = max(0, self.cb_slip_crew.currentIndex())
        _, _, r_start, r_end = self._crew_slips[idx]

        view._applying_zoom = True
        view.setUpdatesEnabled(False)
        for r in range(1, meta.max_row + 1):
            base_hidden = (meta.row_heights.get(r, 25) == 0)
            if show_all:
                view.setRowHidden(r - 1, base_hidden)
            else:
                view.setRowHidden(r - 1, base_hidden or not (r_start <= r <= r_end))
        view.setUpdatesEnabled(True)
        view._applying_zoom = False
        if not show_all:
            view.scrollTo(self.models["SALARY SLIP"].index(r_start - 1, 0), QAbstractItemView.PositionAtTop)
        self._schedule_session_save()

    def _update_title(self):
        mark = " • Unsaved" if self.mgr.dirty else ""
        self.setWindowTitle(f"{APP_TITLE} — {os.path.basename(self.mgr.filepath)}{mark}")
        self.btn_save.setText("Save *" if self.mgr.dirty else "Save")

    def _on_cell_selected(self, sheet_name: str, index: QModelIndex):
        if not index.isValid():
            return
        r, c = index.row() + 1, index.column() + 1
        self.lbl_coord.setText(f"{sheet_name.strip()}!{get_column_letter(c)}{r}")
        meta = self.mgr.get_sheet_meta(sheet_name)

        if self.mgr.is_editable_formula_cell(sheet_name, r, c):
            self.lbl_badge.setText("DAYS (FORMULA)")
            self.lbl_badge.setStyleSheet("background: #FEF3C7; color: #92400E; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8pt;")
            self.ed_formula.setReadOnly(False)
            self.ed_formula.setText(self.mgr.get_edit_value(sheet_name, r, c))
            self.ed_formula.setStyleSheet("QLineEdit { background: #FFFBEB; color: #0F172A; border: 1px solid #F59E0B; border-radius: 4px; padding: 3px 8px; font-family: Consolas; font-size: 9.5pt; }")
        elif self.mgr.is_locked_formula(sheet_name, r, c):
            self.lbl_badge.setText("LOCKED FORMULA")
            self.lbl_badge.setStyleSheet("background: #FEE2E2; color: #991B1B; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8pt;")
            self.ed_formula.setReadOnly(True)
            self.ed_formula.setText(self.mgr.get_formula(sheet_name, r, c) or "")
            self.ed_formula.setStyleSheet("QLineEdit { background: #F1F5F9; color: #1D4ED8; border: 1px solid #CBD5E1; border-radius: 4px; padding: 3px 8px; font-family: Consolas; font-size: 9.5pt; }")
        elif (r, c) in meta.merged_slaves:
            self.lbl_badge.setText("MERGED")
            self.lbl_badge.setStyleSheet("background: #E2E8F0; color: #475569; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8pt;")
            self.ed_formula.setReadOnly(True)
            self.ed_formula.setText("")
        else:
            is_dd = (r, c) in meta.dropdowns
            self.lbl_badge.setText("DROPDOWN" if is_dd else "EDITABLE INPUT")
            self.lbl_badge.setStyleSheet("background: #DCFCE7; color: #166534; border-radius: 4px; padding: 3px 6px; font-weight: 700; font-size: 8pt;")
            self.ed_formula.setReadOnly(False)
            self.ed_formula.setText(self.mgr.get_edit_value(sheet_name, r, c))
            self.ed_formula.setStyleSheet("QLineEdit { background: #FFFFFF; color: #0F172A; border: 1px solid #22C55E; border-radius: 4px; padding: 3px 8px; font-family: Consolas; font-size: 9.5pt; }")

    def _on_formula_bar_commit(self):
        if self.ed_formula.isReadOnly() or not self.current_sheet:
            return
        view = self.views[self.current_sheet]
        cur = view.currentIndex()
        if cur.isValid():
            self.models[self.current_sheet].setData(cur, self.ed_formula.text(), Qt.EditRole)

    def _on_cell_edited(self, sheet_name: str, row: int, col: int):
        # ZERO-LAG UPDATE:
        # 1. Mark all other sheets dirty (they refresh lazily only if clicked)
        # 2. Refresh ONLY the currently visible sheet immediately (< 5 ms!)
        for sn, model in self.models.items():
            if sn == sheet_name:
                model.flush_refresh()
            else:
                model.mark_dirty()

        view = self.views.get(sheet_name)
        if view:
            self._on_cell_selected(sheet_name, view.currentIndex())

        self._refresh_kpi_strip()
        self._update_title()
        self.status.showMessage(f"Updated {sheet_name.strip()}!{get_column_letter(col)}{row} — Recalculated live.", 3000)

        # Restart 4-second debounced background auto-save (never blocks typing!)
        self.autosave_timer.start()

    def _trigger_background_autosave(self):
        if not self.mgr.dirty:
            return
        if self._save_worker is not None and self._save_worker.isRunning():
            self.autosave_timer.start()
            return
        self._save_worker = BackgroundTaskWorker(lambda: (self.mgr.save() or "Auto-saved", ""))
        self._save_worker.finished_ok.connect(self._on_bg_save_ok)
        self._save_worker.failed.connect(lambda err: self.status.showMessage("Auto-save skipped (close file in Excel to save).", 4000))
        self._save_worker.start()

    def _on_bg_save_ok(self, _msg, _p):
        self._update_title()
        self.status.showMessage("Auto-saved in background.", 2500)
        self.dataChanged.emit()

    def _on_toggle_highlight(self, _checked: bool):
        if self.current_sheet:
            self.models[self.current_sheet].flush_refresh()
            self.views[self.current_sheet].viewport().update()
        self._schedule_session_save()

    def _on_zoom_wheel(self, delta_pct: int):
        new_pct = max(25, min(200, self.zoom_pct + delta_pct))
        self.cb_zoom.setCurrentText(f"{new_pct}%")

    def on_fit_width(self):
        if not self.current_sheet or self.current_sheet not in self.views:
            return
        pct = self.views[self.current_sheet].compute_fit_width_pct()
        self.cb_zoom.setCurrentText(f"{pct}%")

    def _on_zoom_changed(self, txt: str):
        clean = txt.replace("%", "").strip()
        if not clean.isdigit():
            return
        pct = int(clean)
        if pct < 25 or pct > 200:
            return
        self.zoom_pct = pct
        scale = pct / 100.0
        if self.current_sheet:
            self._sheet_zooms[self.current_sheet] = pct
        # INSTANT LAZY ZOOM: resize ONLY active sheet (< 8 ms)!
        if self.current_sheet and self.current_sheet in self.views:
            self.views[self.current_sheet].apply_zoom(scale)
            if self.current_sheet == "SALARY SLIP":
                self._apply_salary_slip_filter()
        self._schedule_session_save()

    def on_find_next(self):
        query = self.ed_search.text().strip().lower()
        if not query or not self.current_sheet:
            return
        sn = self.current_sheet
        meta = self.mgr.get_sheet_meta(sn)
        view = self.views[sn]
        cur = view.currentIndex()
        start_r = cur.row() + 1 if cur.isValid() else 1
        start_c = cur.column() + 1 if cur.isValid() else 0

        coords = [(r, c) for r in range(1, meta.max_row + 1) for c in range(1, meta.max_col + 1)]
        start_idx = 0
        for i, (r, c) in enumerate(coords):
            if (r > start_r) or (r == start_r and c > start_c):
                start_idx = i
                break
        for r, c in coords[start_idx:] + coords[:start_idx]:
            if query in self.mgr.get_display_value(sn, r, c).lower():
                idx = self.models[sn].index(r - 1, c - 1)
                view.setCurrentIndex(idx)
                view.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                self.status.showMessage(f"Found '{query}' at {sn.strip()}!{get_column_letter(c)}{r}", 4000)
                return
        self.status.showMessage(f"'{query}' not found on {sn.strip()}.", 4000)

    # =========================================================================
    # FILE, ROLLOVER & EXPORT ACTIONS
    # =========================================================================
    def on_open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Excel Workbook", DEFAULT_WORK_DIR, "Excel Files (*.xlsx)")
        if not path:
            return
        self._load_workbook_async(path)

    def on_save_manual(self):
        if not self.mgr:
            return
        self.autosave_timer.stop()
        try:
            self.mgr.save()
            self._remember_last_file(self.mgr.filepath)
            self._update_title()
            self.status.showMessage(f"Saved: {self.mgr.filepath}", 3500)
        except PermissionError:
            QMessageBox.warning(self, "File Open in Excel", "Please close this file in Microsoft Excel first, then press Save again.")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", str(e))

    def on_open_in_excel(self):
        if not self.mgr:
            return
        self.autosave_timer.stop()
        try:
            self.mgr.save()
            self._update_title()
        except Exception:
            pass
        open_os_path(self.mgr.filepath)

    def on_previous_month(self):
        if not self.mgr:
            return
        if not self.mgr.can_rollover():
            return
        self.autosave_timer.stop()
        # Save current work safely before switching
        if self.mgr and self.mgr.dirty:
            try:
                self.mgr.save()
            except Exception:
                pass
        info = self.mgr.find_previous_month_files(DEFAULT_WORK_DIR)
        dlg = PreviousMonthDialog(info, self)
        if dlg.exec() != QDialog.Accepted:
            return

        if dlg.action == "open_file" and dlg.selected_path:
            try:
                self._save_full_session_state()
                self.mgr.reload(dlg.selected_path)
                self._remember_last_file(self.mgr.filepath)
                self._populate_workbook_ui()
                self._update_title()
                self.status.showMessage(f"Switched to previous month file: {os.path.basename(dlg.selected_path)}", 5000)
            except Exception as e:
                QMessageBox.critical(self, "Open Error", str(e))
        elif dlg.action == "browse":
            self.on_open_file()
        elif dlg.action == "step_date":
            prev_str = info["prev_dt"].strftime("%d %b %Y")
            ans = QMessageBox.question(
                self,
                "Confirm Date Step Back",
                f"Step current workbook date (Portage Bill!B5) back to {prev_str}?\n\n"
                "All 20 linked sheet date headers, MANDAYS, and HRA start dates will update automatically.",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
            try:
                new_dt = self.mgr.step_to_previous_month_date()
                for sn, m in self.models.items():
                    if sn == self.current_sheet:
                        m.flush_refresh()
                    else:
                        m.mark_dirty()
                if self.current_sheet:
                    v = self.views[self.current_sheet]
                    self._on_cell_selected(self.current_sheet, v.currentIndex())
                self._refresh_kpi_strip()
                self._update_title()
                self.autosave_timer.start()
                self.status.showMessage(f"Stepped workbook date back to {new_dt.strftime('%Y-%m-%d')} — All 20 sheets synced.", 5000)
            except Exception as e:
                QMessageBox.critical(self, "Previous Month Error", str(e))

    def on_import_excel_data(self):
        if not self.mgr:
            return
        src_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Excel File to Input Data From (.xlsx)",
            DEFAULT_WORK_DIR,
            "Excel Files (*.xlsx)",
        )
        if not src_path:
            return
        if os.path.abspath(src_path).lower() == os.path.abspath(self.mgr.filepath).lower():
            QMessageBox.information(self, "Same File", "The selected file is already the active workbook.")
            return

        dlg = ImportExcelDataDialog(self.mgr, self.current_sheet or self.mgr.wb.sheetnames[0], src_path, self)
        if dlg.exec() != QDialog.Accepted:
            return
        cfg = dlg.get_config()
        if not cfg["mappings"]:
            QMessageBox.warning(self, "No Sheets Selected", "Please select at least one sheet to import data from.")
            return

        self.autosave_timer.stop()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = self.mgr.import_data_from_excel(
                cfg["src_path"],
                cfg["mappings"],
                non_empty_only=cfg["non_empty_only"],
                read_calculated_values=cfg["read_calculated_values"],
            )
            for sn, model in self.models.items():
                if sn == self.current_sheet:
                    model.flush_refresh()
                else:
                    model.mark_dirty()
            if self.current_sheet == "SALARY SLIP":
                self._refresh_salary_slip_dropdown()
                self._apply_salary_slip_filter()
            elif self.current_sheet:
                self._on_cell_selected(self.current_sheet, self.views[self.current_sheet].currentIndex())
            self._refresh_kpi_strip()
            self._update_title()
            self.autosave_timer.start()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Import Error", str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()

        detail_lines = "\n".join(f"  - {sn}: {cnt} cell(s)" for sn, cnt in res["sheets_updated"][:12])
        if len(res["sheets_updated"]) > 12:
            detail_lines += f"\n  ... and {len(res['sheets_updated']) - 12} more sheet(s)"
        QMessageBox.information(
            self,
            "Data Import Completed",
            f"Imported {res['imported_cells']:,} input cell(s) from:\n{os.path.basename(cfg['src_path'])}\n\n"
            f"Protected Formula Cells Skipped: {res['skipped_formulas']:,} (100% intact)\n"
            f"Sheets Updated:\n{detail_lines or '  (No changes needed)'}",
        )
        self.status.showMessage(
            f"Imported {res['imported_cells']:,} cell(s) — Protected {res['skipped_formulas']:,} formulas — All 20 sheets recalculated.",
            6000,
        )

    def on_import_pdf_purchase(self):
        if not self.mgr:
            return
        pdf_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Provision / Bond Store Supplier Invoice PDF (.pdf)",
            DEFAULT_WORK_DIR,
            "PDF Files (*.pdf)",
        )
        if not pdf_path:
            return

        # Smart default target based on which sheet the user is currently viewing
        default_mode = "auto"
        if self.current_sheet == "Bond Store Summary":
            default_mode = "bond"
        elif self.current_sheet == " PROVISION":
            default_mode = "provision"

        dlg = ImportPdfPurchaseDialog(self.mgr, pdf_path, default_mode=default_mode, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        cfg = dlg.get_entries()
        if not cfg["entries"]:
            QMessageBox.information(self, "Nothing Selected", "No items were checked for import.")
            return

        self.autosave_timer.stop()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = self.mgr.apply_pdf_purchases(
                cfg["entries"],
                add_mode=cfg["add_mode"],
                bond_discount_mode=cfg["bond_discount_mode"],
                prov_discount_factor=cfg["prov_discount_factor"],
                source_pdf_name=dlg.pdf_path,
            )
            # If PROVISION expanded with new rows, rebuild its model/view so new rows appear immediately!
            if res.get("prov_expanded_count", 0) > 0 and " PROVISION" in self.views:
                old_v = self.views.pop(" PROVISION")
                self.models.pop(" PROVISION", None)
                self.stack.removeWidget(old_v)
                old_v.deleteLater()
                if self.current_sheet == " PROVISION":
                    self.switch_sheet(" PROVISION")

            for sn, model in self.models.items():
                if sn == self.current_sheet:
                    model.flush_refresh()
                else:
                    model.mark_dirty()
            if self.current_sheet and self.current_sheet in self.views:
                self._on_cell_selected(self.current_sheet, self.views[self.current_sheet].currentIndex())
            self._refresh_kpi_strip()
            self._update_title()
            self.autosave_timer.start()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "PDF Import Error", str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()

        b_cnt = len(res["bond_updated"])
        p_cnt = len(res["prov_updated"])
        skip_cnt = len(res["skipped"])
        mode_txt = "Added to existing purchases" if cfg["add_mode"] else "Replaced existing purchases"

        exp_cnt = res.get("prov_expanded_count", 0)
        hist_now = self.mgr.get_pdf_import_history()
        last_b = hist_now[-1] if hist_now else {}
        added_bond_usd = float(last_b.get("total_bond_usd", 0.0))
        added_prov_usd = float(last_b.get("total_prov_usd", 0.0))
        msg = (
            f"PDF Invoice applied successfully ({mode_txt})!\n\n"
            f"  • Bond Store Summary updated : {b_cnt} item(s)  (USD {added_bond_usd:,.2f})\n"
            f"  • Provision Stock updated    : {p_cnt} item(s)  (USD {added_prov_usd:,.2f})\n"
            f"  • Combined Software Total    : USD {added_bond_usd + added_prov_usd:,.2f}\n"
        )
        if exp_cnt:
            msg += f"  • New Provision rows added   : {exp_cnt} row(s) (VICT STATEMENT auto-synced)\n"
        if skip_cnt:
            msg += f"  • Skipped                    : {skip_cnt} item(s)\n"
        msg += "\nAll linked sheets (Crew Account, Owner/Chrtr Account, Victualling Statement) recalculated automatically."
        QMessageBox.information(self, "PDF Purchase Import Completed", msg)
        self.status.showMessage(
            f"PDF Imported: {b_cnt} Bond Store & {p_cnt} Provision item(s) updated — All 20 sheets synced.",
            6000,
        )

    def on_delete_pdf_data(self):
        if not self.mgr:
            return
        dlg = DeletePdfDataDialog(self.mgr, self)
        if dlg.exec() != QDialog.Accepted or not dlg.action:
            return

        self.autosave_timer.stop()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        rows_removed = 0
        try:
            if dlg.action == "delete_one":
                res = self.mgr.delete_pdf_import_batch(dlg.selected_batch_id)
                rows_removed = res.get("prov_rows_removed", 0)
                summary_msg = (
                    f"Removed ALL data from PDF: {res['pdf_name']}\n\n"
                    f"  • Bond Store items reverted  : {res['bond_reverted']}\n"
                    f"  • Provision items reverted   : {res['prov_reverted']}\n"
                    f"  • Expanded rows removed      : {rows_removed}\n\n"
                    "All 20 sheets recalculated cleanly."
                )
            elif dlg.action == "delete_all":
                res = self.mgr.delete_all_pdf_imports()
                rows_removed = res.get("prov_rows_removed", 0)
                summary_msg = (
                    f"Removed ALL data from {res['batches_deleted']} imported PDF file(s)!\n\n"
                    f"  • Bond Store items reverted  : {res['bond_reverted']}\n"
                    f"  • Provision items reverted   : {res['prov_reverted']}\n"
                    f"  • Expanded rows removed      : {rows_removed}\n\n"
                    "All 20 sheets recalculated cleanly."
                )
            else:
                res = self.mgr.clear_all_monthly_purchases(**dlg.clear_opts)
                rows_removed = res.get("prov_rows_removed", 0)
                summary_msg = (
                    "Cleared monthly purchase data cleanly!\n\n"
                    f"  • Provision rows cleared     : {res['prov_cleared']}\n"
                    f"  • Bond Store rows cleared    : {res['bond_cleared']}\n"
                    f"  • Extra expanded rows removed: {rows_removed}\n\n"
                    "Opening Balances and all Excel formulas remain intact."
                )

            # Rebuild PROVISION view if expanded rows were removed
            if rows_removed > 0 and " PROVISION" in self.views:
                old_v = self.views.pop(" PROVISION")
                self.models.pop(" PROVISION", None)
                self.stack.removeWidget(old_v)
                old_v.deleteLater()
                if self.current_sheet == " PROVISION":
                    self.switch_sheet(" PROVISION")

            for sn, model in self.models.items():
                if sn == self.current_sheet:
                    model.flush_refresh()
                else:
                    model.mark_dirty()

            if self.current_sheet and self.current_sheet in self.views:
                self._on_cell_selected(self.current_sheet, self.views[self.current_sheet].currentIndex())
            self._refresh_kpi_strip()
            self._update_title()
            self.autosave_timer.start()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Delete PDF Data Error", str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()

        QMessageBox.information(self, "PDF Data Removed", summary_msg)
        self.status.showMessage("PDF data deleted — All 20 sheets recalculated cleanly.", 6000)

    def on_rollover_month(self):
        if not self.mgr:
            return
        if not self.mgr.can_rollover():
            return
        self.autosave_timer.stop()
        # Always save current month safely before switching or rolling over
        if self.mgr.dirty:
            try:
                self.mgr.save()
            except Exception:
                pass

        info = self.mgr.find_next_month_files(DEFAULT_WORK_DIR)
        nxt_label = info["next_dt"].strftime("%b %Y").upper()

        # CASE 1: Next month's file ALREADY EXISTS -> NEVER silently overwrite! Show safe NextMonthDialog!
        if info["exact_matches"]:
            dlg = NextMonthDialog(info, self)
            if dlg.exec() != QDialog.Accepted or not dlg.action:
                return

            if dlg.action == "open_existing" and dlg.selected_path:
                try:
                    self._save_full_session_state()
                    self.mgr.reload(dlg.selected_path)
                    self._remember_last_file(self.mgr.filepath)
                    self._populate_workbook_ui()
                    self._update_title()
                    self.status.showMessage(f"Opened existing {nxt_label} file (all data preserved): {os.path.basename(dlg.selected_path)}", 5000)
                except Exception as e:
                    QMessageBox.critical(self, "Open Error", str(e))
                return

            if dlg.action == "sync_opening" and dlg.selected_path:
                self._save_full_session_state()
                QApplication.setOverrideCursor(Qt.WaitCursor)
                try:
                    res = self.mgr.sync_opening_balances_to_existing_next_month(dlg.selected_path, DEFAULT_WORK_DIR)
                    self._remember_last_file(self.mgr.filepath)
                    self._populate_workbook_ui()
                    self._update_title()
                except Exception as e:
                    QApplication.restoreOverrideCursor()
                    QMessageBox.critical(self, "Sync Opening Balances Error", str(e))
                    return
                finally:
                    QApplication.restoreOverrideCursor()
                QMessageBox.information(
                    self,
                    "Opening Balances Synced (Data Preserved)",
                    f"Switched to {os.path.basename(res['target_path'])} and updated ONLY Opening Balances:\n\n"
                    f"  • Bond Store Opening ROB synced : {res['bond_synced']} row(s)\n"
                    f"  • Provision Opening ROB synced  : {res['prov_synced']} row(s)\n"
                    f"  • MCA Owner / Vridhi / Club ROB : Synced\n\n"
                    f"All your existing {nxt_label} purchases, PDF data, and payroll were kept 100% intact!\n"
                    f"Backup saved to: {os.path.basename(res['backup_path'])}",
                )
                self.status.showMessage(f"Synced Opening Balances into {nxt_label} — All {nxt_label} inputs preserved.", 6000)
                return

            # dlg.action == "fresh_rollover" -> already double-confirmed, proceed with auto-backup!
            try:
                arch, new_f, bak_f = self.mgr.rollover_next_month(DEFAULT_WORK_DIR)
                self._remember_last_file(new_f)
                self._populate_workbook_ui()
                self._update_title()
                bak_note = f"\n\nPrevious {nxt_label} file backed up safely to:\n{bak_f}" if bak_f else ""
                QMessageBox.information(self, "New Month Ready", f"Archived old month:\n{arch}\n\nActive new month file:\n{new_f}{bak_note}")
            except Exception as e:
                QMessageBox.critical(self, "Rollover Error", str(e))
            return

        # CASE 2: No file exists for next month yet -> ask confirmation & create fresh rollover
        ans = QMessageBox.question(
            self,
            f"Start {nxt_label} (Auto-Rollover)",
            f"Create new {nxt_label} workbook by rolling closing balances "
            f"(Bond Store, Provision, MCA Owner, MCA Vridhi, Club Account) from {info['cur_dt'].strftime('%b %Y').upper()}?\n\n"
            "All 20 active sheets, dates, and formulas will sync automatically.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        try:
            arch, new_f, _ = self.mgr.rollover_next_month(DEFAULT_WORK_DIR)
            self._remember_last_file(new_f)
            self._populate_workbook_ui()
            self._update_title()
            QMessageBox.information(self, "New Month Ready", f"Archived old month:\n{arch}\n\nActive new month file:\n{new_f}")
        except Exception as e:
            QMessageBox.critical(self, "Rollover Error", str(e))

    def _run_export(self, title: str, task_fn):
        self.autosave_timer.stop()
        dlg = QProgressDialog(f"{title}...\nPlease wait.", None, 0, 0, self)
        dlg.setWindowTitle("Exporting")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()

        self._worker = BackgroundTaskWorker(task_fn)

        def on_ok(msg, target):
            dlg.close()
            self._update_title()
            self.status.showMessage("Export completed.", 4000)
            res = QMessageBox.question(self, "Export Completed", f"{msg}\n\nOpen now?", QMessageBox.Yes | QMessageBox.No)
            if res == QMessageBox.Yes and target:
                open_os_path(target)

        def on_err(err):
            dlg.close()
            QMessageBox.critical(self, "Export Error", err)

        self._worker.finished_ok.connect(on_ok)
        self._worker.failed.connect(on_err)
        self._worker.start()

    def on_export_excel(self):
        if not self.mgr:
            return
        tag = self.mgr.get_workbook_tag()
        default_out = os.path.join(DEFAULT_EXPORT_DIR, f"MV_QUEEN_BAY_PORTAGE_BILL_{tag}.xlsx")
        dest, _ = QFileDialog.getSaveFileName(self, "Export Excel (.xlsx)", default_out, "Excel Workbook (*.xlsx)")
        if not dest:
            return

        def task():
            out_p, did_com = self.mgr.export_excel(dest, recalc_with_excel=True)
            note = "All 20 sheets recalculated via Microsoft Excel." if did_com else "All original formulas preserved."
            return f"Excel exported successfully:\n{out_p}\n\n{note}", out_p

        self._run_export("Exporting Excel (.xlsx)", task)

    def on_export_pdf(self):
        if not self.mgr:
            return
        tag = self.mgr.get_workbook_tag()
        dlg = ExportPdfDialog(
            self.mgr.wb.sheetnames,
            self.current_sheet or self.mgr.wb.sheetnames[0],
            DEFAULT_EXPORT_DIR,
            f"MV_QUEEN_BAY_PORTAGE_BILL_{tag}",
            self,
        )
        if dlg.exec() != QDialog.Accepted:
            return
        cfg = dlg.get_result()
        if not cfg["sheets"]:
            QMessageBox.warning(self, "No Sheets Selected", "Select at least one sheet to export.")
            return
        dest = os.path.join(cfg["dir"], f"{cfg['base']}_PDFs") if cfg["separate"] else os.path.join(cfg["dir"], f"{cfg['base']}.pdf")

        def task():
            files, eng = self.mgr.export_pdf(dest, cfg["sheets"], separate_files=cfg["separate"])
            target = dest if cfg["separate"] else files[0]
            return f"PDF exported ({len(files)} file(s))!\nEngine: {eng}\nSaved to:\n{target}", target

        self._run_export(f"Exporting {len(cfg['sheets'])} sheet(s) to PDF", task)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "session_save_timer"):
            self._schedule_session_save()

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "session_save_timer"):
            self._schedule_session_save()

    def _commit_pending_editor(self):
        """Commit any open in-cell editor or formula bar edit before closing or saving."""
        try:
            fw = QApplication.focusWidget()
            if fw is self.ed_formula and not self.ed_formula.isReadOnly():
                self._on_formula_bar_commit()
            elif self.current_sheet and self.current_sheet in self.views:
                view = self.views[self.current_sheet]
                if view.state() == QAbstractItemView.EditingState:
                    ed = view.focusWidget()
                    if ed is not None and ed is not view:
                        view.commitData(ed)
                        view.closeEditor(ed, QAbstractItemView.SubmitModelCache)
        except Exception:
            pass


    def save_now_from_host(self) -> bool:
        """Triggered by host Personal AI Studio Ctrl+S or tab switch."""
        try:
            self._commit_pending_editor()
        except Exception:
            pass
        if self.mgr and self.mgr.dirty:
            try:
                self.autosave_timer.stop()
                self.mgr.save()
                self._update_title()
            except Exception as exc:
                self.status.showMessage(f"Portage Bill save warning: {exc}", 4000)
                return False
        self._save_full_session_state()
        return True

    def flush_save_on_exit(self) -> bool:
        """Flush pending edits, wait for background save worker, and save workbook + session state."""
        from PySide6.QtGui import QCloseEvent
        ev = QCloseEvent()
        self.closeEvent(ev)
        return ev.isAccepted()

    def closeEvent(self, event):
        self.autosave_timer.stop()
        self.session_save_timer.stop()
        self._commit_pending_editor()

        # Wait cleanly for any active background save thread to finish first
        if self._save_worker is not None and self._save_worker.isRunning():
            self._save_worker.wait(8000)

        # Save ALL workbook edits reliably (never silently drop changes if Excel locked the file!)
        if self.mgr and self.mgr.dirty:
            while True:
                try:
                    self.mgr.save()
                    break
                except PermissionError:
                    box = QMessageBox(self)
                    box.setIcon(QMessageBox.Warning)
                    box.setWindowTitle("File Locked by Excel — Cannot Auto-Save")
                    box.setText(
                        f"Cannot save your latest changes to:\n{self.mgr.filepath}\n\n"
                        "Please close this file in Microsoft Excel, then click Retry."
                    )
                    b_retry = box.addButton("Retry Save", QMessageBox.AcceptRole)
                    b_saveas = box.addButton("Save As Copy...", QMessageBox.ActionRole)
                    b_cancel = box.addButton("Cancel Close", QMessageBox.RejectRole)
                    b_discard = box.addButton("Close Without Saving", QMessageBox.DestructiveRole)
                    box.exec()
                    clicked = box.clickedButton()
                    if clicked is b_retry:
                        continue
                    elif clicked is b_saveas:
                        dest, _ = QFileDialog.getSaveFileName(self, "Save Copy Before Closing", self.mgr.filepath, "Excel Workbook (*.xlsx)")
                        if dest:
                            try:
                                self.mgr.save(dest)
                                break
                            except Exception as e2:
                                QMessageBox.critical(self, "Save Error", str(e2))
                                continue
                        else:
                            continue
                    elif clicked is b_cancel:
                        event.ignore()
                        return
                    elif clicked is b_discard:
                        break
                except Exception as e:
                    ans = QMessageBox.warning(
                        self,
                        "Save Error on Exit",
                        f"Could not save workbook before closing:\n{e}\n\nClose anyway?",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    if ans != QMessageBox.Yes:
                        event.ignore()
                        return
                    break

        # Persist complete UI layout, window size/maximized state, per-sheet zoom/page size, scrollbars, cells, col/row sizes
        self._save_full_session_state()
        event.accept()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 9))
    app.setStyleSheet(FLUENT_APP_QSS)
    win = MainWindow()
    if getattr(win, "_start_maximized", False):
        win.showMaximized()
    else:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
