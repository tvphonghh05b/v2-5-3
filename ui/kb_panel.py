import os
from typing import Any, Dict, List

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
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

from core.rag_kb import DEFAULT_CATEGORIES, LocalKnowledgeBase


class _PasteNoteDialog(QDialog):
    """Dialog to paste/type knowledge notes, procedures, or specs directly into AI memory."""

    def __init__(self, categories: List[str], default_cat: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Dán Văn Bản / Kiến Thức Cho AI (Paste Knowledge)")
        self.setMinimumSize(620, 440)
        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.le_title = QLineEdit()
        self.le_title.setPlaceholderText("Ví dụ: Thông số tàu MV QUEEN BAY / Quy trình kiểm tra máy chính...")
        self.cb_cat = QComboBox()
        self.cb_cat.setEditable(True)
        for c in categories:
            self.cb_cat.addItem(c)
        self.cb_cat.setCurrentText(default_cat)
        form.addRow("Tiêu đề kiến thức:", self.le_title)
        form.addRow("Phân loại (Category):", self.cb_cat)
        lay.addLayout(form)

        lay.addWidget(QLabel("Nội dung kiến thức (dán văn bản, bảng số liệu, quy định, hoặc đoạn code):"))
        self.txt_body = QPlainTextEdit()
        self.txt_body.setPlaceholderText("Dán nội dung vào đây để AI học và tra cứu ngay...")
        lay.addWidget(self.txt_body, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_b = btns.button(QDialogButtonBox.StandardButton.Save)
        if save_b:
            save_b.setText("Nạp vào AI")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_ok(self) -> None:
        if not self.le_title.text().strip() or not self.txt_body.toPlainText().strip():
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập đầy đủ Tiêu đề và Nội dung kiến thức.")
            return
        self.accept()


class _TeachQaDialog(QDialog):
    """Dialog to teach the AI an exact Question -> Answer pair (highest retrieval priority)."""

    def __init__(self, categories: List[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Dạy AI Cặp Hỏi – Đáp Chuẩn (Custom Q&A Training)")
        self.setMinimumSize(620, 400)
        lay = QVBoxLayout(self)

        info = QLabel(
            "Dạy AI câu trả lời chuẩn của riêng bạn. Khi bạn hỏi câu tương tự, AI sẽ ưu tiên sử dụng kiến thức này đầu tiên."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334E68; font-size: 8.8pt;")
        lay.addWidget(info)

        form = QFormLayout()
        self.cb_cat = QComboBox()
        self.cb_cat.setEditable(True)
        for c in categories:
            self.cb_cat.addItem(c)
        self.cb_cat.setCurrentText("Hỏi - Đáp chuẩn (Q&A)")
        form.addRow("Phân loại:", self.cb_cat)
        lay.addLayout(form)

        lay.addWidget(QLabel("Khi tôi hỏi (Câu hỏi / Từ khóa):"))
        self.txt_q = QPlainTextEdit()
        self.txt_q.setMaximumHeight(85)
        self.txt_q.setPlaceholderText("Ví dụ: Áp suất phun nhiên liệu máy chính tàu MV QUEEN BAY bao nhiêu bar?")
        lay.addWidget(self.txt_q)

        lay.addWidget(QLabel("AI phải nhớ & trả lời chuẩn như sau:"))
        self.txt_a = QPlainTextEdit()
        self.txt_a.setPlaceholderText("Ví dụ: Áp suất mở kim phun chuẩn là 350 bar, kiểm tra định kỳ mỗi 2000 giờ chạy máy...")
        lay.addWidget(self.txt_a, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_b = btns.button(QDialogButtonBox.StandardButton.Save)
        if save_b:
            save_b.setText("Dạy AI ngay")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_ok(self) -> None:
        if not self.txt_q.toPlainText().strip() or not self.txt_a.toPlainText().strip():
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập đầy đủ cả Câu hỏi và Câu trả lời chuẩn.")
            return
        self.accept()


class _IngestWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, kb: LocalKnowledgeBase, mode: str, payload: Any, category: str):
        super().__init__()
        self.kb = kb
        self.mode = mode  # "files" | "folder" | "url" | "mixed"
        self.payload = payload
        self.category = category

    def run(self) -> None:
        try:
            def _cb(cur: int, tot: int, name: str) -> None:
                self.progress.emit(cur, tot, name)

            if self.mode == "folder":
                res = self.kb.ingest_folder(self.payload, category=self.category, progress_cb=_cb)
                self.done.emit(res)
            elif self.mode == "url":
                info = self.kb.ingest_url(self.payload, category=self.category)
                self.done.emit({"files_indexed": 1, "chunks_indexed": info["chunks"], "skipped": []})
            else:
                paths: List[str] = list(self.payload)
                added = 0
                chunks = 0
                skipped: List[str] = []
                total = len(paths)
                for idx, p in enumerate(paths, start=1):
                    self.progress.emit(idx, total, os.path.basename(p))
                    try:
                        if os.path.isdir(p):
                            r = self.kb.ingest_folder(p, category=self.category, progress_cb=_cb)
                            added += r["files_indexed"]
                            chunks += r["chunks_indexed"]
                            skipped.extend(r.get("skipped") or [])
                        elif p.lower().endswith(".zip"):
                            r = self.kb.ingest_zip(p, category=self.category, progress_cb=_cb)
                            added += r["files_indexed"]
                            chunks += r["chunks_indexed"]
                            skipped.extend(r.get("skipped") or [])
                        else:
                            info = self.kb.ingest_file(p, category=self.category)
                            added += 1
                            chunks += info["chunks"]
                    except Exception as exc:
                        skipped.append(f"{os.path.basename(p)}: {exc}")
                self.done.emit({"files_indexed": added, "chunks_indexed": chunks, "skipped": skipped})
        except Exception as exc:
            self.failed.emit(str(exc))


class KnowledgeBasePanel(QWidget):
    """AI Data Loader & Offline Big Data Hub (PDF, Excel, Word, PPTX, ZIP, Code, Notes, Q&A, Web URL + Drag & Drop)."""

    kbUpdated = Signal()
    syncAppDataRequested = Signal(bool)

    def __init__(self, kb: LocalKnowledgeBase, parent=None):
        super().__init__(parent)
        self.kb = kb
        self._docs: List[Dict[str, Any]] = []
        self._worker = None
        self._table_guard = False
        self.setAcceptDrops(True)
        self._build_ui()
        self.refresh_table()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # ---- STATS & DRAG-DROP BANNER ----
        top_card = QFrame()
        top_card.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1.5px dashed #3B82F6; "
            "border-radius: 6px; padding: 4px; }"
        )
        tc_lay = QVBoxLayout(top_card)
        tc_lay.setContentsMargins(10, 6, 10, 6)
        tc_lay.setSpacing(2)

        self.lbl_stats = QLabel()
        self.lbl_stats.setStyleSheet("font-weight: bold; color: #0F172A; font-size: 9.6pt; border: none;")
        lbl_drop = QLabel(
            "Kéo & thả trực tiếp tệp hoặc thư mục vào cửa sổ này để nạp cho AI "
            "(Hỗ trợ: PDF, Excel .xlsx/.xlsm, Word .docx, PowerPoint .pptx, ZIP, CSV, TXT, Mã nguồn Python/C#/JS...)"
        )
        lbl_drop.setStyleSheet("color: #1E40AF; font-size: 8.5pt; border: none;")
        lbl_drop.setWordWrap(True)
        tc_lay.addWidget(self.lbl_stats)
        tc_lay.addWidget(lbl_drop)
        root.addWidget(top_card)

        # ---- PRIMARY DATA LOADER TOOLBAR ----
        bar1 = QHBoxLayout()
        bar1.setSpacing(6)

        self.cb_ingest_cat = QComboBox()
        self.cb_ingest_cat.setEditable(True)
        self.cb_ingest_cat.setFixedWidth(185)
        for c in DEFAULT_CATEGORIES:
            self.cb_ingest_cat.addItem(c)

        self.btn_add_files = QPushButton("+ Nạp File (PDF/Excel/Word/ZIP)")
        self.btn_add_files.setObjectName("PrimaryBtn")
        self.btn_add_files.clicked.connect(self._on_add_files)

        self.btn_add_folder = QPushButton("+ Nạp Thư Mục (Big Data)")
        self.btn_add_folder.setObjectName("SaveBtn")
        self.btn_add_folder.clicked.connect(self._on_add_folder)

        self.btn_paste_note = QPushButton("+ Dán Văn Bản / Kiến Thức")
        self.btn_paste_note.clicked.connect(self._on_paste_note)

        self.btn_add_qa = QPushButton("+ Dạy Hỏi – Đáp (Q&A)")
        self.btn_add_qa.setObjectName("ZipBtn")
        self.btn_add_qa.clicked.connect(self._on_teach_qa)

        self.btn_add_url = QPushButton("+ Nạp Link Web (URL)")
        self.btn_add_url.clicked.connect(self._on_add_url)

        self.btn_sync_app = QPushButton("🔄 Đồng bộ Data App")
        self.btn_sync_app.setObjectName("DictBtn")
        self.btn_sync_app.setToolTip("Tự động cập nhật toàn bộ nâng cấp mới, 30 mẫu IMO, 68+ biểu mẫu LOP, quy chuẩn IMO, Q&A và Portage Bill vào AI Data")
        self.btn_sync_app.clicked.connect(lambda: self.syncAppDataRequested.emit(True))

        bar1.addWidget(QLabel("Gắn nhãn:"))
        bar1.addWidget(self.cb_ingest_cat)
        bar1.addWidget(self.btn_add_files)
        bar1.addWidget(self.btn_add_folder)
        bar1.addWidget(self.btn_paste_note)
        bar1.addStretch(1)
        root.addLayout(bar1)

        bar1b = QHBoxLayout()
        bar1b.setSpacing(6)
        bar1b.addWidget(self.btn_add_qa)
        bar1b.addWidget(self.btn_add_url)
        bar1b.addWidget(self.btn_sync_app)
        bar1b.addStretch(1)
        root.addLayout(bar1b)

        # Progress Bar (visible during ingestion)
        self.pbar = QProgressBar()
        self.pbar.setVisible(False)
        self.pbar.setTextVisible(True)
        self.pbar.setMaximumHeight(20)
        root.addWidget(self.pbar)

        # ---- SECONDARY MANAGEMENT & EXPORT BAR ----
        bar2 = QHBoxLayout()
        bar2.setSpacing(6)

        self.cb_filter_cat = QComboBox()
        self.cb_filter_cat.setFixedWidth(190)
        self.cb_filter_cat.currentIndexChanged.connect(lambda _: self.refresh_table())

        btn_retag = QPushButton("Đổi phân loại")
        btn_retag.clicked.connect(self._on_change_category)

        btn_exp_jsonl = QPushButton("Xuất Dataset (.jsonl)")
        btn_exp_jsonl.setToolTip("Xuất toàn bộ dữ liệu Q&A & kiến thức ra định dạng .jsonl để huấn luyện (fine-tune) AI")
        btn_exp_jsonl.clicked.connect(self._on_export_jsonl)

        btn_exp_ollama = QPushButton("Xuất Ollama Modelfile")
        btn_exp_ollama.setToolTip("Tạo Modelfile tích hợp sẵn các cặp Hỏi-Đáp để dựng model AI Offline riêng bằng Ollama")
        btn_exp_ollama.clicked.connect(self._on_export_modelfile)

        btn_del = QPushButton("Xóa mục chọn")
        btn_del.clicked.connect(self._on_delete_selected)

        btn_clr = QPushButton("Xóa tất cả Data")
        btn_clr.setObjectName("DangerBtn")
        btn_clr.clicked.connect(self._on_clear_all)

        bar2.addWidget(QLabel("Lọc nhóm:"))
        bar2.addWidget(self.cb_filter_cat)
        bar2.addWidget(btn_retag)
        bar2.addStretch(1)
        bar2.addWidget(btn_exp_jsonl)
        bar2.addWidget(btn_exp_ollama)
        bar2.addWidget(btn_del)
        bar2.addWidget(btn_clr)
        root.addLayout(bar2)

        # ---- SPLIT: LEFT DOCUMENT TABLE | RIGHT LIVE PREVIEW + SEARCH TEST ----
        mid_split = QSplitter(Qt.Orientation.Horizontal)

        self.tbl = QTableWidget(0, 7)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setDefaultSectionSize(27)
        self.tbl.setHorizontalHeaderLabels(["Bật", "Tên tài liệu / Kiến thức", "Phân loại", "Loại", "KB", "Đoạn", "Ngày nạp"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 42)
        self.tbl.setColumnWidth(2, 145)
        self.tbl.setColumnWidth(3, 62)
        self.tbl.setColumnWidth(4, 58)
        self.tbl.setColumnWidth(5, 52)
        self.tbl.setColumnWidth(6, 108)
        self.tbl.itemChanged.connect(self._on_item_toggled)
        self.tbl.itemSelectionChanged.connect(self._on_row_selected)
        mid_split.addWidget(self.tbl)

        right_pane = QSplitter(Qt.Orientation.Vertical)

        prev_box = QGroupBox("Xem trước nội dung AI đã học (Document Preview)")
        pl = QVBoxLayout(prev_box)
        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        self.txt_preview.setPlaceholderText("Chọn một tài liệu bên trái để xem nội dung văn bản / bảng biểu AI đã đọc được...")
        pl.addWidget(self.txt_preview)
        right_pane.addWidget(prev_box)

        search_box = QGroupBox("Kiểm tra tìm kiếm Data Offline (Test RAG)")
        sl = QVBoxLayout(search_box)
        srow = QHBoxLayout()
        self.le_query = QLineEdit()
        self.le_query.setPlaceholderText("Nhập từ khóa / câu hỏi để kiểm tra AI truy xuất đúng đoạn dữ liệu chưa...")
        self.le_query.returnPressed.connect(self._on_search)
        btn_s = QPushButton("Tìm kiếm")
        btn_s.clicked.connect(self._on_search)
        srow.addWidget(self.le_query, 1)
        srow.addWidget(btn_s)
        sl.addLayout(srow)

        self.txt_results = QPlainTextEdit()
        self.txt_results.setReadOnly(True)
        sl.addWidget(self.txt_results)
        right_pane.addWidget(search_box)
        right_pane.setSizes([250, 220])

        mid_split.addWidget(right_pane)
        mid_split.setSizes([660, 440])
        root.addWidget(mid_split, 1)

    # ---- DRAG & DROP SUPPORT ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._start_ingest("mixed", paths)

    # ---- TABLE & CATEGORIES ----
    def _sync_category_combos(self) -> None:
        cats = self.kb.list_categories()
        cur_f = self.cb_filter_cat.currentText()
        cur_i = self.cb_ingest_cat.currentText()

        self.cb_filter_cat.blockSignals(True)
        self.cb_filter_cat.clear()
        self.cb_filter_cat.addItem("Tất cả (All)")
        for c in cats:
            self.cb_filter_cat.addItem(c)
        if cur_f:
            idx = self.cb_filter_cat.findText(cur_f)
            if idx >= 0:
                self.cb_filter_cat.setCurrentIndex(idx)
        self.cb_filter_cat.blockSignals(False)

        self.cb_ingest_cat.clear()
        for c in cats:
            self.cb_ingest_cat.addItem(c)
        if cur_i:
            self.cb_ingest_cat.setCurrentText(cur_i)

    def refresh_table(self) -> None:
        self._sync_category_combos()
        cat_f = self.cb_filter_cat.currentText()
        self._docs = self.kb.list_documents(category_filter=cat_f)
        stats = self.kb.get_stats()
        mb = stats["total_bytes"] / (1024 * 1024)
        self.lbl_stats.setText(
            f"Kho Dữ liệu AI (Offline SQLite FTS5):   {stats['active_docs']}/{stats['docs']} tài liệu đang bật   |   "
            f"{stats['qas']} cặp Hỏi-Đáp (Q&A)   |   {stats['chunks']:,} phân đoạn   |   {mb:.2f} MB"
        )

        self._table_guard = True
        try:
            self.tbl.setRowCount(len(self._docs))
            for ri, d in enumerate(self._docs):
                chk_it = QTableWidgetItem()
                chk_it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                chk_it.setCheckState(Qt.CheckState.Checked if d.get("enabled", 1) else Qt.CheckState.Unchecked)
                chk_it.setData(Qt.ItemDataRole.UserRole, int(d["id"]))
                self.tbl.setItem(ri, 0, chk_it)

                self.tbl.setItem(ri, 1, QTableWidgetItem(str(d["filename"])))
                self.tbl.setItem(ri, 2, QTableWidgetItem(str(d.get("category", ""))))
                self.tbl.setItem(ri, 3, QTableWidgetItem(str(d["ext"]).lstrip(".").upper()))
                self.tbl.setItem(ri, 4, QTableWidgetItem(f"{d['size_bytes'] / 1024:.1f}"))
                self.tbl.setItem(ri, 5, QTableWidgetItem(str(d["chunk_count"])))
                self.tbl.setItem(ri, 6, QTableWidgetItem(str(d["added_at"])))
        finally:
            self._table_guard = False

    def _on_item_toggled(self, item: QTableWidgetItem) -> None:
        if self._table_guard or item.column() != 0:
            return
        doc_id = item.data(Qt.ItemDataRole.UserRole)
        if doc_id is not None:
            self.kb.set_document_enabled(int(doc_id), item.checkState() == Qt.CheckState.Checked)
            self.refresh_table()
            self.kbUpdated.emit()

    def _on_row_selected(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._docs):
            return
        doc = self._docs[row]
        self.txt_preview.setPlainText(self.kb.get_document_preview(int(doc["id"])))

    # ---- INGESTION ACTIONS ----
    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_add_files, self.btn_add_folder, self.btn_paste_note, self.btn_add_qa, self.btn_add_url, self.btn_sync_app):
            b.setEnabled(not busy)
        self.pbar.setVisible(busy)

    def _start_ingest(self, mode: str, payload: Any) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cat = self.cb_ingest_cat.currentText().strip() or "Chung (General)"
        self._set_busy(True)
        self.pbar.setRange(0, 0)
        self.pbar.setFormat("Đang nạp dữ liệu cho AI...")
        self._worker = _IngestWorker(self.kb, mode, payload, cat)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_ingest_done)
        self._worker.failed.connect(self._on_ingest_failed)
        self._worker.start()

    def _on_progress(self, cur: int, tot: int, name: str) -> None:
        if tot > 0:
            self.pbar.setRange(0, tot)
            self.pbar.setValue(cur)
            self.pbar.setFormat(f"Đang nạp ({cur}/{tot}): {name[:55]}")

    def _on_ingest_done(self, res: Dict[str, Any]) -> None:
        self._set_busy(False)
        self.refresh_table()
        self.kbUpdated.emit()
        msg = f"Đã nạp thành công {res['files_indexed']} mục dữ liệu ({res['chunks_indexed']} phân đoạn cho AI)."
        if res.get("skipped"):
            msg += f"\n\nBỏ qua {len(res['skipped'])} tệp:\n" + "\n".join(res["skipped"][:6])
        QMessageBox.information(self, "Nạp dữ liệu hoàn tất", msg)

    def _on_ingest_failed(self, err: str) -> None:
        self._set_busy(False)
        self.refresh_table()
        QMessageBox.critical(self, "Lỗi nạp dữ liệu", err)

    def _on_add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn tệp dữ liệu nạp cho AI (PDF, Excel, Word, PPTX, ZIP, TXT, Code)",
            "",
            "All Supported (*.pdf *.xlsx *.xlsm *.docx *.pptx *.zip *.csv *.txt *.md *.py *.cs *.js *.ts *.html *.css *.json *.xml *.yml *.yaml *.sql *.kt *.java *.cpp *.h *.log);;All Files (*.*)",
        )
        if paths:
            self._start_ingest("files", paths)

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục tài liệu / mã nguồn để nạp cho AI")
        if folder:
            self._start_ingest("folder", folder)

    def _on_paste_note(self) -> None:
        dlg = _PasteNoteDialog(self.kb.list_categories(), self.cb_ingest_cat.currentText().strip(), parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            info = self.kb.ingest_text_note(
                dlg.le_title.text().strip(),
                dlg.txt_body.toPlainText().strip(),
                category=dlg.cb_cat.currentText().strip() or "Chung (General)",
            )
            self.refresh_table()
            self.kbUpdated.emit()
            QMessageBox.information(self, "Đã nạp kiến thức", f"Đã lưu '{info['filename']}' ({info['chunks']} phân đoạn) vào bộ nhớ AI.")
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi", str(exc))

    def _on_teach_qa(self) -> None:
        dlg = _TeachQaDialog(self.kb.list_categories(), parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            info = self.kb.ingest_qa_pair(
                dlg.txt_q.toPlainText().strip(),
                dlg.txt_a.toPlainText().strip(),
                category=dlg.cb_cat.currentText().strip() or "Hỏi - Đáp chuẩn (Q&A)",
            )
            self.refresh_table()
            self.kbUpdated.emit()
            QMessageBox.information(self, "Đã dạy AI thành công", f"AI đã ghi nhớ cặp Hỏi–Đáp chuẩn:\n{info['filename']}")
        except Exception as exc:
            QMessageBox.warning(self, "Lỗi", str(exc))

    def _on_add_url(self) -> None:
        url, ok = QInputDialog.getText(
            self,
            "Nạp dữ liệu từ Website (URL)",
            "Nhập đường dẫn URL trang tài liệu (sẽ tải về và lưu Offline vào kho AI):",
        )
        if ok and url.strip():
            self._start_ingest("url", url.strip())

    def _on_change_category(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._docs):
            return
        doc = self._docs[row]
        cats = self.kb.list_categories()
        new_cat, ok = QInputDialog.getItem(self, "Đổi phân loại", f"Chọn phân loại mới cho '{doc['filename']}':", cats, 0, True)
        if ok and new_cat.strip():
            self.kb.set_document_category(int(doc["id"]), new_cat.strip())
            self.refresh_table()
            self.kbUpdated.emit()

    def _on_delete_selected(self) -> None:
        row = self.tbl.currentRow()
        if row < 0 or row >= len(self._docs):
            return
        doc = self._docs[row]
        self.kb.delete_document(int(doc["id"]))
        self.txt_preview.clear()
        self.refresh_table()
        self.kbUpdated.emit()

    def _on_clear_all(self) -> None:
        ans = QMessageBox.question(
            self, "Xóa toàn bộ dữ liệu AI", "Bạn có chắc muốn xóa toàn bộ tài liệu & cặp Hỏi-Đáp đã nạp cho AI?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.kb.clear_all()
            self.txt_preview.clear()
            self.txt_results.clear()
            self.refresh_table()
            self.kbUpdated.emit()

    def _on_export_jsonl(self) -> None:
        out, _ = QFileDialog.getSaveFileName(self, "Xuất Dataset huấn luyện (.jsonl)", "ai_training_dataset.jsonl", "JSONL (*.jsonl)")
        if not out:
            return
        try:
            n = self.kb.export_training_jsonl(out)
            QMessageBox.information(self, "Xuất Dataset hoàn tất", f"Đã xuất {n} mẫu hội thoại huấn luyện ra:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi xuất file", str(exc))

    def _on_export_modelfile(self) -> None:
        base_m, ok = QInputDialog.getText(self, "Ollama Base Model", "Nhập tên model nền Ollama (ví dụ gemma4, qwen3-coder:8b):", text="gemma4")
        if not ok or not base_m.strip():
            return
        out, _ = QFileDialog.getSaveFileName(self, "Lưu Ollama Modelfile", "Modelfile", "All Files (*.*)")
        if not out:
            return
        try:
            n = self.kb.export_ollama_modelfile(out, base_model=base_m.strip())
            QMessageBox.information(
                self,
                "Đã tạo Ollama Modelfile",
                f"Đã xuất Modelfile (tích hợp {n} quy tắc Hỏi-Đáp chuẩn) tại:\n{out}\n\n"
                f"Chạy lệnh sau trên CMD Windows để tạo model AI cá nhân Offline:\n"
                f"ollama create my-personal-ai -f \"{out}\"",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi xuất Modelfile", str(exc))

    def _on_search(self) -> None:
        q = self.le_query.text().strip()
        if not q:
            return
        cat_f = self.cb_filter_cat.currentText()
        ctx, hits = self.kb.build_rag_context(q, top_k=6, category_filter=cat_f)
        if not hits:
            self.txt_results.setPlainText("Không tìm thấy đoạn dữ liệu nào khớp trong Kho Data đang bật.")
        else:
            self.txt_results.setPlainText(f"Tìm thấy {len(hits)} đoạn khớp nhất:\n\n" + ctx)
