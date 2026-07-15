"""
PhotoCull - a from-scratch Lightroom-style culling / auto-edit / organizing app.

Run with:  python3 main.py

Workflow:
  1. Pick a folder -> Scan (reads EXIF for every photo/RAW file)
  2. Review tab -> shows duplicate clusters and blurry/hazy shots for confirmation
  3. Auto-Edit tab -> batch-applies white balance / contrast / saturation / sharpening
     to the keeper photos, writes to a new output folder (originals untouched)
  4. Organize tab -> files keepers into By Date / By Location / By Species folders
     (hardlinked, so it costs ~0 extra disk space)
"""

import sys
import os
from io import BytesIO

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QFileDialog, QProgressBar, QTabWidget, QListWidget,
    QListWidgetItem, QCheckBox, QSlider, QGroupBox, QFormLayout, QSpinBox,
    QDoubleSpinBox, QMessageBox, QSplitter, QTextEdit
)
from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from core.scanner import scan_folder, PhotoRecord
from core.dedupe import compute_hashes, group_duplicates
from core.blur_detector import analyze_sharpness, DEFAULT_SHARPNESS_THRESHOLD, DEFAULT_HAZE_THRESHOLD
from core.auto_editor import EditSettings, batch_auto_edit
from core.organizer import organize_by_date, organize_by_location, organize_by_species
from core.species_id import iNaturalistClassifier, tag_species


