import os
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from maritime_lop_studio.core.custom_form_builder import (
    ISSUER_LETTERHEADS,
    SALUTATION_OPTIONS,
    SIGNATURE_STYLES,
    STANDARD_RESERVATION_CLAUSE,
    auto_sync_body_text,
    import_source_document,
)
from maritime_lop_studio.core.docx_engine import GROUPS, MaritimeFormEngine


DEFAULT_BODY_TEMPLATE = (
    "Please be formally advised that during operations onboard M/V ______________________ at "
    "______________________ at position ______________________ on DD/MMM/YY at HH:MM hrs LT, "
    "the following irregularity occurred:\n\n"
    "[  ]  Condition / Incident item 1: _____________________________________________\n"
    "[  ]  Condition / Incident item 2: _____________________________________________\n\n"
    + STANDARD_RESERVATION_CLAUSE
)


class CustomFormDialog(QDialog):
    """Dialog to import (.docx/.doc/.txt) or create/edit a custom LOP form synced to software format."""

    def __init__(
        self,
        engine: MaritimeFormEngine,
        existing_meta: Optional[Dict[str, Any]] = None,
        known_vessel: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.engine = engine
        self.known_vessel = known_vessel
        self.existing_meta = dict(existing_meta) if existing_meta else None
        self.is_edit = self.existing_meta is not None
        self.old_code = str(self.existing_meta.get("code", "")) if self.existing_meta else ""
        self._result_spec: Optional[Dict[str, Any]] = None

        self.setWindowTitle(
            f"Edit Custom LOP Form ({self.old_code})" if self.is_edit else "Add / Import New LOP Form  |  Thêm biểu mẫu LOP mới"
        )
        self.setMinimumSize(780, 680)
        self._build_ui()
        self._populate_initial()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # ---- TOP IMPORT BANNER ----
        imp_box = QGroupBox("Option 1 — Import Existing LOP File (Auto-Convert & Sync to Software Format)")
        imp_lay = QHBoxLayout(imp_box)
        imp_lay.setSpacing(8)
        lbl_imp = QLabel(
            "Select a Word (.docx) or Text (.txt) LOP file from your computer. "
            "The software will extract its title, body, checkboxes, dates/times, and tables into standard format."
        )
        lbl_imp.setWordWrap(True)
        lbl_imp.setStyleSheet("color: #334E68; font-size: 8.8pt;")
        btn_imp = QPushButton("Import Word / Text File...")
        btn_imp.setStyleSheet(
            "background-color: #1D4ED8; color: #FFFFFF; font-weight: bold; padding: 6px 14px; border-radius: 4px;"
        )
        btn_imp.clicked.connect(self._on_import_file)
        imp_lay.addWidget(lbl_imp, 1)
        imp_lay.addWidget(btn_imp)
        root.addWidget(imp_box)

        # ---- METADATA & FORMAT SETTINGS ----
        meta_box = QGroupBox("Form Classification & Standardized Layout")
        flay = QFormLayout(meta_box)
        flay.setSpacing(6)

        row1 = QHBoxLayout()
        self.cb_group = QComboBox()
        for g_num in sorted(GROUPS.keys()):
            g_en, g_vn = GROUPS[g_num]
            self.cb_group.addItem(f"Group {g_num}: {g_en}  ({g_vn})", g_num)
        self.cb_group.currentIndexChanged.connect(self._on_group_changed)

        self.le_code = QLineEdit()
        self.le_code.setFixedWidth(95)
        self.le_code.setPlaceholderText("e.g. 1.17")

        row1.addWidget(self.cb_group, 1)
        row1.addWidget(QLabel("Form Code:"))
        row1.addWidget(self.le_code)
        flay.addRow("Operational Group:", row1)

        self.le_title_en = QLineEdit()
        self.le_title_en.setPlaceholderText("e.g. LETTER OF PROTEST — DELAY IN CUSTOMS CLEARANCE")
        flay.addRow("Form Title (English):", self.le_title_en)

        self.le_title_vn = QLineEdit()
        self.le_title_vn.setPlaceholderText("Optional Vietnamese description for search (e.g. Kháng nghị chậm thủ tục hải quan)")
        flay.addRow("Description (Vietnamese):", self.le_title_vn)

        row_style = QHBoxLayout()
        self.cb_issuer = QComboBox()
        for disp, _ in ISSUER_LETTERHEADS:
            self.cb_issuer.addItem(disp)
        self.cb_sig = QComboBox()
        for s in SIGNATURE_STYLES:
            self.cb_sig.addItem(s)
        row_style.addWidget(self.cb_issuer, 1)
        row_style.addWidget(QLabel("Signature Block:"))
        row_style.addWidget(self.cb_sig, 2)
        flay.addRow("Letterhead Style:", row_style)

        row_hdr3 = QHBoxLayout()
        self.cb_sal = QComboBox()
        self.cb_sal.setEditable(True)
        for sal in SALUTATION_OPTIONS:
            self.cb_sal.addItem(sal)
        self.cb_sal.setMaximumWidth(180)
        self.le_r3_left = QLineEdit("VOYAGE NO.:")
        self.le_r3_right = QLineEdit("VESSEL POSITION:")
        row_hdr3.addWidget(self.cb_sal)
        row_hdr3.addWidget(QLabel("Header Row 3 Left:"))
        row_hdr3.addWidget(self.le_r3_left)
        row_hdr3.addWidget(QLabel("Right:"))
        row_hdr3.addWidget(self.le_r3_right)
        flay.addRow("Salutation & Header:", row_hdr3)

        root.addWidget(meta_box)

        # ---- BODY EDITOR WITH QUICK-INSERT SMART TOKENS ----
        body_box = QGroupBox("Form Body Content  (Auto-Sync Tokens become Interactive Controls)")
        body_lay = QVBoxLayout(body_box)
        body_lay.setSpacing(5)

        tok_bar = QHBoxLayout()
        tok_bar.setSpacing(4)
        helpers = [
            ("+ Vessel Name", "M/V ______________________ "),
            ("+ Position", "at position ______________________ "),
            ("+ Date", "DD/MMM/YY "),
            ("+ Time", "HH:MM "),
            ("+ Blank", "______________________ "),
            ("+ Checkbox", "\n[  ]  "),
            ("+ Load/Disch", "[LOAD/DISCH] "),
            ("+ C/P Date", "[CP_DATE]"),
            ("+ Reserve Rights", "\n\n" + STANDARD_RESERVATION_CLAUSE),
        ]
        for lbl, snippet in helpers:
            btn = QPushButton(lbl)
            btn.setStyleSheet("padding: 3px 6px; font-size: 8.2pt;")
            btn.clicked.connect(lambda _=False, s=snippet: self._insert_snippet(s))
            tok_bar.addWidget(btn)
        tok_bar.addStretch(1)
        body_lay.addLayout(tok_bar)

        auto_row = QHBoxLayout()
        self.chk_auto_sync = QCheckBox(
            "Auto Mode Sync: Automatically convert Vessel Name, Vessel Position (Lat/Long), Date (dd/MMM/yy) & Time (HH:MM) into auto-fill controls"
        )
        self.chk_auto_sync.setChecked(True)
        self.chk_auto_sync.setStyleSheet("color: #1B365D; font-weight: 600; font-size: 8.5pt;")
        btn_conv_now = QPushButton("Auto-Convert Text Now")
        btn_conv_now.setStyleSheet("padding: 3px 9px; font-size: 8.3pt;")
        btn_conv_now.clicked.connect(self._on_auto_convert_now)
        auto_row.addWidget(self.chk_auto_sync, 1)
        auto_row.addWidget(btn_conv_now)
        body_lay.addLayout(auto_row)

        self.txt_body = QPlainTextEdit()
        self.txt_body.setMinimumHeight(175)
        self.txt_body.setPlaceholderText(
            "Type or paste your LOP body text here, or click 'Import Word / Text File...' above.\n"
            "Use DD/MMM/YY for automatic Date Pickers, HH:MM for Time Selectors, [  ] for Checkboxes, and _____ for text blanks."
        )
        body_lay.addWidget(self.txt_body, 1)
        root.addWidget(body_box, 1)

        # ---- OPTIONAL DATA TABLE ----
        tbl_box = QGroupBox("Optional Data Table (Imported automatically from Word or add manually)")
        tbl_lay = QVBoxLayout(tbl_box)
        tbl_lay.setSpacing(4)

        tbl_btns = QHBoxLayout()
        btn_add_tbl = QPushButton("+ Create / Resize Table...")
        btn_add_tbl.clicked.connect(self._create_table_prompt)
        btn_clr_tbl = QPushButton("Remove Table")
        btn_clr_tbl.clicked.connect(self._clear_table)
        self.lbl_tbl_hint = QLabel("No table attached (optional). Row 1 is the column header row.")
        self.lbl_tbl_hint.setStyleSheet("color: #64748B; font-size: 8.4pt;")
        tbl_btns.addWidget(btn_add_tbl)
        tbl_btns.addWidget(btn_clr_tbl)
        tbl_btns.addWidget(self.lbl_tbl_hint, 1)
        tbl_lay.addLayout(tbl_btns)

        self.tbl_editor = QTableWidget(0, 0)
        self.tbl_editor.setMaximumHeight(130)
        self.tbl_editor.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_editor.setVisible(False)
        tbl_lay.addWidget(self.tbl_editor)
        root.addWidget(tbl_box)

        # ---- OK / CANCEL BUTTONS ----
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = btns.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setText("Update & Sync Form" if self.is_edit else "Add & Sync to Software")
            save_btn.setStyleSheet(
                "background-color: #15803D; color: #FFFFFF; font-weight: bold; padding: 6px 16px; border-radius: 4px;"
            )
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _populate_initial(self) -> None:
        if self.existing_meta:
            g_num = int(self.existing_meta.get("group_num", 1) or 1)
            idx = self.cb_group.findData(g_num)
            if idx >= 0:
                self.cb_group.setCurrentIndex(idx)
            self.le_code.setText(str(self.existing_meta.get("code", "")))
            self.le_title_en.setText(str(self.existing_meta.get("title_en", "")))
            self.le_title_vn.setText(str(self.existing_meta.get("title_vn", "")))

            iss_t = str(self.existing_meta.get("issuer_type", "Master (M/V)"))
            i_idx = self.cb_issuer.findText(iss_t)
            if i_idx >= 0:
                self.cb_issuer.setCurrentIndex(i_idx)

            sig_s = str(self.existing_meta.get("signature_style", SIGNATURE_STYLES[0]))
            s_idx = self.cb_sig.findText(sig_s)
            if s_idx >= 0:
                self.cb_sig.setCurrentIndex(s_idx)

            self.cb_sal.setCurrentText(str(self.existing_meta.get("salutation", "Dear Sirs,")))
            self.le_r3_left.setText(str(self.existing_meta.get("meta_r3_left", "VOYAGE NO.:")))
            self.le_r3_right.setText(str(self.existing_meta.get("meta_r3_right", "VESSEL POSITION:")))
            self.txt_body.setPlainText(str(self.existing_meta.get("body_text", "")))

            dtables = self.existing_meta.get("data_tables") or []
            if dtables:
                self._load_table_into_editor(dtables[0])
        else:
            self.cb_group.setCurrentIndex(0)
            self.le_code.setText(self.engine.suggest_next_code(1))
            self.txt_body.setPlainText(DEFAULT_BODY_TEMPLATE)

    def _on_group_changed(self) -> None:
        if not self.is_edit:
            g_num = int(self.cb_group.currentData() or 1)
            self.le_code.setText(self.engine.suggest_next_code(g_num))

    def _insert_snippet(self, snippet: str) -> None:
        self.txt_body.insertPlainText(snippet)
        self.txt_body.setFocus()

    def _on_auto_convert_now(self) -> None:
        converted = auto_sync_body_text(self.txt_body.toPlainText(), known_vessel=self.known_vessel)
        self.txt_body.setPlainText(converted)

    def _on_import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Existing LOP Form (.docx / .doc / .txt)",
            "",
            "Word & Text Files (*.docx *.txt);;Word Documents (*.docx);;Text Files (*.txt)",
        )
        if not path:
            return
        try:
            parsed = import_source_document(path, known_vessel=self.known_vessel)
            if parsed.get("title_en"):
                self.le_title_en.setText(parsed["title_en"])
            if parsed.get("salutation"):
                self.cb_sal.setCurrentText(parsed["salutation"])
            if parsed.get("body_text"):
                self.txt_body.setPlainText(parsed["body_text"])
            dtables = parsed.get("data_tables") or []
            if dtables:
                self._load_table_into_editor(dtables[0])
            else:
                self._clear_table()
            QMessageBox.information(
                self,
                "Import Successful",
                f"Imported content from:\n{os.path.basename(path)}\n\n"
                "Please review the Title, Group, Body, and optional Table below, then click 'Add & Sync to Software'.",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Import Error", str(exc))

    def _load_table_into_editor(self, dt: Dict[str, Any]) -> None:
        headers = [str(x) for x in dt.get("headers", [])]
        rows = dt.get("rows", [])
        if not headers:
            self._clear_table()
            return
        ncols = len(headers)
        nrows = 1 + max(1, len(rows))
        self.tbl_editor.clear()
        self.tbl_editor.setRowCount(nrows)
        self.tbl_editor.setColumnCount(ncols)
        self.tbl_editor.setVerticalHeaderLabels(["Headers"] + [f"Row {i}" for i in range(1, nrows)])
        for ci, h in enumerate(headers):
            self.tbl_editor.setItem(0, ci, QTableWidgetItem(h))
        for ri, r_vals in enumerate(rows, start=1):
            for ci in range(ncols):
                val = str(r_vals[ci]) if ci < len(r_vals) else ""
                self.tbl_editor.setItem(ri, ci, QTableWidgetItem(val))
        self.tbl_editor.setVisible(True)
        self.lbl_tbl_hint.setText(f"Table active ({ncols} columns x {nrows - 1} data rows). Edit Row 'Headers' for column names.")

    def _create_table_prompt(self) -> None:
        cols, ok1 = QInputDialog.getInt(self, "Table Columns", "Number of columns (2 - 6):", 3, 2, 6, 1)
        if not ok1:
            return
        rows, ok2 = QInputDialog.getInt(self, "Table Data Rows", "Number of data rows (1 - 8):", 2, 1, 8, 1)
        if not ok2:
            return
        headers = [f"Column {i + 1}" for i in range(cols)]
        grid = [["" for _ in range(cols)] for _ in range(rows)]
        self._load_table_into_editor({"headers": headers, "rows": grid})

    def _clear_table(self) -> None:
        self.tbl_editor.clear()
        self.tbl_editor.setRowCount(0)
        self.tbl_editor.setColumnCount(0)
        self.tbl_editor.setVisible(False)
        self.lbl_tbl_hint.setText("No table attached (optional). Row 1 is the column header row.")

    def _extract_table_spec(self) -> List[Dict[str, Any]]:
        if not self.tbl_editor.isVisible() or self.tbl_editor.rowCount() < 2 or self.tbl_editor.columnCount() < 1:
            return []
        ncols = self.tbl_editor.columnCount()
        headers = []
        for ci in range(ncols):
            it = self.tbl_editor.item(0, ci)
            headers.append((it.text().strip() if it else "") or f"Col {ci + 1}")
        rows = []
        for ri in range(1, self.tbl_editor.rowCount()):
            row_vals = []
            for ci in range(ncols):
                it = self.tbl_editor.item(ri, ci)
                row_vals.append(it.text().strip() if it else "")
            rows.append(row_vals)
        return [{"headers": headers, "rows": rows}]

    def _on_save(self) -> None:
        code = self.le_code.text().strip()
        title_en = self.le_title_en.text().strip()
        body_text = self.txt_body.toPlainText().strip()

        if not code:
            QMessageBox.warning(self, "Missing Form Code", "Please enter a Form Code (e.g. 1.17).")
            return
        if self.engine.is_builtin_code(code):
            QMessageBox.warning(
                self,
                "Code Reserved",
                f"Code '{code}' belongs to one of the 68 built-in forms. Please choose another code (e.g. {self.engine.suggest_next_code(int(self.cb_group.currentData() or 1))}).",
            )
            return
        if (not self.is_edit or code != self.old_code) and code in self.engine._forms_by_code:
            ans = QMessageBox.question(
                self,
                "Overwrite Custom Form?",
                f"Custom form '{code}' already exists. Do you want to replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        if not title_en:
            QMessageBox.warning(self, "Missing Title", "Please enter the English Form Title.")
            return
        if not body_text:
            QMessageBox.warning(self, "Missing Body", "Please enter or import the Form Body Content.")
            return
        if self.chk_auto_sync.isChecked():
            body_text = auto_sync_body_text(body_text, known_vessel=self.known_vessel)

        issuer_idx = max(0, self.cb_issuer.currentIndex())
        issuer_disp, issuer_short = ISSUER_LETTERHEADS[issuer_idx]
        g_num = int(self.cb_group.currentData() or 1)

        self._result_spec = {
            "code": code,
            "group_num": g_num,
            "title_en": title_en.upper(),
            "title_vn": self.le_title_vn.text().strip() or "Biểu mẫu LOP tùy chỉnh của tàu",
            "issuer": issuer_short,
            "issuer_type": issuer_disp,
            "signature_style": self.cb_sig.currentText(),
            "salutation": self.cb_sal.currentText().strip() or "Dear Sirs,",
            "meta_r3_left": self.le_r3_left.text().strip() or "VOYAGE NO.:",
            "meta_r3_right": self.le_r3_right.text().strip() or "VESSEL POSITION:",
            "body_text": body_text,
            "data_tables": self._extract_table_spec(),
        }
        self.accept()

    def get_spec(self) -> Optional[Dict[str, Any]]:
        return self._result_spec
