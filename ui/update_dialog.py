import os
import threading
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from core.app_updater import (
    apply_local_update_package,
    check_github_release,
    download_asset_file,
    parse_version_tuple,
)
from core.storage import APP_VERSION


class _UpdateWorker(QThread):
    progress = Signal(int, int, str)
    check_done = Signal(dict)
    install_done = Signal(dict)
    failed = Signal(str)

    def __init__(self, mode: str, params: Dict[str, Any]):
        super().__init__()
        self.mode = mode  # "check" | "download_and_apply" | "apply_local"
        self.params = dict(params)
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            cb = lambda c, t, m: self.progress.emit(c, t, m)
            if self.mode == "check":
                info = check_github_release(
                    self.params["repo"],
                    self.params["settings"],
                )
                self.check_done.emit(info)
            elif self.mode == "download_and_apply":
                asset_name = self.params["asset_name"]
                url = self.params["url"]
                settings = self.params["settings"]
                out_dir = self.params["download_dir"]
                os.makedirs(out_dir, exist_ok=True)
                dest = os.path.join(out_dir, asset_name)
                download_asset_file(url, dest, settings, progress_cb=cb, cancel_event=self.cancel_event)
                res = apply_local_update_package(dest, progress_cb=cb, cancel_event=self.cancel_event)
                res["downloaded_path"] = dest
                self.install_done.emit(res)
            elif self.mode == "apply_local":
                res = apply_local_update_package(self.params["pkg_path"], progress_cb=cb, cancel_event=self.cancel_event)
                self.install_done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class SoftwareUpdateDialog(QDialog):
    """Check GitHub Releases for newer versions or install an update package (.exe / .zip) safely."""

    requestAppExit = Signal()
    updaterConfigSaved = Signal(dict)

    def __init__(self, settings_provider: Callable[[], Dict[str, Any]], parent=None):
        super().__init__(parent)
        self._settings_provider = settings_provider
        self._assets: List[Dict[str, Any]] = []
        self._worker: Optional[_UpdateWorker] = None
        self.setWindowTitle(f"Cập nhật Phần mềm — Personal AI Studio (Hiện tại: v{APP_VERSION})")
        self.setMinimumSize(640, 520)
        self._build_ui()
        self._load_updater_cfg()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # ---- CURRENT VERSION CARD ----
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1px solid #BFDBFE; "
            "border-left: 5px solid #1D4ED8; border-radius: 6px; }"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(3)

        self.lbl_cur_ver = QLabel(f"Phiên bản hiện tại:  v{APP_VERSION}")
        self.lbl_cur_ver.setStyleSheet("font-weight: bold; font-size: 10.5pt; color: #0F172A; border: none;")

        self.lbl_latest_ver = QLabel("Chưa kiểm tra phiên bản mới trên GitHub Releases.")
        self.lbl_latest_ver.setStyleSheet("font-size: 9pt; color: #1E40AF; border: none;")
        self.lbl_latest_ver.setWordWrap(True)

        cl.addWidget(self.lbl_cur_ver)
        cl.addWidget(self.lbl_latest_ver)
        root.addWidget(card)

        # ---- GITHUB RELEASE SOURCE ----
        gb_src = QGroupBox("1. Kiểm tra bản nâng cấp từ GitHub Releases")
        fl = QFormLayout(gb_src)
        fl.setSpacing(6)

        repo_row = QHBoxLayout()
        self.le_repo = QLineEdit()
        self.le_repo.setPlaceholderText("ví dụ: tvphonghh05b/Personal-AI-Studio")
        self.btn_check = QPushButton("🔍 Kiểm tra bản mới")
        self.btn_check.setObjectName("PrimaryBtn")
        self.btn_check.clicked.connect(self._on_check_clicked)
        repo_row.addWidget(self.le_repo, 1)
        repo_row.addWidget(self.btn_check)

        self.chk_auto_check = QCheckBox("Tự động kiểm tra phiên bản mới khi mở phần mềm (nếu có mạng)")
        self.chk_auto_check.toggled.connect(self._save_updater_cfg)

        fl.addRow("GitHub Repository:", repo_row)
        fl.addRow("", self.chk_auto_check)
        root.addWidget(gb_src)

        # ---- AVAILABLE RELEASE ASSETS & INSTALL ----
        gb_dl = QGroupBox("2. Tải & Cài đặt bản nâng cấp")
        dl = QVBoxLayout(gb_dl)
        dl.setSpacing(6)

        arow = QHBoxLayout()
        self.cb_assets = QComboBox()
        self.cb_assets.setMinimumWidth(360)
        self.btn_dl_install = QPushButton("⬇ Tải & Nâng cấp ngay")
        self.btn_dl_install.setObjectName("SaveBtn")
        self.btn_dl_install.setEnabled(False)
        self.btn_dl_install.clicked.connect(self._on_download_install)

        self.btn_local_pkg = QPushButton("📦 Cài từ file .ZIP / .EXE có sẵn...")
        self.btn_local_pkg.setObjectName("DictBtn")
        self.btn_local_pkg.setToolTip("Chọn file bản cập nhật đã tải về máy (Setup .exe, Portable .exe hoặc .zip)")
        self.btn_local_pkg.clicked.connect(self._on_install_local_package)

        arow.addWidget(QLabel("Gói tải:"))
        arow.addWidget(self.cb_assets, 1)
        arow.addWidget(self.btn_dl_install)
        dl.addLayout(arow)

        lrow = QHBoxLayout()
        lrow.addWidget(self.btn_local_pkg)
        self.btn_cancel = QPushButton("Hủy")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._on_cancel)
        lrow.addWidget(self.btn_cancel)
        lrow.addStretch()
        dl.addLayout(lrow)

        self.pbar = QProgressBar()
        self.pbar.setVisible(False)
        self.pbar.setMaximumHeight(20)
        dl.addWidget(self.pbar)
        root.addWidget(gb_dl)

        # ---- RELEASE NOTES / LOG ----
        gb_notes = QGroupBox("3. Ghi chú phiên bản & Nhật ký cập nhật")
        nl = QVBoxLayout(gb_notes)
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setPlainText(
            "• Trước khi nâng cấp, phần mềm tự động sao lưu toàn bộ Cài đặt, Chat, Từ điển và Kho Data vào thư mục:\n"
            "  %APPDATA%\\PersonalAIStudio\\update_backups\\\n"
            "• Cách nâng cấp lên phiên bản sau qua GitHub:\n"
            "  1. Đẩy mã nguồn mới lên GitHub và chạy GitHub Actions để tạo file Setup.exe / Portable.exe / .zip.\n"
            "  2. Tạo Release trên GitHub (hoặc tải file về máy) rồi mở cửa sổ này để tải & nâng cấp 1 cú bấm."
        )
        nl.addWidget(self.txt_notes, 1)
        root.addWidget(gb_notes, 1)

    def _load_updater_cfg(self) -> None:
        ucfg = dict((self._settings_provider() or {}).get("updater") or {})
        self.le_repo.setText(str(ucfg.get("github_repo", "tvphonghh05b/Personal-AI-Studio") or ""))
        self.chk_auto_check.blockSignals(True)
        self.chk_auto_check.setChecked(bool(ucfg.get("auto_check_on_start", True)))
        self.chk_auto_check.blockSignals(False)

    def _save_updater_cfg(self) -> None:
        cfg = {
            "github_repo": self.le_repo.text().strip() or "tvphonghh05b/Personal-AI-Studio",
            "auto_check_on_start": self.chk_auto_check.isChecked(),
        }
        self.updaterConfigSaved.emit(cfg)

    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_check, self.btn_dl_install, self.btn_local_pkg):
            b.setEnabled(not busy)
        if not busy:
            self.btn_dl_install.setEnabled(bool(self._assets))
        self.btn_cancel.setEnabled(busy)
        self.pbar.setVisible(busy)

    def _launch(self, mode: str, params: Dict[str, Any], status_msg: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True)
        self.pbar.setRange(0, 0)
        self.pbar.setFormat(status_msg)
        self._worker = _UpdateWorker(mode, params)
        self._worker.progress.connect(self._on_progress)
        self._worker.check_done.connect(self._on_check_done)
        self._worker.install_done.connect(self._on_install_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, cur: int, tot: int, msg: str) -> None:
        if tot > 0:
            self.pbar.setRange(0, tot)
            self.pbar.setValue(cur)
        else:
            self.pbar.setRange(0, 0)
        self.pbar.setFormat(msg)

    def _on_cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
            self.btn_cancel.setEnabled(False)

    def _on_check_clicked(self) -> None:
        self._save_updater_cfg()
        repo = self.le_repo.text().strip()
        self._launch("check", {"repo": repo, "settings": self._settings_provider() or {}}, "Đang kiểm tra GitHub Releases...")

    def _on_check_done(self, info: Dict[str, Any]) -> None:
        self._set_busy(False)
        latest = str(info.get("latest_version") or "Unknown")
        has_upd = bool(info.get("has_update"))
        pub = str(info.get("published_at") or "")
        self._assets = list(info.get("assets") or [])

        self.cb_assets.clear()
        for a in self._assets:
            self.cb_assets.addItem(f"{a['name']}  ({a['size_mb']:.1f} MB)", a)
        self.btn_dl_install.setEnabled(bool(self._assets))

        if has_upd:
            self.lbl_latest_ver.setText(f"★ Có phiên bản mới: {latest} (Ngày phát hành: {pub or 'N/A'}) — Sẵn sàng nâng cấp!")
            self.lbl_latest_ver.setStyleSheet("font-weight: bold; font-size: 9.5pt; color: #15803D; border: none;")
        else:
            self.lbl_latest_ver.setText(f"Bạn đang dùng phiên bản mới nhất ({latest} so với v{APP_VERSION}).")
            self.lbl_latest_ver.setStyleSheet("font-weight: 600; font-size: 9pt; color: #1E40AF; border: none;")

        notes = str(info.get("notes") or "").strip() or "(Không có ghi chú phát hành)"
        url_link = str(info.get("html_url") or "")
        self.txt_notes.setPlainText(
            f"Release: {info.get('release_name') or latest}\n"
            f"Link: {url_link}\n"
            f"{'=' * 56}\n\n{notes}"
        )

    def _on_download_install(self) -> None:
        idx = self.cb_assets.currentIndex()
        asset = self.cb_assets.itemData(idx) if idx >= 0 else None
        if not asset:
            QMessageBox.warning(self, "Chưa chọn gói", "Hãy bấm 'Kiểm tra bản mới' và chọn file .exe hoặc .zip cần tải.")
            return
        ans = QMessageBox.question(
            self,
            "Xác nhận nâng cấp phần mềm",
            f"Tải & nâng cấp gói:\n• {asset['name']} ({asset['size_mb']:.1f} MB)\n\n"
            "Dữ liệu cá nhân của bạn sẽ được tự động sao lưu dự phòng trước khi cập nhật.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        settings = self._settings_provider() or {}
        dl_dir = str(settings.get("last_export_dir") or os.path.expanduser("~/Downloads"))
        self._launch(
            "download_and_apply",
            {
                "asset_name": asset["name"],
                "url": asset["url"],
                "settings": settings,
                "download_dir": dl_dir,
            },
            f"Đang tải {asset['name']}...",
        )

    def _on_install_local_package(self) -> None:
        pkg, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn tệp bản cập nhật (.exe hoặc .zip)",
            str((self._settings_provider() or {}).get("last_export_dir") or os.path.expanduser("~/Downloads")),
            "Update Packages (*.exe *.zip);;Executable (*.exe);;ZIP Archive (*.zip)",
        )
        if not pkg:
            return
        ans = QMessageBox.question(
            self,
            "Cài đặt bản cập nhật từ tệp",
            f"Áp dụng gói cập nhật:\n{pkg}\n\n"
            "Phần mềm sẽ tự sao lưu dữ liệu trước khi cập nhật. Tiếp tục?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._launch("apply_local", {"pkg_path": pkg}, f"Đang áp dụng {os.path.basename(pkg)}...")

    def _on_install_done(self, res: Dict[str, Any]) -> None:
        self._set_busy(False)
        bak = str(res.get("backup_path") or "")
        bak_line = f"\n\nBản sao lưu dự phòng:\n{bak}" if bak else ""
        QMessageBox.information(
            self,
            "Đang nâng cấp phiên bản",
            str(res.get("message") or "Đã chuẩn bị cập nhật.") + bak_line,
        )
        if res.get("should_exit"):
            self.requestAppExit.emit()
            self.accept()

    def _on_failed(self, err: str) -> None:
        self._set_busy(False)
        self.txt_notes.appendPlainText(f"\n[Lỗi cập nhật]: {err}")
        QMessageBox.warning(self, "Thông báo cập nhật", err)