# ---------------------------------------------------------------------------
# Background worker thread so the UI never freezes during folder scans /
# hashing / blur analysis / editing / organizing.
# ---------------------------------------------------------------------------
class PipelineWorker(QThread):
    progress = Signal(int, int, str)   # current, total, label
    status = Signal(str)
    finished_stage = Signal(str, object)  # stage_name, result_payload
    error = Signal(str)

    def __init__(self, stage: str, **kwargs):
        super().__init__()
        self.stage = stage
        self.kwargs = kwargs

    def run(self):
        try:
            if self.stage == "scan":
                folder = self.kwargs["folder"]
                self.status.emit(f"Scanning {folder} ...")
                records = scan_folder(folder, recursive=True,
                                       progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                self.status.emit(f"Found {len(records)} photos. Hashing for duplicates ...")
                hashes = compute_hashes(records, progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                groups = group_duplicates(records, hashes, keep_strategy="raw_preferred")
                self.status.emit("Checking sharpness / haze ...")
                analyze_sharpness(records, progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                self.finished_stage.emit("scan", {"records": records, "dup_groups": groups})

            elif self.stage == "edit":
                records = self.kwargs["records"]
                settings = self.kwargs["settings"]
                output_dir = self.kwargs["output_dir"]
                self.status.emit("Auto-editing keeper photos ...")
                paths = batch_auto_edit(records, settings, output_dir,
                                         progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                self.finished_stage.emit("edit", {"paths": paths})

            elif self.stage == "organize":
                records = self.kwargs["records"]
                output_root = self.kwargs["output_root"]
                by_date = self.kwargs["by_date"]
                by_location = self.kwargs["by_location"]
                by_species = self.kwargs.get("by_species", False)
                if by_date:
                    self.status.emit("Organizing by date ...")
                    organize_by_date(records, output_root)
                if by_location:
                    self.status.emit("Organizing by location (needs internet for geocoding) ...")
                    organize_by_location(records, output_root,
                                          progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                if by_species:
                    self.status.emit("Filing into species folders ...")
                    organize_by_species(records, output_root)
                self.finished_stage.emit("organize", {})

            elif self.stage == "species_id":
                records = self.kwargs["records"]
                jwt_token = self.kwargs["jwt_token"]
                self.status.emit("Identifying species via iNaturalist (this hits a rate-limited API — go slow) ...")
                classifier = iNaturalistClassifier(jwt_token=jwt_token, confidence_threshold=0.4, debug=True)
                tag_species(records, classifier,
                            progress_callback=lambda i, t, f: self.progress.emit(i, t, f))
                self.finished_stage.emit("species_id", {"records": records})

        except Exception as e:
            self.error.emit(str(e))


def pil_to_pixmap(img: Image.Image) -> QPixmap:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    qimg = QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg)


def load_thumb_pixmap(record: PhotoRecord, size=140) -> QPixmap:
    try:
        if record.is_raw:
            import rawpy
            with rawpy.imread(record.path) as raw:
                thumb = raw.extract_thumb()
                if thumb.format.name == "JPEG":
                    img = Image.open(BytesIO(thumb.data))
                else:
                    img = Image.fromarray(raw.postprocess(half_size=True, use_camera_wb=True))
        else:
            img = Image.open(record.path)
        img = img.convert("RGB")
        img.thumbnail((size, size))
        return pil_to_pixmap(img)
    except Exception:
        pm = QPixmap(size, size)
        pm.fill(Qt.darkGray)
        return pm


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PhotoCull")
        self.resize(1150, 750)

        self.records: list[PhotoRecord] = []
        self.dup_groups: list[list[PhotoRecord]] = []
        self.source_folder: str = ""

        self._build_ui()

    # ---- UI construction -------------------------------------------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # Top bar: folder picker + scan
        top_bar = QHBoxLayout()
        self.folder_label = QLabel("No folder selected")
        choose_btn = QPushButton("Choose Folder…")
        choose_btn.clicked.connect(self.choose_folder)
        self.scan_btn = QPushButton("Scan Folder")
        self.scan_btn.setEnabled(False)
        self.scan_btn.clicked.connect(self.start_scan)
        top_bar.addWidget(choose_btn)
        top_bar.addWidget(self.folder_label, stretch=1)
        top_bar.addWidget(self.scan_btn)
        root.addLayout(top_bar)

        # Progress
        self.progress_bar = QProgressBar()
        self.status_label = QLabel("Ready.")
        root.addWidget(self.progress_bar)
        root.addWidget(self.status_label)

        # Tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, stretch=1)

        self.tabs.addTab(self._build_review_tab(), "1. Review (Duplicates + Blur/Haze)")
        self.tabs.addTab(self._build_edit_tab(), "2. Auto-Edit")
        self.tabs.addTab(self._build_species_tab(), "3. Species ID")
        self.tabs.addTab(self._build_organize_tab(), "4. Organize")

    def _build_review_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel(
            "Duplicate clusters and blurry/hazy shots appear below after scanning.\n"
            "Uncheck 'Reject' on anything you want to keep despite the flag."
        ))
        self.review_list = QListWidget()
        self.review_list.setIconSize(self.review_list.iconSize())
        layout.addWidget(self.review_list, stretch=1)

        summary_row = QHBoxLayout()
        self.summary_label = QLabel("Scan a folder to begin.")
        summary_row.addWidget(self.summary_label)
        layout.addLayout(summary_row)

        return w

    def _build_edit_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        settings_group = QGroupBox("Auto-Edit Settings")
        form = QFormLayout(settings_group)

        self.wb_checkbox = QCheckBox("Auto white balance")
        self.wb_checkbox.setChecked(True)
        form.addRow(self.wb_checkbox)

        self.contrast_spin = QDoubleSpinBox()
        self.contrast_spin.setRange(0.0, 2.0)
        self.contrast_spin.setSingleStep(0.1)
        self.contrast_spin.setValue(1.0)
        form.addRow("Contrast strength", self.contrast_spin)

        self.saturation_spin = QDoubleSpinBox()
        self.saturation_spin.setRange(0.5, 2.0)
        self.saturation_spin.setSingleStep(0.05)
        self.saturation_spin.setValue(1.12)
        form.addRow("Saturation boost", self.saturation_spin)

        self.sharpen_spin = QDoubleSpinBox()
        self.sharpen_spin.setRange(0.0, 2.0)
        self.sharpen_spin.setSingleStep(0.1)
        self.sharpen_spin.setValue(0.6)
        form.addRow("Sharpen amount", self.sharpen_spin)

        self.denoise_checkbox = QCheckBox("Denoise (slower, useful for high-ISO shots)")
        form.addRow(self.denoise_checkbox)

        layout.addWidget(settings_group)

        out_row = QHBoxLayout()
        self.edit_output_label = QLabel("Output folder: (not set)")
        choose_out_btn = QPushButton("Choose Output Folder…")
        choose_out_btn.clicked.connect(self.choose_edit_output)
        out_row.addWidget(self.edit_output_label, stretch=1)
        out_row.addWidget(choose_out_btn)
        layout.addLayout(out_row)

        self.run_edit_btn = QPushButton("Auto-Edit All Keeper Photos")
        self.run_edit_btn.setEnabled(False)
        self.run_edit_btn.clicked.connect(self.run_auto_edit)
        layout.addWidget(self.run_edit_btn)

        layout.addStretch()
        self.edit_output_dir = ""
        return w

    def _build_species_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel(
            "Species ID uses iNaturalist's computer vision API — free, but needs\n"
            "a personal access token that expires every 24 hours.\n\n"
            "One-time steps each session:\n"
            "  1. Log into inaturalist.org in your browser\n"
            "  2. Visit https://www.inaturalist.org/users/api_token\n"
            "  3. Copy the token shown and paste it below"
        ))

        from PySide6.QtWidgets import QLineEdit
        self.jwt_input = QLineEdit()
        self.jwt_input.setPlaceholderText("Paste your iNaturalist JWT token here")
        self.jwt_input.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.jwt_input)

        self.run_species_btn = QPushButton("Identify Species for Keeper Photos")
        self.run_species_btn.setEnabled(False)
        self.run_species_btn.clicked.connect(self.run_species_id)
        layout.addWidget(self.run_species_btn)

        layout.addWidget(QLabel(
            "\nNote: this calls an external API per photo, rate-limited to 60/min,\n"
            "so a big folder will take a while. GPS + date from EXIF are sent\n"
            "along automatically to improve accuracy."
        ))

        layout.addStretch()
        return w

    def _build_organize_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        self.by_date_checkbox = QCheckBox("Organize By Date  (Year / YYYY-MM-DD)")
        self.by_date_checkbox.setChecked(True)
        self.by_location_checkbox = QCheckBox("Organize By Location  (reverse-geocoded GPS — needs internet)")
        self.by_location_checkbox.setChecked(True)
        self.by_species_checkbox = QCheckBox("Organize By Species  (run '3. Species ID' tab first)")
        self.by_species_checkbox.setChecked(False)
        layout.addWidget(self.by_date_checkbox)
        layout.addWidget(self.by_location_checkbox)
        layout.addWidget(self.by_species_checkbox)

        out_row = QHBoxLayout()
        self.organize_output_label = QLabel("Output folder: (not set)")
        choose_out_btn = QPushButton("Choose Output Folder…")
        choose_out_btn.clicked.connect(self.choose_organize_output)
        out_row.addWidget(self.organize_output_label, stretch=1)
        out_row.addWidget(choose_out_btn)
        layout.addLayout(out_row)

        self.run_organize_btn = QPushButton("Organize Keeper Photos")
        self.run_organize_btn.setEnabled(False)
        self.run_organize_btn.clicked.connect(self.run_organize)
        layout.addWidget(self.run_organize_btn)

        layout.addStretch()
        self.organize_output_dir = ""
        return w

    # ---- Actions -----------------------------------------------------
    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose Photo Folder")
        if folder:
            self.source_folder = folder
            self.folder_label.setText(folder)
            self.scan_btn.setEnabled(True)

    def choose_edit_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose Auto-Edit Output Folder")
        if folder:
            self.edit_output_dir = folder
            self.edit_output_label.setText(f"Output folder: {folder}")

    def choose_organize_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose Organize Output Folder")
        if folder:
            self.organize_output_dir = folder
            self.organize_output_label.setText(f"Output folder: {folder}")

    def start_scan(self):
        self.scan_btn.setEnabled(False)
        self.progress_bar.setValue(0)
        self.worker = PipelineWorker("scan", folder=self.source_folder)
        self.worker.progress.connect(self.on_progress)
        self.worker.status.connect(self.status_label.setText)
        self.worker.finished_stage.connect(self.on_scan_finished)
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def on_progress(self, current, total, label):
        if total > 0:
            self.progress_bar.setMaximum(total)
            self.progress_bar.setValue(current)
        self.status_label.setText(f"{label}  ({current}/{total})")

    def on_scan_finished(self, stage, payload):
        self.records = payload["records"]
        self.dup_groups = payload["dup_groups"]
        self.scan_btn.setEnabled(True)
        self.run_edit_btn.setEnabled(True)
        self.run_organize_btn.setEnabled(True)
        self.run_species_btn.setEnabled(True)
        self.status_label.setText("Scan complete.")
        self._populate_review_list()

    def _populate_review_list(self):
        self.review_list.clear()
        n_dupes = sum(1 for r in self.records if r.is_duplicate_of)
        n_blurry = sum(1 for r in self.records if r.is_blurry)
        self.summary_label.setText(
            f"{len(self.records)} photos scanned · {n_dupes} duplicates flagged · {n_blurry} blurry/hazy flagged"
        )

        for group in self.dup_groups:
            header = QListWidgetItem(f"— Duplicate cluster ({len(group)} photos) —")
            header.setFlags(Qt.NoItemFlags)
            self.review_list.addItem(header)
            for rec in group:
                self._add_review_item(rec, reason="duplicate" if rec.is_duplicate_of else "kept (best of cluster)")

        blurry_only = [r for r in self.records if r.is_blurry and not r.is_duplicate_of]
        if blurry_only:
            header = QListWidgetItem(f"— Blurry / hazy ({len(blurry_only)} photos) —")
            header.setFlags(Qt.NoItemFlags)
            self.review_list.addItem(header)
            for rec in blurry_only:
                self._add_review_item(rec, reason=f"blur score {rec.blur_score:.0f}")

    def _add_review_item(self, rec: PhotoRecord, reason: str):
        item = QListWidgetItem()
        item.setSizeHint(self.review_list.sizeHint())
        widget = QWidget()
        row = QHBoxLayout(widget)
        thumb_label = QLabel()
        thumb_label.setPixmap(load_thumb_pixmap(rec, size=90))
        row.addWidget(thumb_label)
        text = QLabel(f"{rec.filename}\n{reason}")
        row.addWidget(text, stretch=1)
        reject_checkbox = QCheckBox("Reject")
        reject_checkbox.setChecked(True)
        reject_checkbox.stateChanged.connect(
            lambda state, r=rec: self._toggle_reject(r, state)
        )
        row.addWidget(reject_checkbox)
        self.review_list.addItem(item)
        self.review_list.setItemWidget(item, widget)

    def _toggle_reject(self, rec: PhotoRecord, state):
        # Unchecking "Reject" means: keep this photo despite the flag
        keep_anyway = (state == 0)
        if keep_anyway:
            rec.is_duplicate_of = None
            rec.is_blurry = False

    def get_keeper_records(self) -> list[PhotoRecord]:
        return [r for r in self.records if not r.is_duplicate_of and not r.is_blurry]

    def run_auto_edit(self):
        if not self.edit_output_dir:
            QMessageBox.warning(self, "No output folder", "Choose an output folder first.")
            return
        keepers = self.get_keeper_records()
        if not keepers:
            QMessageBox.information(self, "Nothing to edit", "No keeper photos found — scan a folder first.")
            return

        settings = EditSettings(
            auto_white_balance=self.wb_checkbox.isChecked(),
            contrast_strength=self.contrast_spin.value(),
            saturation_boost=self.saturation_spin.value(),
            sharpen_amount=self.sharpen_spin.value(),
            denoise=self.denoise_checkbox.isChecked(),
        )
        self.run_edit_btn.setEnabled(False)
        self.worker = PipelineWorker("edit", records=keepers, settings=settings, output_dir=self.edit_output_dir)
        self.worker.progress.connect(self.on_progress)
        self.worker.status.connect(self.status_label.setText)
        self.worker.finished_stage.connect(self.on_edit_finished)
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def on_edit_finished(self, stage, payload):
        self.run_edit_btn.setEnabled(True)
        QMessageBox.information(self, "Done", f"Edited {len(payload['paths'])} photos → {self.edit_output_dir}")

    def run_species_id(self):
        token = self.jwt_input.text().strip()
        if not token:
            QMessageBox.warning(self, "No token", "Paste your iNaturalist JWT token first (see instructions above).")
            return
        keepers = self.get_keeper_records()
        if not keepers:
            QMessageBox.information(self, "Nothing to identify", "No keeper photos found — scan a folder first.")
            return
        self.run_species_btn.setEnabled(False)
        self.worker = PipelineWorker("species_id", records=keepers, jwt_token=token)
        self.worker.progress.connect(self.on_progress)
        self.worker.status.connect(self.status_label.setText)
        self.worker.finished_stage.connect(self.on_species_id_finished)
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def on_species_id_finished(self, stage, payload):
        self.run_species_btn.setEnabled(True)
        identified = sum(1 for r in payload["records"] if r.species)
        QMessageBox.information(
            self, "Done",
            f"Identified {identified} of {len(payload['records'])} photos.\n"
            f"If this looks wrong (0 identified, or names look off), check the terminal "
            f"output — debug mode logs the raw API response on any parse miss."
        )

    def run_organize(self):
        if not self.organize_output_dir:
            QMessageBox.warning(self, "No output folder", "Choose an output folder first.")
            return
        keepers = self.get_keeper_records()
        self.run_organize_btn.setEnabled(False)
        self.worker = PipelineWorker(
            "organize", records=keepers, output_root=self.organize_output_dir,
            by_date=self.by_date_checkbox.isChecked(),
            by_location=self.by_location_checkbox.isChecked(),
            by_species=self.by_species_checkbox.isChecked(),
        )
        self.worker.progress.connect(self.on_progress)
        self.worker.status.connect(self.status_label.setText)
        self.worker.finished_stage.connect(lambda s, p: self.on_organize_finished())
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def on_organize_finished(self):
        self.run_organize_btn.setEnabled(True)
        QMessageBox.information(self, "Done", f"Organized into {self.organize_output_dir}")

    def on_error(self, message):
        QMessageBox.critical(self, "Error", message)
        self.scan_btn.setEnabled(True)
        self.run_edit_btn.setEnabled(True)
        self.run_organize_btn.setEnabled(True)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
