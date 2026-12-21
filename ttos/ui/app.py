"""Main window for coordinating reader actions and presenting their results."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QListWidgetItem,
    QMessageBox,
)

from ttos.documents import Document, EpubPlan, open_document
from ttos.export import check_output_folder, export_text_pdf, prepare_audio
from ttos.ingestion.pdf_parser import DEFAULT_MARGINS
from ttos.selection_manager import PageSelectionManager
from ttos.settings import SettingsStore

from .dialogs import CpuSettingsDialog, EpubChunkDialog
from .error_logger import log_error_to_file
from .synthesis_worker import SynthesisWorker
from .ui_components import ReaderView, setup_ui


class MainWindow(ReaderView):
    def __init__(self, store: SettingsStore | None = None) -> None:
        super().__init__()
        self.setWindowTitle("TtoS")
        self.resize(1100, 720)
        self._store = store or SettingsStore()
        self._settings = self._store.load()
        self.document: Document | None = None
        self._recent_dir = Path.home()
        self._original_pixmap: QPixmap | None = None
        self._preview_index = -1
        self._highlighted_pages: set[int] = set()
        self._zoom_mode = "fit"
        self._zoom_scale = self._last_display_scale = 1.0
        self._worker: SynthesisWorker | None = None

        open_action = QAction("Open Document", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.open_document)
        self.menuBar().addAction(open_action)
        cpu_action = QAction("CPU Usage…", self)
        cpu_action.triggered.connect(self._open_cpu_settings)
        self.menuBar().addMenu("Settings").addAction(cpu_action)
        setup_ui(self)
        self.preview_scroll.viewport().installEventFilter(self)

        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(350)
        self._selection_timer.timeout.connect(self._persist_selections)
        self.ranges_input.editingFinished.connect(self._flush_pending_selection)
        self._synth_tick = QTimer(self)
        self._synth_tick.setInterval(1000)
        self._synth_tick.timeout.connect(self._on_synth_tick)

        with (
            QSignalBlocker(self.compute_combo),
            QSignalBlocker(self.per_page_check),
            QSignalBlocker(self.auto_hf_check),
        ):
            self.compute_combo.setCurrentText(self._settings.device)
            self.per_page_check.setChecked(self._settings.export.per_page)
            self.auto_hf_check.setChecked(self._settings.export.auto_hf)
        self.output_dir_edit.setText(self._settings.export.output_dir_manual)
        self._update_crop_overlay_for_current()
        self._apply_cpu_settings()
        if self._store.warning:
            self.statusBar().showMessage(self._store.warning, 10000)

    def _report_error(self, operation: str, error: Exception, path=None) -> None:
        context = {"operation": operation}
        if path:
            context["path"] = str(path)
        log = log_error_to_file(error, context)
        detail = f" (see {log.name})" if log else ""
        self.statusBar().showMessage(f"{operation}: {error}{detail}", 10000)

    def _save_settings(self):
        try:
            self._store.save(self._settings)
        except (OSError, ValueError, TypeError) as exc:
            self._report_error("Failed to save settings", exc, self._store.path)
            return False
        return True

    def _apply_cpu_settings(self) -> None:
        try:
            self._settings.cpu.apply()
        except Exception as exc:
            self._report_error("Could not apply CPU settings", exc)

    def _open_cpu_settings(self) -> None:
        dialog = CpuSettingsDialog(self, current=self._settings.cpu)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._settings.cpu = dialog.get_values()
            self._apply_cpu_settings()
            self._save_settings()
        dialog.deleteLater()

    def _on_compute_changed(self, index: int) -> None:
        self._settings.device = self.compute_combo.itemText(index)
        self._save_settings()

    def _on_per_page_toggled(self, checked: bool) -> None:
        self._settings.export.per_page = checked
        self._save_settings()

    def _on_auto_hf_toggled(self, checked: bool) -> None:
        self._settings.export.auto_hf = checked
        self._save_settings()
        if not (checked and self.document and self.document.pdf):
            return
        try:
            margins = self.document.pdf.detect_margins()
        except Exception as exc:
            self._report_error("Header/footer detection failed", exc, self.document.path)
            return
        if margins:
            self.document.pdf.crop.margins = margins
            self._update_crop_overlay_for_current()
            self._persist_selections()
        else:
            self.statusBar().showMessage("No repeating header or footer detected", 4000)

    def _browse_output_dir(self) -> None:
        start = self.output_dir_edit.text() or str(self._recent_dir)
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder", start)
        if folder:
            self.output_dir_edit.setText(folder)
            self._on_output_dir_edited()

    def _on_output_dir_edited(self) -> None:
        folder = self.output_dir_edit.text().strip()
        self._settings.export.set_folder(folder)
        if not folder and self.document:
            self.output_dir_edit.setText(str(self.document.path.parent))
        self._save_settings()

    def open_document(self) -> None:
        filters = "Documents (*.pdf *.docx *.epub);;PDF (*.pdf);;Word (*.docx);;EPUB (*.epub)"
        path, _ = QFileDialog.getOpenFileName(self, "Open Document", str(self._recent_dir), filters)
        if path:
            self.load_document(Path(path))

    def load_document(self, path: Path) -> None:
        self._flush_pending_selection()
        try:
            candidate = open_document(path, self._settings, choose_chunks=self._choose_chunks)
        except Exception as exc:
            self._report_error(f"Failed to open {path.suffix[1:].upper()}", exc, path)
            return
        if candidate is None:
            self.statusBar().showMessage("EPUB import canceled", 4000)
            return
        if self.document:
            self._close_document()
        self.document = candidate
        self._recent_dir = candidate.path.parent
        self._display_document(candidate)
        if candidate.epub_overrides:
            self._persist_selections()

    def _choose_chunks(self, plan: EpubPlan) -> EpubPlan | None:
        dialog = EpubChunkDialog(
            chapters=plan.chapters,
            analyses=plan.analyses,
            config=plan.config,
            overrides=plan.overrides,
            file_hash=plan.overrides.file_hash,
            parent=self,
        )
        try:
            result = dialog.exec()
            values = dialog.results()
            if values["skip"]:
                plan.skip = True
                return plan
            if result == QDialog.DialogCode.Accepted:
                return EpubPlan(chapters=plan.chapters, **values)
            return None
        finally:
            dialog.deleteLater()

    def _display_document(self, doc: Document) -> None:
        self.pages_list.clear()
        self._highlighted_pages.clear()
        for i, section in enumerate(doc.sections):
            label = f"{i + 1}- {section.title}" if doc.format == "EPUB" else section.title
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setToolTip(section.excerpt)
            self.pages_list.addItem(item)
        total = len(doc.sections)
        self.range_from.setMaximum(total)
        self.range_to.setMaximum(total)
        self.range_from.setValue(1)
        self.range_to.setValue(min(5, total))
        self._sync_parts()
        self.synth_status.clear()
        self.output_name_edit.setText(doc.output_name)
        self.statusBar().showMessage(
            doc.warning or f"Loaded {doc.format} with {total} sections", 7000
        )
        folder = self._settings.export.folder_for(doc.path)
        self.output_dir_edit.clear()
        try:
            check_output_folder(folder)
            self.output_dir_edit.setText(str(folder))
        except OSError as exc:
            self._settings.export.set_folder("")
            self._report_error(
                "Output folder is not writable. Choose an output folder", exc, folder
            )
        self.pages_list.setCurrentRow(0)
        self._show_preview(self.pages_list.item(0))

    def _close_document(self) -> None:
        if self.document:
            try:
                self.document.close()
            except Exception as exc:
                self._report_error("Could not close document", exc, self.document.path)
            self.document = None

    def closeEvent(self, event) -> None:
        self._flush_pending_selection()
        if self._worker is not None:
            self.statusBar().showMessage(
                "Please wait for audio export to finish before closing", 5000
            )
            event.ignore()
            return
        self._close_document()
        super().closeEvent(event)

    @property
    def selection_manager(self) -> PageSelectionManager:
        if not self.document:
            raise RuntimeError("Open a document first")
        return self.document.selection

    def _flush_pending_selection(self) -> None:
        if self._selection_timer.isActive():
            self._persist_selections()

    def _persist_selections(self) -> None:
        self._selection_timer.stop()
        if self.document:
            self.document.remember(self._settings)
        self._save_settings()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        self._show_preview(item)

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        self.selection_manager.toggle_page(item.data(Qt.ItemDataRole.UserRole) + 1)
        self._selection_changed()
        self._show_preview(item)

    def _select_all(self, state: bool) -> None:
        if self.document:
            if state:
                self.selection_manager.select_all()
            else:
                self.selection_manager.clear_all()
            self._selection_changed()

    def _add_range_from_to(self) -> None:
        if self.document:
            self.selection_manager.add_range(self.range_from.value(), self.range_to.value())
            self._selection_changed()

    def _on_ranges_edited(self, text: str) -> None:
        if self.document:
            self.selection_manager.update_selection_from_text(
                self.selection_manager.get_current_part_num(), text
            )
            self._selection_changed(typing=True)

    def _selection_changed(self, *, typing: bool = False) -> None:
        self._display_selection(typing)
        if typing:
            self._selection_timer.start()
        else:
            self._persist_selections()

    def _display_selection(self, typing=False) -> None:
        if not typing:
            with QSignalBlocker(self.ranges_input):
                self.ranges_input.setText(self.selection_manager.get_current_raw_text())
        pages = self.selection_manager.get_current_pages()
        # Only update rows whose highlight changed since the previous edit.
        selected = QBrush(QColor(200, 230, 255))
        for page in self._highlighted_pages ^ pages:
            self.pages_list.item(page - 1).setBackground(selected if page in pages else QBrush())
        self._highlighted_pages = pages.copy()
        self.selection_label.setText(f"{len(pages)} pages selected")

    def _sync_parts(self) -> None:
        with QSignalBlocker(self.part_combo):
            self.part_combo.clear()
            for number in self.selection_manager.get_parts():
                self.part_combo.addItem(f"Part {number}")
            self.part_combo.setCurrentIndex(self.selection_manager.get_current_part_num() - 1)
        self._display_selection()

    def _on_part_changed(self, index: int) -> None:
        if self.document and index >= 0:
            self._flush_pending_selection()
            self.selection_manager.switch_part(index + 1)
            self._display_selection()

    def _on_add_part(self) -> None:
        if self.document:
            self.selection_manager.add_part()
            self._sync_parts()
            self._persist_selections()

    def _on_remove_part(self) -> None:
        if self.document and len(self.selection_manager.get_parts()) > 1:
            self.selection_manager.remove_part()
            self._sync_parts()
            self._persist_selections()

    def _show_preview(self, item: QListWidgetItem | None) -> None:
        self._original_pixmap = None
        self.preview_label.clear()
        if not self.document or not item:
            return
        index = item.data(Qt.ItemDataRole.UserRole)
        self._preview_index = index
        self.preview_label.set_page_index(index)
        self._update_crop_overlay_for_current()
        if not self.document.pdf:
            self.preview_label.setText(self.document.sections[index].text[:5000] or "(blank)")
            self.preview_label.adjustSize()
            return
        try:
            pix = self.document.pdf.render(index)
            image = QImage(
                pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888
            )
            self._original_pixmap = QPixmap.fromImage(image.copy())
            self._update_fit_to_page()
        except Exception as exc:
            self.preview_label.setText(f"Error rendering page {index + 1}: {exc}")
            self._report_error(f"Could not preview page {index + 1}", exc, self.document.path)

    def _update_crop_overlay_for_current(self) -> None:
        margins = self._settings.crop_global
        if self.document and self.document.pdf:
            crop = self.document.pdf.crop
            margins = (
                crop.for_page(self._preview_index)
                if self.crop_scope_combo.currentIndex()
                else crop.margins
            )
        self.preview_label.set_crop_percents(*margins)
        top, bottom, left, right = margins
        self.crop_value_label.setText(
            f"Top {top:.0%}, Bottom {bottom:.0%} · Left {left:.0%}, Right {right:.0%}"
        )

    def _on_crop_scope_changed(self, index: int) -> None:
        self._update_crop_overlay_for_current()

    def _on_crop_reset_clicked(self) -> None:
        if self.crop_scope_combo.currentIndex() == 1:
            if self.document and self.document.pdf:
                self.document.pdf.crop.per_page.pop(self._preview_index, None)
                self._update_crop_overlay_for_current()
                self._persist_selections()
        else:
            self._on_crop_changed(*DEFAULT_MARGINS, self._preview_index)

    def _on_crop_changed(self, top, bottom, left, right, page_index) -> None:
        margins = (top, bottom, left, right)
        pdf = self.document.pdf if self.document else None
        if self.crop_scope_combo.currentIndex() == 1:
            if not pdf or page_index < 0:
                return
            pdf.crop.per_page[page_index] = margins
        else:
            self._settings.crop_global = margins
            if pdf:
                pdf.crop.margins = margins
        self._update_crop_overlay_for_current()
        self._persist_selections()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_fit_to_page()

    def _update_fit_to_page(self) -> None:
        pix = self._original_pixmap
        if not pix or pix.isNull():
            return
        viewport = self.preview_scroll.viewport()
        scale = self._zoom_scale
        if self._zoom_mode == "fit":
            scale = min(
                max(1, viewport.width() - 8) / pix.width(),
                max(1, viewport.height() - 8) / pix.height(),
            )
        self.preview_label.setPixmap(
            pix.scaled(
                max(1, int(pix.width() * scale)),
                max(1, int(pix.height() * scale)),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.preview_label.adjustSize()
        self.preview_label.update()
        self._last_display_scale = scale
        self.zoom_label.setText(f"{scale:.0%}" + (" (Fit)" if self._zoom_mode == "fit" else ""))

    def eventFilter(self, obj, event) -> bool:
        if (
            event.type() == QEvent.Type.Wheel
            and obj is self.preview_scroll.viewport()
            and self._original_pixmap is not None
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            dy = event.angleDelta().y() or event.pixelDelta().y()
            if dy:
                self._on_zoom_step(1 if dy > 0 else -1)
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def _on_zoom_step(self, direction: int) -> None:
        self._zoom_mode = "manual"
        factor = 1.25 if direction > 0 else 0.8
        self._zoom_scale = max(0.05, min(8.0, self._last_display_scale * factor))
        self._update_fit_to_page()

    def _on_zoom_fit(self) -> None:
        self._zoom_mode = "fit"
        self._update_fit_to_page()

    def _on_export_text_pdf(self) -> None:
        if not self.document:
            self.synth_status.setText("Open a document first")
            return
        folder = Path(self.output_dir_edit.text().strip() or Path.home())
        try:
            target = export_text_pdf(self.document, folder, self.output_name_edit.text())
        except Exception as exc:
            self.synth_status.setText(f"Export failed: {exc}")
            self._report_error("Text PDF export failed", exc, self.document.path)
            return
        self.synth_status.setText("Exported cleaned text PDF")
        self.statusBar().showMessage(f"Saved: {target}", 5000)

    def _on_synthesize(self) -> None:
        if not self.document:
            self.synth_status.setText("Open a document first")
            return
        folder = self.output_dir_edit.text().strip()
        if not folder:
            self.synth_status.setText("Select an output folder")
            return
        try:
            export = prepare_audio(
                self.document,
                Path(folder),
                self.model_combo.currentText(),
                name=self.output_name_edit.text(),
                per_page=self._settings.export.per_page,
                device=self._settings.device,
            )
        except Exception as exc:
            self.synth_status.setText(str(exc))
            self._report_error("Cannot prepare audio", exc, self.document.path)
            return
        if export.model != self.model_combo.currentText():
            self.model_combo.setCurrentText(export.model)
            self.statusBar().showMessage(f"Switched to {export.model} for the selected text", 4000)
        self.generate_btn.setEnabled(False)
        self.synth_part_progress.setVisible(True)
        self.synth_part_progress.setValue(0)
        self.synth_part_progress.setFormat("00:00 elapsed · ~--:-- left")
        self.synth_status.setText("Processing…")
        self._synth_start_time = time.monotonic()
        self._synth_tick.start()
        self._worker = SynthesisWorker(export, self)
        self._worker.finished.connect(self._on_synth_finished)
        self._worker.progress.connect(self._on_synth_progress)
        self._worker.start()

    def _on_synth_progress(self, percent: int) -> None:
        self.synth_part_progress.setValue(percent)
        self._on_synth_tick()

    def _on_synth_tick(self) -> None:
        elapsed = time.monotonic() - self._synth_start_time
        percent = self.synth_part_progress.value()
        eta = _fmt_hms(elapsed * (100 - percent) / percent) if percent else "--:--"
        self.synth_part_progress.setFormat(f"{_fmt_hms(elapsed)} elapsed · ~{eta} left")

    def _on_synth_finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        self._synth_tick.stop()
        self.generate_btn.setEnabled(True)
        self.synth_part_progress.setVisible(False)
        worker.deleteLater()
        if worker.error:
            self._report_error(f"{worker.export.model} synthesis failed", worker.error)
            self.synth_status.setText("Audio export failed")
            QMessageBox.critical(self, "Synthesis Error", str(worker.error))
        else:
            self.synth_status.setText(f"Done. Saved {len(worker.saved)} file(s).")
            self.statusBar().showMessage("Synthesis complete", 3000)


def _fmt_hms(seconds: float) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return (f"{h:02d}:" if h else "") + f"{m:02d}:{s:02d}"


def run() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("TtoS")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
