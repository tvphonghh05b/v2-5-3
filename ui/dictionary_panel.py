import os
import threading
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.dictionary_engine import BilingualDictionaryEngine
from core.doc_tools import translate_document_file


class _WordEditorDialog(QDialog):
    """Dialog to add or edit an English <-> Vietnamese dictionary entry."""

    def __init__(
        self,
        categories: List[str],
        existing: Optional[Dict[str, Any]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.existing = existing
        self.setWindowTitle("Sửa từ điển EN ↔ VI" if existing else "Thêm từ mới vào Từ điển EN ↔ VI")
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.le_en = QLineEdit(str(existing.get("en", "")) if existing else "")
        self.le_en.setPlaceholderText("Ví dụ: draft survey / turbocharger / algorithm")

        self.le_vi = QLineEdit(str(existing.get("vi", "")) if existing else "")
        self.le_vi.setPlaceholderText("Ví dụ: Giám định mớn nước / Tua-bin tăng áp")

        self.cb_pos = QComboBox()
        self.cb_pos.setEditable(True)
        for p in ("", "n.", "v.", "adj.", "adv.", "n./v.", "phr."):
            self.cb_pos.addItem(p)
        if existing:
            self.cb_pos.setCurrentText(str(existing.get("pos", "")))

        self.cb_cat = QComboBox()
        self.cb_cat.setEditable(True)
        for c in categories:
            self.cb_cat.addItem(c)
        if "Từ điển cá nhân" not in categories:
            self.cb_cat.addItem("Từ điển cá nhân")
        self.cb_cat.setCurrentText(str(existing.get("category", "Từ điển cá nhân")) if existing else "Từ điển cá nhân")

        self.txt_ex = QPlainTextEdit(str(existing.get("example", "")) if existing else "")
        self.txt_ex.setMaximumHeight(90)
        self.txt_ex.setPlaceholderText("Ví dụ câu sử dụng hoặc ghi chú kỹ thuật (tùy chọn)...")

        form.addRow("Tiếng Anh (English):", self.le_en)
        form.addRow("Tiếng Việt (Vietnamese):", self.le_vi)
        form.addRow("Từ loại (POS):", self.cb_pos)
        form.addRow("Chuyên ngành:", self.cb_cat)
        form.addRow("Ví dụ / Ghi chú:", self.txt_ex)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_ok(self) -> None:
        if not self.le_en.text().strip() or not self.le_vi.text().strip():
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập đầy đủ cả Tiếng Anh và Tiếng Việt.")
            return
        self.accept()


class _TranslateWorker(QThread):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        engine: BilingualDictionaryEngine,
        text: str,
        direction: str,
        settings: Dict[str, Any],
        provider_id: str,
    ):
        super().__init__()
        self.engine = engine
        self.text = text
        self.direction = direction
        self.settings = dict(settings)
        self.provider_id = provider_id

    def run(self) -> None:
        try:
            res = self.engine.translate_text(self.text, self.direction, self.settings, provider_id=self.provider_id)
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class _FileTranslateWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        in_path: str,
        out_path: str,
        direction: str,
        engine: BilingualDictionaryEngine,
        settings: Dict[str, Any],
        provider_id: str,
    ):
        super().__init__()
        self.in_path = in_path
        self.out_path = out_path
        self.direction = direction
        self.engine = engine
        self.settings = dict(settings)
        self.provider_id = provider_id
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            res = translate_document_file(
                self.in_path,
                self.out_path,
                direction=self.direction,
                dict_engine=self.engine,
                settings=self.settings,
                provider_id=self.provider_id,
                progress_cb=lambda c, t, m: self.progress.emit(c, t, m),
                cancel_event=self.cancel_event,
            )
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class DictionaryPanel(QWidget):
    """
    Bidirectional Offline English <-> Vietnamese Dictionary (with Vietnamese accent-insensitive search,
    bulk CSV/TXT/JSON/Excel import) + Hybrid AI/Offline Paragraph Translator.
    """

    def __init__(
        self,
        dict_engine: BilingualDictionaryEngine,
        settings_provider: Callable[[], Dict[str, Any]],
        parent=None,
    ):
        super().__init__(parent)
        self.dict_engine = dict_engine
        self._settings_provider = settings_provider
        self._results: List[Dict[str, Any]] = []
        self._trans_worker: Optional[_TranslateWorker] = None
        self._file_worker: Optional[_FileTranslateWorker] = None
        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # ---- TOP STATS & DICTIONARY MANAGEMENT BAR ----
        top_card = QFrame()
        top_card.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1px solid #BFDBFE; "
            "border-left: 5px solid #0284C7; border-radius: 5px; }"
        )
        tc_lay = QHBoxLayout(top_card)
        tc_lay.setContentsMargins(10, 6, 10, 6)
        tc_lay.setSpacing(8)

        self.lbl_stats = QLabel()
        self.lbl_stats.setStyleSheet("font-weight: bold; color: #0F172A; border: none;")

        btn_add = QPushButton("＋ Thêm từ")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.clicked.connect(self._on_add_word)

        btn_edit = QPushButton("Sửa")
        btn_edit.clicked.connect(self._on_edit_word)

        btn_del = QPushButton("Xóa")
        btn_del.clicked.connect(self._on_delete_word)

        btn_imp = QPushButton("＋ Nạp Từ điển ngoài")
        btn_imp.setObjectName("SaveBtn")
        btn_imp.setToolTip("Nhập bộ từ điển Anh-Việt lớn từ file ngoài vào SQLite Offline")
        btn_imp.clicked.connect(self._on_import_dict)

        btn_exp = QPushButton("Xuất CSV")
        btn_exp.clicked.connect(self._on_export_csv)

        tc_lay.addWidget(self.lbl_stats, 1)
        tc_lay.addWidget(btn_add)
        tc_lay.addWidget(btn_edit)
        tc_lay.addWidget(btn_del)
        tc_lay.addWidget(btn_imp)
        tc_lay.addWidget(btn_exp)
        root.addWidget(top_card)

        # ---- MAIN HORIZONTAL SPLITTER: LEFT DICTIONARY LOOKUP | RIGHT PARAGRAPH TRANSLATOR ----
        main_split = QSplitter(Qt.Orientation.Horizontal)

        # === LEFT PANE: INSTANT EN <-> VI DICTIONARY ===
        left_box = QGroupBox("Tra cứu Từ điển Anh ↔ Việt (Offline — hỗ trợ gõ tiếng Việt không dấu)")
        l_lay = QVBoxLayout(left_box)
        l_lay.setSpacing(6)

        search_row = QHBoxLayout()
        self.le_search = QLineEdit()
        self.le_search.setPlaceholderText("Gõ từ Tiếng Anh hoặc Tiếng Việt (vd: draft survey, kháng nghị, khang nghi, tua bin)...")
        self.le_search.textChanged.connect(self._run_search)

        self.cb_dir = QComboBox()
        self.cb_dir.setFixedWidth(138)
        self.cb_dir.addItem("Tự động (EN ↔ VI)", "auto")
        self.cb_dir.addItem("Anh → Việt (EN→VI)", "en_vi")
        self.cb_dir.addItem("Việt → Anh (VI→EN)", "vi_en")
        self.cb_dir.currentIndexChanged.connect(self._run_search)

        self.cb_cat = QComboBox()
        self.cb_cat.setFixedWidth(175)
        self.cb_cat.currentIndexChanged.connect(self._run_search)

        btn_clr = QPushButton("Xóa")
        btn_clr.setFixedWidth(52)
        btn_clr.clicked.connect(lambda: self.le_search.clear())

        search_row.addWidget(self.le_search, 1)
        search_row.addWidget(btn_clr)
        l_lay.addLayout(search_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.cb_dir.setMinimumWidth(130)
        self.cb_dir.setMaximumWidth(175)
        self.cb_cat.setMinimumWidth(150)
        filter_row.addWidget(QLabel("Chiều:"))
        filter_row.addWidget(self.cb_dir)
        filter_row.addWidget(QLabel("Nhóm:"))
        filter_row.addWidget(self.cb_cat, 1)
        l_lay.addLayout(filter_row)

        self.tbl = QTableWidget(0, 4)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setDefaultSectionSize(27)
        self.tbl.setHorizontalHeaderLabels(["English", "Tiếng Việt (Vietnamese)", "Loại", "Chuyên ngành"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 200)
        self.tbl.setColumnWidth(2, 52)
        self.tbl.setColumnWidth(3, 145)
        self.tbl.itemSelectionChanged.connect(self._on_word_selected)
        self.tbl.doubleClicked.connect(self._on_edit_word)
        l_lay.addWidget(self.tbl, 1)

        # Word Detail Card
        det_card = QFrame()
        det_card.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 5px; }"
        )
        d_lay = QVBoxLayout(det_card)
        d_lay.setContentsMargins(10, 8, 10, 8)
        d_lay.setSpacing(4)

        hdr_d = QHBoxLayout()
        self.lbl_det_en = QLabel("Chọn một từ trong danh sách để xem chi tiết")
        self.lbl_det_en.setStyleSheet("font-size: 11.5pt; font-weight: bold; color: #0F172A; border: none;")
        btn_copy_en = QPushButton("Copy EN")
        btn_copy_en.setFixedWidth(74)
        btn_copy_en.clicked.connect(lambda: self._copy_selected("en"))
        btn_copy_vi = QPushButton("Copy VI")
        btn_copy_vi.setFixedWidth(74)
        btn_copy_vi.clicked.connect(lambda: self._copy_selected("vi"))
        hdr_d.addWidget(self.lbl_det_en, 1)
        hdr_d.addWidget(btn_copy_en)
        hdr_d.addWidget(btn_copy_vi)
        d_lay.addLayout(hdr_d)

        self.lbl_det_vi = QLabel("")
        self.lbl_det_vi.setStyleSheet("font-size: 10.5pt; color: #0F766E; font-weight: 600; border: none;")
        self.lbl_det_vi.setWordWrap(True)
        self.lbl_det_ex = QLabel("")
        self.lbl_det_ex.setStyleSheet("font-size: 8.8pt; color: #475569; font-style: italic; border: none;")
        self.lbl_det_ex.setWordWrap(True)
        d_lay.addWidget(self.lbl_det_vi)
        d_lay.addWidget(self.lbl_det_ex)
        l_lay.addWidget(det_card)

        main_split.addWidget(left_box)

        # === RIGHT PANE: PARAGRAPH TRANSLATOR (EN <-> VI — ONLINE AI / OLLAMA / OFFLINE) ===
        right_box = QGroupBox("Dịch Đoạn Văn Anh ↔ Việt (AI + Từ điển Chuyên ngành Online & Offline)")
        r_lay = QVBoxLayout(right_box)
        r_lay.setSpacing(6)

        t_bar = QHBoxLayout()
        self.cb_trans_dir = QComboBox()
        self.cb_trans_dir.addItem("Tiếng Anh → Tiếng Việt (EN → VI)", "en_vi")
        self.cb_trans_dir.addItem("Tiếng Việt → Tiếng Anh (VI → EN)", "vi_en")

        btn_swap = QPushButton("⇄ Đảo chiều")
        btn_swap.setFixedWidth(96)
        btn_swap.clicked.connect(self._on_swap_translation)

        self.btn_trans_ai = QPushButton("Dịch (Auto AI / Offline)")
        self.btn_trans_ai.setObjectName("PrimaryBtn")
        self.btn_trans_ai.clicked.connect(lambda: self._on_translate(force_offline=False))

        self.btn_trans_off = QPushButton("Dịch Từ điển Offline")
        self.btn_trans_off.clicked.connect(lambda: self._on_translate(force_offline=True))

        t_bar.addWidget(self.cb_trans_dir, 1)
        t_bar.addWidget(btn_swap)
        r_lay.addLayout(t_bar)

        t_bar2 = QHBoxLayout()
        t_bar2.setSpacing(6)
        t_bar2.addWidget(self.btn_trans_ai, 1)
        t_bar2.addWidget(self.btn_trans_off)
        r_lay.addLayout(t_bar2)

        r_lay.addWidget(QLabel("Văn bản gốc (Source Text):"))
        self.txt_src = QPlainTextEdit()
        self.txt_src.setFont(QFont("Segoe UI", 9.6))
        self.txt_src.setPlaceholderText(
            "Dán câu hoặc đoạn văn Tiếng Anh / Tiếng Việt cần dịch (vd: đoạn thư kháng nghị LOP, email đại lý, hoặc tài liệu kỹ thuật máy móc)..."
        )
        r_lay.addWidget(self.txt_src, 1)

        out_hdr = QHBoxLayout()
        self.lbl_trans_meta = QLabel("Kết quả dịch (Translation Output):")
        self.lbl_trans_meta.setStyleSheet("font-weight: 600; color: #1B365D;")
        btn_copy_out = QPushButton("Copy bản dịch")
        btn_copy_out.clicked.connect(self._on_copy_translation)
        btn_clr_tr = QPushButton("Xóa khung dịch")
        btn_clr_tr.clicked.connect(lambda: (self.txt_src.clear(), self.txt_dst.clear()))
        out_hdr.addWidget(self.lbl_trans_meta, 1)
        out_hdr.addWidget(btn_copy_out)
        out_hdr.addWidget(btn_clr_tr)
        r_lay.addLayout(out_hdr)

        self.txt_dst = QPlainTextEdit()
        self.txt_dst.setReadOnly(True)
        self.txt_dst.setFont(QFont("Segoe UI", 9.6))
        self.txt_dst.setStyleSheet("QPlainTextEdit { background-color: #F8FAFC; }")
        r_lay.addWidget(self.txt_dst, 1)

        # Whole-File Translation Toolbar (.docx / .pdf / .xlsx / .txt / .md)
        ft_row = QHBoxLayout()
        self.btn_tr_file_ai = QPushButton("📄 Dịch nguyên File (AI)...")
        self.btn_tr_file_ai.setObjectName("SaveBtn")
        self.btn_tr_file_ai.setToolTip("Dịch toàn bộ tệp Word, PDF, Excel hoặc TXT giữ nguyên cấu trúc bảng/đoạn")
        self.btn_tr_file_ai.clicked.connect(lambda: self._on_translate_file(force_offline=False))

        self.btn_tr_file_off = QPushButton("Dịch File Offline")
        self.btn_tr_file_off.clicked.connect(lambda: self._on_translate_file(force_offline=True))

        self.btn_stop_file = QPushButton("Stop")
        self.btn_stop_file.setObjectName("DangerBtn")
        self.btn_stop_file.setVisible(False)
        self.btn_stop_file.clicked.connect(self._on_stop_file_translate)

        ft_row.addWidget(self.btn_tr_file_ai, 1)
        ft_row.addWidget(self.btn_tr_file_off)
        ft_row.addWidget(self.btn_stop_file)
        r_lay.addLayout(ft_row)

        self.pbar_file = QProgressBar()
        self.pbar_file.setVisible(False)
        self.pbar_file.setMaximumHeight(18)
        r_lay.addWidget(self.pbar_file)

        main_split.addWidget(right_box)
        main_split.setSizes([670, 520])
        root.addWidget(main_split, 1)

    # ---- REFRESH & SEARCH ----
    def refresh_all(self) -> None:
        stats = self.dict_engine.get_stats()
        self.lbl_stats.setText(
            f"Từ điển Anh ↔ Việt Offline:   {stats['total']:,} mục từ   "
            f"({stats['custom']:,} từ cá nhân/nhập ngoài)   —   Tra cứu tức thì không cần Internet"
        )
        cur_cat = self.cb_cat.currentText()
        cats = self.dict_engine.list_categories()
        self.cb_cat.blockSignals(True)
        self.cb_cat.clear()
        self.cb_cat.addItem("Tất cả (All)")
        for c in cats:
            self.cb_cat.addItem(c)
        if cur_cat:
            idx = self.cb_cat.findText(cur_cat)
            if idx >= 0:
                self.cb_cat.setCurrentIndex(idx)
        self.cb_cat.blockSignals(False)
        self._run_search()

    def _run_search(self) -> None:
        q = self.le_search.text().strip()
        d = str(self.cb_dir.currentData() or "auto")
        cat = self.cb_cat.currentText()
        self._results = self.dict_engine.search(q, direction=d, category=cat, limit=120)

        self.tbl.setRowCount(len(self._results))
        for ri, r in enumerate(self._results):
            self.tbl.setItem(ri, 0, QTableWidgetItem(str(r["en"])))
            self.tbl.setItem(ri, 1, QTableWidgetItem(str(r["vi"])))
            self.tbl.setItem(ri, 2, QTableWidgetItem(str(r.get("pos", ""))))
            self.tbl.setItem(ri, 3, QTableWidgetItem(str(r.get("category", ""))))

        if self._results:
            self.tbl.selectRow(0)
            self._on_word_selected()
        else:
            self.lbl_det_en.setText(f"Không tìm thấy '{q}' trong từ điển.")
            self.lbl_det_vi.setText("Bạn có thể bấm '+ Thêm từ mới' hoặc dán sang khung Dịch bên phải.")
            self.lbl_det_ex.setText("")

    def _on_word_selected(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._results):
            return
        item = self._results[row]
        pos_s = f"  ({item['pos']})" if item.get("pos") else ""
        cat_s = f"   [{item['category']}]" if item.get("category") else ""
        self.lbl_det_en.setText(f"{item['en']}{pos_s}{cat_s}")
        self.lbl_det_vi.setText(str(item["vi"]))
        ex = str(item.get("example", "") or "").strip()
        self.lbl_det_ex.setText(f"Ví dụ / Ghi chú: {ex}" if ex else "")

    def _copy_selected(self, field: str) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._results):
            return
        val = str(self._results[row].get(field, "") or "")
        if val:
            QApplication.clipboard().setText(val)

    # ---- ADD / EDIT / DELETE / IMPORT / EXPORT ----
    def _on_add_word(self) -> None:
        dlg = _WordEditorDialog(self.dict_engine.list_categories(), existing=None, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.dict_engine.add_or_update_entry(
                en=dlg.le_en.text().strip(),
                vi=dlg.le_vi.text().strip(),
                pos=dlg.cb_pos.currentText().strip(),
                category=dlg.cb_cat.currentText().strip(),
                example=dlg.txt_ex.toPlainText().strip(),
            )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi", str(exc))

    def _on_edit_word(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._results):
            return
        item = self._results[row]
        dlg = _WordEditorDialog(self.dict_engine.list_categories(), existing=item, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.dict_engine.add_or_update_entry(
                en=dlg.le_en.text().strip(),
                vi=dlg.le_vi.text().strip(),
                pos=dlg.cb_pos.currentText().strip(),
                category=dlg.cb_cat.currentText().strip(),
                example=dlg.txt_ex.toPlainText().strip(),
                entry_id=int(item["id"]),
            )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi", str(exc))

    def _on_delete_word(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._results):
            return
        item = self._results[row]
        ans = QMessageBox.question(
            self,
            "Xóa từ",
            f"Xóa từ '{item['en']}' khỏi từ điển?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.dict_engine.delete_entry(int(item["id"]))
            self.refresh_all()

    def _on_import_dict(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Nạp tệp Từ điển Anh - Việt (.csv / .tsv / .txt / .json / .xlsx)",
            "",
            "Dictionary Files (*.csv *.tsv *.txt *.json *.xlsx *.xlsm);;All Files (*.*)",
        )
        if not path:
            return
        try:
            res = self.dict_engine.import_dictionary_file(path)
            self.refresh_all()
            QMessageBox.information(
                self,
                "Nạp Từ điển thành công",
                f"Đã nhập {res['imported']:,} cặp từ từ '{os.path.basename(path)}'.\n"
                f"Tổng số từ trong Từ điển Offline hiện tại: {res['total']:,} mục.",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi nạp Từ điển", str(exc))

    def _on_export_csv(self) -> None:
        out, _ = QFileDialog.getSaveFileName(self, "Xuất Từ điển Anh-Việt (.csv)", "Dictionary_EN_VI.csv", "CSV (*.csv)")
        if not out:
            return
        try:
            n = self.dict_engine.export_dictionary_csv(out)
            QMessageBox.information(self, "Xuất thành công", f"Đã xuất {n:,} mục từ ra:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi xuất file", str(exc))

    # ---- TRANSLATOR ACTIONS ----
    def _on_swap_translation(self) -> None:
        cur_idx = self.cb_trans_dir.currentIndex()
        self.cb_trans_dir.setCurrentIndex(1 if cur_idx == 0 else 0)
        dst_txt = self.txt_dst.toPlainText().strip()
        if dst_txt and not dst_txt.startswith("["):
            self.txt_src.setPlainText(dst_txt)
            self.txt_dst.clear()

    def _on_translate(self, force_offline: bool = False) -> None:
        src = self.txt_src.toPlainText().strip()
        if not src:
            return
        if self._trans_worker is not None and self._trans_worker.isRunning():
            return

        direction = str(self.cb_trans_dir.currentData() or "en_vi")
        settings = self._settings_provider()
        pid = "offline_builtin" if force_offline else str(settings.get("active_provider", "auto") or "auto")

        self.btn_trans_ai.setEnabled(False)
        self.btn_trans_off.setEnabled(False)
        self.lbl_trans_meta.setText("Đang dịch...")
        self.txt_dst.setPlainText("Đang xử lý bản dịch...")

        self._trans_worker = _TranslateWorker(self.dict_engine, src, direction, settings, pid)
        self._trans_worker.done.connect(self._on_trans_done)
        self._trans_worker.failed.connect(self._on_trans_failed)
        self._trans_worker.start()

    def _on_trans_done(self, res: Dict[str, Any]) -> None:
        self.btn_trans_ai.setEnabled(True)
        self.btn_trans_off.setEnabled(True)
        n_gloss = len(res.get("glossary") or [])
        self.lbl_trans_meta.setText(f"Kết quả dịch  [{res.get('provider_label')} • {n_gloss} thuật ngữ khớp]")
        self.txt_dst.setPlainText(str(res.get("translation", "") or ""))

    def _on_trans_failed(self, err: str) -> None:
        self.btn_trans_ai.setEnabled(True)
        self.btn_trans_off.setEnabled(True)
        self.lbl_trans_meta.setText("Lỗi dịch thuật")
        self.txt_dst.setPlainText(f"Lỗi: {err}")

    def _on_copy_translation(self) -> None:
        txt = self.txt_dst.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)

    # ---- WHOLE-FILE TRANSLATION ----
    def _on_translate_file(self, force_offline: bool = False) -> None:
        if self._file_worker is not None and self._file_worker.isRunning():
            return
        in_path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn tệp cần dịch (.docx / .pdf / .xlsx / .txt / .md)",
            "",
            "Documents (*.docx *.pdf *.xlsx *.xlsm *.txt *.md)",
        )
        if not in_path:
            return

        direction = str(self.cb_trans_dir.currentData() or "en_vi")
        suffix = "_VI" if direction == "en_vi" else "_EN"
        base, ext = os.path.splitext(in_path)
        out_ext = ".docx" if ext.lower() == ".pdf" else ext.lower()
        suggested = f"{base}{suffix}{out_ext}"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Lưu tệp đã dịch",
            suggested,
            f"Translated File (*{out_ext})",
        )
        if not out_path:
            return

        settings = self._settings_provider()
        pid = "offline_builtin" if force_offline else str(settings.get("active_provider", "auto") or "auto")

        self.btn_tr_file_ai.setEnabled(False)
        self.btn_tr_file_off.setEnabled(False)
        self.btn_stop_file.setVisible(True)
        self.pbar_file.setVisible(True)
        self.pbar_file.setRange(0, 0)
        self.lbl_trans_meta.setText(f"Đang dịch tệp {os.path.basename(in_path)}...")

        self._file_worker = _FileTranslateWorker(in_path, out_path, direction, self.dict_engine, settings, pid)
        self._file_worker.progress.connect(self._on_file_tr_progress)
        self._file_worker.done.connect(self._on_file_tr_done)
        self._file_worker.failed.connect(self._on_file_tr_failed)
        self._file_worker.start()

    def _on_stop_file_translate(self) -> None:
        if self._file_worker is not None and self._file_worker.isRunning():
            self._file_worker.request_stop()
            self.btn_stop_file.setEnabled(False)

    def _on_file_tr_progress(self, cur: int, tot: int, msg: str) -> None:
        if tot > 0:
            self.pbar_file.setRange(0, tot)
            self.pbar_file.setValue(cur)
            self.pbar_file.setFormat(msg)

    def _on_file_tr_done(self, res: Dict[str, Any]) -> None:
        self.btn_tr_file_ai.setEnabled(True)
        self.btn_tr_file_off.setEnabled(True)
        self.btn_stop_file.setVisible(False)
        self.btn_stop_file.setEnabled(True)
        self.pbar_file.setVisible(False)
        self.lbl_trans_meta.setText(
            f"Đã dịch xong tệp ({res['units']} đoạn/ô) [{res['provider_label']}]"
        )
        QMessageBox.information(
            self,
            "Dịch tệp hoàn tất",
            f"Đã dịch {res['units']} đoạn/ô bằng {res['provider_label']} và lưu tại:\n{res['output_path']}",
        )

    def _on_file_tr_failed(self, err: str) -> None:
        self.btn_tr_file_ai.setEnabled(True)
        self.btn_tr_file_off.setEnabled(True)
        self.btn_stop_file.setVisible(False)
        self.btn_stop_file.setEnabled(True)
        self.pbar_file.setVisible(False)
        self.lbl_trans_meta.setText("Dừng / Lỗi dịch tệp")
        QMessageBox.warning(self, "Thông báo dịch tệp", err)
