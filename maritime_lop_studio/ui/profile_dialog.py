import os
from datetime import datetime
from typing import Any, Dict

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from maritime_lop_studio.core.auto_calc import SHIP_TZ_OPTIONS
from maritime_lop_studio.core.storage import backup_all_data, restore_all_data


class ShipProfileDialog(QDialog):
    """Dialog to configure Ship Particulars, Voyage Auto-Fill Defaults, Ship TZ, and Backup/Restore."""

    def __init__(self, profile: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ship Particulars, Full Auto Mode & Backup  |  Thông số Tàu")
        self.setMinimumSize(620, 660)
        self.profile = dict(profile)
        self.restored_backup = False
        self._inputs: Dict[str, QLineEdit] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        intro = QLabel(
            "Configure vessel particulars, port/voyage contacts, and Ship Time Zone once. "
            "Full Auto Mode syncs them across all 68 built-in forms and any custom LOP forms you add."
        )
        intro.setStyleSheet("color: #334E68; font-size: 9pt; padding-bottom: 2px;")
        intro.setWordWrap(True)
        root.addWidget(intro)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        inner_lay.setSpacing(8)

        # ---- GROUP 1: SHIP PARTICULARS ----
        gb_ship = QGroupBox("Vessel & Officers Particulars")
        form_ship = QFormLayout(gb_ship)
        form_ship.setSpacing(6)

        ship_defs = [
            ("vessel_name", "Vessel Name (without M/V):", "e.g. QUEEN BAY"),
            ("imo_no", "IMO Number:", "e.g. 9876543"),
            ("flag", "Flag State:", "e.g. PANAMA / VIETNAM"),
            ("call_sign", "Call Sign:", "e.g. 3FXX9"),
            ("port_of_registry", "Port of Registry:", "e.g. PANAMA"),
            ("gt", "Gross Tonnage (GT):", "e.g. 36400"),
            ("nt", "Net Tonnage (NT):", "e.g. 21500"),
            ("master_name", "Master Full Name:", "e.g. TRAN V. PHONG"),
            ("chief_officer_name", "Chief Officer Name:", ""),
            ("chief_engineer_name", "Chief Engineer Name:", ""),
        ]
        for key, label, ph in ship_defs:
            le = QLineEdit(str(self.profile.get(key, "") or ""))
            if ph:
                le.setPlaceholderText(ph)
            self._inputs[key] = le
            form_ship.addRow(label, le)
        inner_lay.addWidget(gb_ship)

        # ---- GROUP 2: CURRENT VOYAGE, CONTACTS & TIME ZONE ----
        gb_voy = QGroupBox("Current Port / Voyage Defaults & Ship Time Zone")
        form_voy = QFormLayout(gb_voy)
        form_voy.setSpacing(6)

        voy_defs = [
            ("default_port", "Current Port / Anchorage:", "e.g. SANTOS BRAZIL"),
            ("default_position", "Current Vessel Position (Lat/Long):", "e.g. LAT 23-12.0N LONG 036-24.8E"),
            ("default_voyage", "Current Voyage No.:", "e.g. 05/2026"),
            ("default_cargo", "Current Cargo Name:", "e.g. BULK SUGAR"),
            ("default_cp_date", "Charter Party Date (dd/MMM/yy):", "e.g. 12/Dec/26 (leave blank if unknown)"),
            ("default_to", "Default TO (Agents / Charterers / Terminal):", "e.g. Charterers / Local Agents"),
            ("default_cc", "Default CC (Owners / P&I / Managers):", "e.g. Owners / Charterers / P&I"),
        ]
        for key, label, ph in voy_defs:
            le = QLineEdit(str(self.profile.get(key, "") or ""))
            if ph:
                le.setPlaceholderText(ph)
            self._inputs[key] = le
            form_voy.addRow(label, le)

        # Ship Time Zone selector
        self.cb_tz = QComboBox()
        self.cb_tz.setEditable(True)
        for tz in SHIP_TZ_OPTIONS:
            self.cb_tz.addItem(tz)
        cur_tz = str(self.profile.get("ship_tz_offset", "UTC+00:00") or "UTC+00:00")
        self.cb_tz.setCurrentText(cur_tz)
        form_voy.addRow("Ship Time Zone (LT vs UTC):", self.cb_tz)

        # Auto Reference Number row
        ref_row = QHBoxLayout()
        self.le_ref_prefix = QLineEdit(str(self.profile.get("ref_prefix", "LOP") or "LOP"))
        self.le_ref_prefix.setFixedWidth(90)
        self.le_ref_prefix.setPlaceholderText("LOP")
        self.sp_ref_counter = QSpinBox()
        self.sp_ref_counter.setRange(1, 9999)
        self.sp_ref_counter.setValue(int(self.profile.get("ref_counter", 1) or 1))
        self.sp_ref_counter.setFixedWidth(85)
        ref_row.addWidget(QLabel("Prefix:"))
        ref_row.addWidget(self.le_ref_prefix)
        ref_row.addWidget(QLabel("Next Seq:"))
        ref_row.addWidget(self.sp_ref_counter)
        ref_row.addStretch(1)
        form_voy.addRow("Auto Reference No.:", ref_row)

        # Ship's Stamp PNG picker
        stamp_row = QHBoxLayout()
        self.le_stamp = QLineEdit(str(self.profile.get("stamp_image_path", "") or ""))
        self.le_stamp.setPlaceholderText("Optional transparent PNG of Ship's Stamp / Signature")
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_stamp)
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(lambda: self.le_stamp.setText(""))
        stamp_row.addWidget(self.le_stamp, 1)
        stamp_row.addWidget(btn_browse)
        stamp_row.addWidget(btn_clear)
        form_voy.addRow("Ship's Stamp (PNG):", stamp_row)

        inner_lay.addWidget(gb_voy)

        # ---- GROUP 3: AUTOMATION & EXPORT PREFERENCES ----
        gb_opts = QGroupBox("Full Auto Mode & Export Preferences")
        opt_lay = QVBoxLayout(gb_opts)
        opt_lay.setSpacing(5)

        self.chk_auto_mode = QCheckBox(
            "Full Auto Mode: Live LT ↔ UTC conversion, same-form field mirroring, and auto table math"
        )
        self.chk_auto_mode.setChecked(bool(self.profile.get("auto_mode_enabled", True)))
        opt_lay.addWidget(self.chk_auto_mode)

        self.chk_auto_dt = QCheckBox(
            "Auto-Fill Date (dd/MMM/yy) & Time (HH:MM) automatically when opening new/empty forms"
        )
        self.chk_auto_dt.setChecked(bool(self.profile.get("auto_fill_datetime", True)))
        opt_lay.addWidget(self.chk_auto_dt)

        self.chk_clean = QCheckBox(
            "Clean Print/PDF Mode: Convert chosen dropdowns & dates to crisp plain text on export (Recommended)"
        )
        self.chk_clean.setChecked(bool(self.profile.get("export_clean_text", True)))
        opt_lay.addWidget(self.chk_clean)

        self.chk_open = QCheckBox("Automatically open exported DOCX / PDF file after saving")
        self.chk_open.setChecked(bool(self.profile.get("auto_open_exported", True)))
        opt_lay.addWidget(self.chk_open)
        inner_lay.addWidget(gb_opts)

        # ---- GROUP 4: BACKUP & RESTORE ----
        gb_bak = QGroupBox("Transfer / Backup All Ship Data (Profile + Custom LOP Forms + Saved Drafts)")
        bak_lay = QHBoxLayout(gb_bak)
        btn_bak = QPushButton("Backup All Data (.zip)...")
        btn_bak.clicked.connect(self._on_backup)
        btn_res = QPushButton("Restore From Backup (.zip)...")
        btn_res.clicked.connect(self._on_restore)
        bak_lay.addWidget(btn_bak)
        bak_lay.addWidget(btn_res)
        bak_lay.addStretch(1)
        inner_lay.addWidget(gb_bak)

        scroll.setWidget(inner)
        root.addWidget(scroll, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _browse_stamp(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Ship's Stamp Image (PNG / JPG)",
            os.path.dirname(self.le_stamp.text()) if self.le_stamp.text() else "",
            "Images (*.png *.jpg *.jpeg);;All Files (*.*)",
        )
        if path:
            self.le_stamp.setText(path)

    def _on_backup(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        suggested = os.path.join(os.path.expanduser("~/Documents"), f"Maritime_LOP_Backup_{stamp}.zip")
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Save Ship Data Backup (.zip)", suggested, "ZIP Archive (*.zip)"
        )
        if not out_path:
            return
        try:
            n = backup_all_data(out_path)
            QMessageBox.information(
                self,
                "Backup Saved",
                f"Backed up {n} file(s) (Ship Particulars, Custom LOP Forms, Workspace & Drafts) to:\n{out_path}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Backup Error", f"Failed to create backup:\n{exc}")

    def _on_restore(self) -> None:
        in_path, _ = QFileDialog.getOpenFileName(
            self, "Restore Ship Data From Backup (.zip)", "", "ZIP Archive (*.zip)"
        )
        if not in_path:
            return
        ans = QMessageBox.question(
            self,
            "Restore Backup",
            "Restore Ship Particulars, Custom LOP Forms, Workspace, and Saved Drafts from this backup?\n"
            "Existing saved settings will be overwritten.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            n = restore_all_data(in_path)
            self.restored_backup = True
            QMessageBox.information(
                self,
                "Restore Complete",
                f"Restored {n} file(s) successfully. The software will reload your restored data now.",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Restore Error", f"Failed to restore backup:\n{exc}")

    def _on_save(self) -> None:
        for key, le in self._inputs.items():
            self.profile[key] = le.text().strip()
        self.profile["ship_tz_offset"] = self.cb_tz.currentText().strip() or "UTC+00:00"
        self.profile["ref_prefix"] = self.le_ref_prefix.text().strip().upper() or "LOP"
        self.profile["ref_counter"] = int(self.sp_ref_counter.value())
        self.profile["stamp_image_path"] = self.le_stamp.text().strip()
        self.profile["auto_mode_enabled"] = self.chk_auto_mode.isChecked()
        self.profile["auto_fill_datetime"] = self.chk_auto_dt.isChecked()
        self.profile["export_clean_text"] = self.chk_clean.isChecked()
        self.profile["auto_open_exported"] = self.chk_open.isChecked()
        self.accept()

    def get_profile(self) -> Dict[str, Any]:
        return self.profile
