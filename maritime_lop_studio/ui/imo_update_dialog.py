import os
from typing import Any, Dict, List

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from maritime_lop_studio.core.auto_form_generator import MARITIME_BLUEPRINTS, get_blueprint_spec
from maritime_lop_studio.core.docx_engine import MaritimeFormEngine
from maritime_lop_studio.core.imo_rules import (
    apply_imo_updates,
    audit_forms_against_imo_rules,
    fetch_imo_rules_pack_from_url,
    import_imo_rules_pack_json,
    rollback_imo_master_updates,
)
from maritime_lop_studio.core.storage import has_updated_master, load_imo_update_log


class ImoRulesUpdateDialog(QDialog):
    """IMO Rules Update Center: audit all forms against latest IMO rules & update in 1 click."""

    def __init__(self, engine: MaritimeFormEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.did_modify = False
        self.newly_added_code: str = ""
        self._audit_rows: List[Dict[str, Any]] = []

        self.setWindowTitle("IMO Rules Update Center  |  Cập nhật biểu mẫu theo Quy chuẩn IMO mới nhất")
        self.setMinimumSize(940, 640)
        self._build_ui()
        self._refresh_audit()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # ---- TOP SUMMARY BANNER ----
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet(
            "background-color: #EFF6FF; border: 1px solid #BFDBFE; border-left: 5px solid #1B365D; "
            "border-radius: 4px; padding: 8px 10px; color: #1E293B; font-size: 9.2pt;"
        )
        root.addWidget(self.lbl_summary)

        # ---- ACTION BUTTON BAR ----
        top_btns = QHBoxLayout()
        top_btns.setSpacing(6)

        self.btn_update_all = QPushButton("Update ALL Forms to Latest IMO Rules")
        self.btn_update_all.setStyleSheet(
            "background-color: #15803D; color: #FFFFFF; font-weight: bold; padding: 6px 14px; border-radius: 4px;"
        )
        self.btn_update_all.clicked.connect(self._on_update_all)

        self.btn_update_sel = QPushButton("Update Selected Rule")
        self.btn_update_sel.setStyleSheet(
            "background-color: #1D4ED8; color: #FFFFFF; font-weight: bold; padding: 6px 12px; border-radius: 4px;"
        )
        self.btn_update_sel.clicked.connect(self._on_update_selected)

        self.btn_add_bp = QPushButton("+ Add Recommended IMO Form")
        self.btn_add_bp.setToolTip("Generate & sync the supplementary IMO form linked to the selected rule")
        self.btn_add_bp.clicked.connect(self._on_add_recommended_form)
        self.btn_add_bp.setEnabled(False)

        btn_imp_json = QPushButton("Import Rules Pack (.json)")
        btn_imp_json.clicked.connect(self._on_import_json)

        btn_url = QPushButton("Fetch Online Pack (URL)")
        btn_url.clicked.connect(self._on_fetch_url)

        self.btn_rollback = QPushButton("Restore Original")
        self.btn_rollback.setToolTip("Revert the built-in 68-form library back to its original bundled text")
        self.btn_rollback.clicked.connect(self._on_rollback)

        top_btns.addWidget(self.btn_update_all)
        top_btns.addWidget(self.btn_update_sel)
        top_btns.addWidget(self.btn_add_bp)
        top_btns.addStretch(1)
        top_btns.addWidget(btn_imp_json)
        top_btns.addWidget(btn_url)
        top_btns.addWidget(self.btn_rollback)
        root.addLayout(top_btns)

        # ---- IMO RULES AUDIT TABLE ----
        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels([
            "Status", "IMO Convention / Code", "Resolution / Amendment",
            "Effective Date", "Affected Forms", "Pending Update"
        ])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 105)
        self.tbl.setColumnWidth(3, 155)
        self.tbl.setColumnWidth(4, 130)
        self.tbl.setColumnWidth(5, 115)
        self.tbl.itemSelectionChanged.connect(self._on_row_selected)
        root.addWidget(self.tbl, 1)

        # ---- RULE DETAIL PREVIEW ----
        det_box = QGroupBox("Selected IMO Amendment Details & Exact Form Updates")
        det_lay = QVBoxLayout(det_box)
        self.txt_detail = QPlainTextEdit()
        self.txt_detail.setReadOnly(True)
        self.txt_detail.setMaximumHeight(135)
        det_lay.addWidget(self.txt_detail)
        root.addWidget(det_box)

        # ---- CLOSE BUTTON ----
        bot = QHBoxLayout()
        self.lbl_log = QLabel("")
        self.lbl_log.setStyleSheet("color: #64748B; font-size: 8.5pt;")
        btn_close = QPushButton("Close")
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_log, 1)
        bot.addWidget(btn_close)
        root.addLayout(bot)

    def _refresh_audit(self) -> None:
        self._audit_rows = audit_forms_against_imo_rules(self.engine)
        self.tbl.setRowCount(len(self._audit_rows))

        needs_n = 0
        up_n = 0
        for ri, row in enumerate(self._audit_rows):
            status = row["status"]
            if status == "Needs Update":
                needs_n += 1
            elif status == "Up to Date":
                up_n += 1

            st_item = QTableWidgetItem(status)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if status == "Needs Update":
                st_item.setForeground(QColor("#B45309"))
                st_item.setBackground(QColor("#FEF3C7"))
            elif status == "Up to Date":
                st_item.setForeground(QColor("#15803D"))
                st_item.setBackground(QColor("#DCFCE7"))
            else:
                st_item.setForeground(QColor("#64748B"))

            self.tbl.setItem(ri, 0, st_item)
            self.tbl.setItem(ri, 1, QTableWidgetItem(row["convention"]))
            self.tbl.setItem(ri, 2, QTableWidgetItem(row["resolution"]))
            self.tbl.setItem(ri, 3, QTableWidgetItem(row["effective_date"]))
            self.tbl.setItem(ri, 4, QTableWidgetItem(", ".join(row["affected_forms"])))
            self.tbl.setItem(ri, 5, QTableWidgetItem(", ".join(row["pending_forms"]) or "—"))

        total_forms = len(self.engine.forms)
        if needs_n > 0:
            self.lbl_summary.setText(
                f"Audited {total_forms} forms against {len(self._audit_rows)} IMO regulatory rules (SOLAS, IMSBC 08-25, "
                f"Grain Code MSC.552(108), MARPOL Annex VI ECAs & CII, ISO 8217:2024, Lifting Appliances II-1/3-13, Pilot V/23).\n"
                f"Found {needs_n} IMO rule update(s) ready to apply — click 'Update ALL Forms to Latest IMO Rules' to upgrade safely."
            )
            self.btn_update_all.setEnabled(True)
        else:
            self.lbl_summary.setText(
                f"All {total_forms} forms are UP TO DATE with all {len(self._audit_rows)} active IMO regulatory rules "
                f"(including IMSBC Amdt. 08-25 MSC.575(110), SOLAS II-1/3-13, Grain Code MSC.552(108), MARPOL Annex VI ECAs & ISO 8217:2024)."
            )
            self.btn_update_all.setEnabled(False)

        self.btn_rollback.setEnabled(has_updated_master())
        log_d = load_imo_update_log()
        last_u = log_d.get("last_updated", "")
        self.lbl_log.setText(f"Last IMO Update: {last_u}" if last_u else "Original bundled library active.")

        if self._audit_rows:
            self.tbl.selectRow(0)
            self._on_row_selected()

    def _on_row_selected(self) -> None:
        ri = self.tbl.currentRow()
        if ri < 0 or ri >= len(self._audit_rows):
            self.txt_detail.clear()
            self.btn_add_bp.setEnabled(False)
            return
        row = self._audit_rows[ri]
        lines = [
            f"[{row['id']}] {row['convention']} — {row['resolution']} ({row['effective_date']})",
            f"Summary: {row['summary']}",
            "",
            "Regulatory Citation Updates:",
        ]
        for rep in row["rule"].get("replacements", []):
            f_list = ", ".join(rep.get("forms", []))
            lines.append(f"  • Forms [{f_list}]:  \"{rep.get('old')}\"  →  \"{rep.get('new')}\"")

        bp_key = row.get("recommended_blueprint", "")
        if bp_key and bp_key in MARITIME_BLUEPRINTS:
            bp_name = MARITIME_BLUEPRINTS[bp_key]["name"]
            lines.append("")
            lines.append(f"Recommended New IMO Form Available: {bp_name} (click '+ Add Recommended IMO Form' above)")
            self.btn_add_bp.setEnabled(True)
        else:
            self.btn_add_bp.setEnabled(False)

        self.txt_detail.setPlainText("\n".join(lines))

    def _on_update_all(self) -> None:
        pending_ids = [r["id"] for r in self._audit_rows if r["status"] == "Needs Update"]
        if not pending_ids:
            QMessageBox.information(self, "Already Up to Date", "All forms are already up to date with all IMO rules.")
            return
        try:
            res = apply_imo_updates(self.engine, pending_ids)
            self.did_modify = True
            self._refresh_audit()
            QMessageBox.information(
                self,
                "IMO Rules Update Complete",
                f"Applied {res['rules_applied']} IMO rule update(s) across {len(res['forms_updated'])} form(s):\n"
                f"Forms updated: {', '.join(res['forms_updated'])}\n\n"
                "All interactive Date Pickers, Time Selectors, Dropdowns, and table layouts were preserved.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "IMO Update Error", f"Failed to apply IMO updates:\n{exc}")

    def _on_update_selected(self) -> None:
        ri = self.tbl.currentRow()
        if ri < 0 or ri >= len(self._audit_rows):
            return
        row = self._audit_rows[ri]
        if row["status"] == "Up to Date":
            QMessageBox.information(self, "Up to Date", f"{row['resolution']} is already applied.")
            return
        try:
            res = apply_imo_updates(self.engine, [row["id"]])
            self.did_modify = True
            self._refresh_audit()
            QMessageBox.information(
                self,
                "Rule Applied",
                f"Applied {row['resolution']} to form(s): {', '.join(res['forms_updated']) or 'None needed'}.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "IMO Update Error", f"Failed to apply rule:\n{exc}")

    def _on_add_recommended_form(self) -> None:
        ri = self.tbl.currentRow()
        if ri < 0 or ri >= len(self._audit_rows):
            return
        bp_key = self._audit_rows[ri].get("recommended_blueprint", "")
        if not bp_key or bp_key not in MARITIME_BLUEPRINTS:
            return
        try:
            spec = get_blueprint_spec(self.engine, bp_key)
            fs = self.engine.add_or_update_custom_form(spec)
            self.did_modify = True
            self.newly_added_code = fs.code
            self._refresh_audit()
            QMessageBox.information(
                self,
                "New IMO Form Added",
                f"Generated & synced Form {fs.code}:\n{fs.title_en}\n\n"
                "It has been added to the left sidebar in Full Auto Mode.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Could not generate IMO form:\n{exc}")

    def _on_import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import External IMO Rules Pack (.json)", "", "JSON Rules Pack (*.json);;All Files (*.*)"
        )
        if not path:
            return
        try:
            raw = open(path, "r", encoding="utf-8").read()
            n = import_imo_rules_pack_json(raw)
            self._refresh_audit()
            QMessageBox.information(self, "Rules Pack Imported", f"Loaded {n} external IMO rule(s) into the update table.")
        except Exception as exc:
            QMessageBox.warning(self, "Import Error", str(exc))

    def _on_fetch_url(self) -> None:
        url, ok = QInputDialog.getText(
            self,
            "Fetch Online IMO Rules Pack",
            "Enter HTTPS URL to an IMO Rules Pack JSON (e.g. GitHub raw URL):",
        )
        if not ok or not url.strip():
            return
        try:
            n = fetch_imo_rules_pack_from_url(url.strip())
            self._refresh_audit()
            QMessageBox.information(self, "Online Rules Loaded", f"Downloaded & loaded {n} IMO rule(s).")
        except Exception as exc:
            QMessageBox.warning(self, "Online Fetch Failed", f"Could not download rules pack:\n{exc}")

    def _on_rollback(self) -> None:
        ans = QMessageBox.question(
            self,
            "Restore Original Library",
            "Revert the 68 built-in forms back to the original bundled wording? (Your custom forms and drafts are NOT deleted.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        rollback_imo_master_updates(self.engine)
        self.did_modify = True
        self._refresh_audit()
