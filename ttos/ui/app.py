from __future__ import annotations
import sys
import os
import json
import time
from pathlib import Path
import unicodedata

# Qt imports
from PySide6.QtCore import Qt, QTimer, QSignalBlocker, QThread, Signal
from PySide6.QtGui import QImage, QPixmap, QAction, QBrush, QColor
from PySide6.QtWidgets import QMainWindow, QFileDialog, QListWidgetItem, QDialog, QApplication, QMessageBox

from .cpu_settings_dialog import CpuSettingsDialog
from .epub_chunk_dialog import EpubChunkDialog
from .selection_manager import PageSelectionManager, PartSelection
from .language_utils import (
    detect_text_script,
    auto_select_compatible_model,
    validate_model_for_text,
)
from .tts_kokoro import (
    split_text_chunks,
    find_kokoro_onnx_files,
    kokoro_create_audio,
)
from .path_utils import get_models_path
from ttos.ingestion.epub_chunking import (
    analyze_book,
    compute_file_hash,
    extract_overrides,
    build_chunk_segments,
    BookChunkingOverrides,
    ChunkingConfig,
    store_overrides,
    clear_overrides,
)
from .ui_components import setup_ui
from .crop_overlay import CropOverlayLabel
from .pdf_utils import get_app_root
from .error_logger import log_error_to_file, log_info_to_file
from ttos.ingestion.header_footer import detect_header_footer_bands
from ttos.ingestion.cleaners import basic_clean


PROJECT_ROOT = get_app_root()
MODELS_ROOT = get_models_path()
if MODELS_ROOT.name.lower() == "models":
    _KOKORO_SEARCH_ROOT = MODELS_ROOT.parent
else:
    _KOKORO_SEARCH_ROOT = MODELS_ROOT
SETTINGS_DIR = PROJECT_ROOT / ".settings"
SETTINGS_PATH = SETTINGS_DIR / "app_settings.json"

## CpuSettingsDialog now imported from dedicated module


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Book Audio – Selector + Synthesis (Stage 03)")
        self.resize(1100, 720)

        # State
        self._recent_dir = None
        self._pdf_path = None
        self._doc = None
        self._text_pages: list[str] | None = None
        self._text_titles: list[str] | None = None
        self._text_source: str | None = None
        self._original_pixmap = None
        self.selection_manager = PageSelectionManager()
        self._settings = self._load_settings()
        self._epub_chunking_state: dict | None = None
        # Guard to prevent accidental apply during programmatic updates/part switches
        self._suspend_apply = False
        # Crop settings
        self._crop_global = (0.06, 0.06, 0.0, 0.0)  # (top, bottom, left, right)
        self._crop_per_page = {}
        self._crop_scope_page_only = False

        # Menu: show "Open Document" directly on the menu bar (no File submenu)
        open_action = QAction("Open Document", self)
        open_action.triggered.connect(self.open_document)
        try:
            open_action.setShortcut("Ctrl+O")
        except Exception:
            pass
        menubar = self.menuBar()
        menubar.addAction(open_action)

        settings_menu = menubar.addMenu("Settings")
        cpu_action = QAction("CPU Usage…", self)
        cpu_action.triggered.connect(self._open_cpu_settings)
        settings_menu.addAction(cpu_action)

        # Build all widgets and layouts via a separate UI components module
        setup_ui(self)

        # Zoom state
        self._zoom_mode = 'fit'  # 'fit' or 'manual'
        self._zoom_scale = 1.0   # manual zoom: 1.0 = 100% of original pixmap
        self._last_display_scale = 1.0
        try:
            # Enable Ctrl+Wheel zoom on preview viewport
            self.preview_scroll.viewport().installEventFilter(self)
        except Exception:
            pass

        # Synthesis tick timer for smooth elapsed updates
        self._synth_tick = QTimer(self)
        self._synth_tick.setInterval(1000)  # 1s
        self._synth_tick.timeout.connect(self._on_synth_tick)
        self._synth_start_time: float | None = None
        self._synth_last_frac: float = 0.0

        # Apply CPU settings on startup
        self._apply_cpu_settings(self._settings.get("cpu", {}))

        # Load crop settings if present
        self._apply_loaded_crop_settings()

        # Initialize export settings and compute device to UI
        try:
            per_page = bool(((self._settings.get("export", {}) or {}).get("per_page", False)))
            if hasattr(self, 'per_page_check'):
                self.per_page_check.setChecked(per_page)
            auto_hf = bool(((self._settings.get("export", {}) or {}).get("auto_hf", False)))
            if hasattr(self, 'auto_hf_check'):
                self.auto_hf_check.setChecked(auto_hf)
            # Compute device (default CPU)
            comp = (self._settings.get("compute", {}) or {}).get("device", "CPU")
            if hasattr(self, 'compute_combo'):
                idx = 0 if str(comp).upper() != "GPU" else 1
                self.compute_combo.setCurrentIndex(idx)
            # Manual output directory override
            exp = (self._settings.get("export", {}) or {})
            if bool(exp.get("use_manual_output_dir", False)) and str(exp.get("output_dir_manual", "")).strip():
                if hasattr(self, 'output_dir_edit'):
                    self.output_dir_edit.setText(str(exp.get("output_dir_manual")).strip())
        except Exception:
            pass

    # ---------- Persistence of selections (per PDF path) ----------
    def _pdf_key(self) -> str | None:
        try:
            if self._pdf_path:
                return str(Path(self._pdf_path).resolve())
        except Exception:
            pass
        return None

    def _persist_selections(self):
        key = self._pdf_key()
        if not key:
            return
        try:
            parts_serial = self.selection_manager.get_all_parts_for_persistence()
            self._settings.setdefault("selections", {})[key] = {
                "parts": parts_serial,
            }
            # Persist crop settings for this document
            try:
                top, bot, left, right = self._current_crop_for_active_page()
                self._settings.setdefault("crop", {})[key] = {
                    "global": [self._crop_global[0], self._crop_global[1], self._crop_global[2], self._crop_global[3]],
                    "per_page": {str(k): [v[0], v[1], v[2], v[3]] for k, v in self._crop_per_page.items()},
                }
            except Exception:
                pass
            # Also persist export flag opportunistically
            try:
                exp = self._settings.setdefault("export", {})
                exp["per_page"] = bool(self.per_page_check.isChecked()) if hasattr(self, 'per_page_check') else bool(exp.get("per_page", False))
            except Exception:
                pass
            self._save_settings()
        except Exception:
            pass

    def _restore_selections_if_any(self):
        key = self._pdf_key()
        if not key:
            return
        try:
            data = (self._settings.get("selections", {}) or {}).get(key)
            if not data:
                return
            parts_in = data.get("parts") or []
            if not isinstance(parts_in, list) or not parts_in:
                return

            total = self.pages_list.count()
            self.selection_manager.set_total_pages(total)
            self.selection_manager.load_parts_from_persistence(parts_in)

            # Replace current parts and rebuild combo
            with QSignalBlocker(self.part_combo):
                self.part_combo.clear()
                for i in self.selection_manager.get_parts().keys():
                    self.part_combo.addItem(f"Part {i}")
                self.part_combo.setCurrentIndex(0)
            
            # Load first part selection
            self._load_part_selection(1)
            try:
                self.ranges_input.setModified(False)
            except Exception:
                pass

            # Restore crop if present for this document
            try:
                crop_all = (self._settings.get("crop", {}) or {}).get(key)
                if isinstance(crop_all, dict):
                    glob = crop_all.get("global")
                    if isinstance(glob, (list, tuple)) and len(glob) in (2, 4):
                        if len(glob) == 2:
                            self._crop_global = (float(glob[0]), float(glob[1]), 0.0, 0.0)
                        else:
                            self._crop_global = (float(glob[0]), float(glob[1]), float(glob[2]), float(glob[3]))
                    pp = crop_all.get("per_page", {}) or {}
                    tmp: dict[int, tuple[float, float, float, float]] = {}
                    for k, v in pp.items():
                        if isinstance(v, (list, tuple)) and len(v) in (2, 4):
                            if len(v) == 2:
                                tmp[int(k)] = (float(v[0]), float(v[1]), 0.0, 0.0)
                            else:
                                tmp[int(k)] = (float(v[0]), float(v[1]), float(v[2]), float(v[3]))
                    self._crop_per_page = tmp
                self._update_crop_overlay_for_current()
            except Exception:
                pass
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_fit_to_page()

    def _open_cpu_settings(self):
        total_threads = os.cpu_count() or 4
        current = self._settings.get("cpu", {})
        dlg = CpuSettingsDialog(self, total_threads=total_threads, current=current)
        if dlg.exec() == QDialog.Accepted:
            vals = dlg.get_values()
            self._settings.setdefault("cpu", {}).update(vals)
            self._save_settings()
            self._apply_cpu_settings(self._settings.get("cpu", {}))
            self.statusBar().showMessage("CPU settings applied", 3000)

    def _apply_cpu_settings(self, cpu_cfg: dict):
        # Priority and affinity/threads best-effort; requires psutil for affinity on Windows.
        max_threads = int(cpu_cfg.get("max_threads", os.cpu_count() or 4))
        priority = str(cpu_cfg.get("priority", "Normal"))

        # Set common thread envs used by BLAS/OMP-based libs (best-effort, affects child inits)
        for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_MAX_THREADS"):
            os.environ[k] = str(max_threads)

        # psutil affinity + priority (optional)
        try:
            import psutil  # type: ignore
            p = psutil.Process()
            # Affinity: pin to first N CPUs
            all_cpus = list(range(psutil.cpu_count(logical=True) or 1))
            if 1 <= max_threads < len(all_cpus):
                p.cpu_affinity(all_cpus[:max_threads])
            else:
                # reset to all
                try:
                    p.cpu_affinity(all_cpus)
                except Exception:
                    pass
            # Priority mapping (Windows)
            pri_map = {
                "Low": getattr(psutil, "IDLE_PRIORITY_CLASS", None),
                "Below Normal": getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", None),
                "Normal": getattr(psutil, "NORMAL_PRIORITY_CLASS", None),
            }
            pri = pri_map.get(priority)
            if pri is not None:
                try:
                    p.nice(pri)
                except Exception:
                    pass
        except Exception:
            # psutil not available or operation failed; silently ignore
            pass

    def open_pdf(self):
        start_dir = str(self._recent_dir) if self._recent_dir else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", start_dir, "PDF Files (*.pdf)")
        if not path:
            return
        self._recent_dir = Path(path).parent
        self._load_pdf_pages(path)

    def open_document(self):
        # Unified opener for PDF, DOCX, and EPUB
        start_dir = str(self._recent_dir) if self._recent_dir else str(Path.home())
        filt = "Documents (*.pdf *.docx *.epub);;PDF (*.pdf);;Word (*.docx);;EPUB (*.epub)"
        path, sel = QFileDialog.getOpenFileName(self, "Open Document", start_dir, filt)
        if not path:
            return
        self._recent_dir = Path(path).parent
        ext = Path(path).suffix.lower()
        if ext == ".pdf":
            self._load_pdf_pages(path)
        elif ext == ".docx":
            self._load_docx_pages(path)
        elif ext == ".epub":
            self._load_epub_chapters(path)
        else:
            self.statusBar().showMessage(f"Unsupported file type: {ext}", 4000)

    def _load_pdf_pages(self, path: str):
        try:
            import fitz  # PyMuPDF
        except Exception:
            self.statusBar().showMessage("PyMuPDF not installed (pip install pymupdf)", 5000)
            return

        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
        # Reset non-PDF state
        self._text_pages = None
        self._text_titles = None
        self._text_source = None
        self._pdf_path = path
        self._doc = fitz.open(path)
        self.pages_list.clear()
        
        # Reset selection manager for the new document
        self.selection_manager = PageSelectionManager()
        total = len(self._doc)
        self.selection_manager.set_total_pages(total)

        # Reset parts UI
        self.part_combo.blockSignals(True)
        self.part_combo.clear()
        self.part_combo.addItem("Part 1")
        self.part_combo.setCurrentIndex(0)
        self.part_combo.blockSignals(False)

        for pno in range(len(self._doc)):
            page = self._doc[pno]
            txt = page.get_text("text").strip().splitlines()
            first = " ".join(txt[:5])[:160] if txt else "(blank)"
            item = QListWidgetItem(f"Page {pno+1}: {first}")
            item.setData(Qt.UserRole, pno)
            self.pages_list.addItem(item)
        self.statusBar().showMessage(f"Loaded {len(self._doc)} pages", 3000)
        
        # Clear any stale preview from previous document and show first page
        try:
            self.preview_label.clear()
            self._original_pixmap = None
        except Exception:
            pass
        try:
            if self.pages_list.count() > 0:
                first_item = self.pages_list.item(0)
                self.pages_list.setCurrentRow(0)
                self._show_preview(first_item)
        except Exception:
            pass

        # Update spin bounds
        self.range_from.setMaximum(max(1, total))
        self.range_to.setMaximum(max(1, total))
        self.range_from.setValue(1)
        self.range_to.setValue(min(5, total))
        
        # Reflect empty selection in box/label
        with QSignalBlocker(self.ranges_input):
            self.ranges_input.setText("")
            self.ranges_input.setModified(False)
        self._update_selection_label()
        
        # Reset any stale manual override and set output dir to this document's folder
        try:
            exp = self._settings.setdefault("export", {})
            exp["use_manual_output_dir"] = False
            exp["output_dir_manual"] = ""
        except Exception:
            pass
        self._maybe_set_output_dir_for_document(path)
        # Force default filename to the new document's name
        self._set_default_filename(force=True)
            
        # Try to restore saved selections for this PDF
        self._restore_selections_if_any()

    def _on_item_clicked(self, item: QListWidgetItem):
        # Single click previews only
        self._show_preview(item)

    def _on_item_double_clicked(self, item: QListWidgetItem):
        # Double click toggles page - work by updating the text box directly
        pno = item.data(Qt.UserRole)
        if pno is None:
            return
        page_num = int(pno) + 1
        
        new_text = self.selection_manager.toggle_page(page_num)
        
        # Update the text box, which will trigger the keystroke logic
        self.ranges_input.setText(new_text)
        
        # Keep preview visible
        self._show_preview(item)

    def _select_all(self, state: bool):
        if self._doc is None and self._text_pages is None:
            return

        if state:
            new_text = self.selection_manager.select_all()
        else:
            new_text = self.selection_manager.clear_all()

        # Update the text box, which will trigger the keystroke logic
        self.ranges_input.setText(new_text)

    def _refresh_list_selection(self):
        # Visual highlight for selected pages - derive from current part's selection
        selected_bg = QBrush(QColor(200, 230, 255))  # light blue
        default_bg = QBrush()
        
        current_pages = self.selection_manager.get_current_pages()
        
        for i in range(self.pages_list.count()):
            item = self.pages_list.item(i)
            page_num = i + 1
            item.setBackground(selected_bg if page_num in current_pages else default_bg)



    def _update_selection_label(self):
        # Update label from current part's selection
        page_count = len(self.selection_manager.get_current_pages())
        self.selection_label.setText(f"{page_count} pages selected")









    def _add_range_from_to(self):
        if self._doc is None and self._text_pages is None:
            return

        a = self.range_from.value()
        b = self.range_to.value()

        new_text = self.selection_manager.add_range(a, b)
        self.ranges_input.setText(new_text)

    def _on_ranges_edited(self, text: str):
        # PRIMARY LOGIC: Autosave on each keystroke to current PartSelection
        if (self._doc is None and self._text_pages is None) or self._suspend_apply:
            return

        current_part_num = self.selection_manager.get_current_part_num()
        self.selection_manager.update_selection_from_text(current_part_num, text)

        # Update visual elements to reflect current part's selection
        self._refresh_list_selection()
        self._update_selection_label()

        # Persist the changes
        self._persist_selections()

    # ---------- Parts management ----------

    def _load_part_selection(self, part_num: int):
        # Load a part's selection into the UI
        self.selection_manager.switch_part(part_num)
        raw_text = self.selection_manager.get_current_raw_text()
        
        # Update the text box with the saved text
        with QSignalBlocker(self.ranges_input):
            self.ranges_input.setText(raw_text)
            try:
                self.ranges_input.setModified(False)
            except Exception:
                pass
        
        # Update visual elements from the part's data
        self._refresh_list_selection()
        self._update_selection_label()

    def _on_part_changed(self, index: int):
        if index < 0: return
        # Guard against editingFinished while switching
        self._suspend_apply = True
        try:
            # Save current text box content to the current (old) part before switching
            current_text = (self.ranges_input.text() or "").strip()
            old_part_num = self.selection_manager.get_current_part_num()
            self.selection_manager.update_selection_from_text(old_part_num, current_text)
            
            # Switch to new part
            new_part_num = int(index) + 1
            self._load_part_selection(new_part_num)
            self._persist_selections()
        finally:
            self._suspend_apply = False

    def _on_add_part(self):
        # Guard and save current part's selection from text box
        self._suspend_apply = True
        try:
            # Save current text box content to current part
            current_text = (self.ranges_input.text() or "").strip()
            old_part_num = self.selection_manager.get_current_part_num()
            self.selection_manager.update_selection_from_text(old_part_num, current_text)
            
            # Create and switch to new empty part
            new_num = self.selection_manager.add_part()
            self.part_combo.addItem(f"Part {new_num}")
            
            # Block signals while setting index to avoid re-entry
            with QSignalBlocker(self.part_combo):
                self.part_combo.setCurrentIndex(new_num - 1)
            
            # Load new empty part
            self._load_part_selection(new_num)
            self._persist_selections()
        finally:
            self._suspend_apply = False

    def _on_remove_part(self):
        if len(self.selection_manager.get_parts()) <= 1:
            return
            
        self._suspend_apply = True
        try:
            # Save current text box content before removal
            current_text = (self.ranges_input.text() or "").strip()
            old_part_num = self.selection_manager.get_current_part_num()
            self.selection_manager.update_selection_from_text(old_part_num, current_text)

            new_part_num = self.selection_manager.remove_part()
            
            # Rebuild combo
            with QSignalBlocker(self.part_combo):
                self.part_combo.clear()
                for i in self.selection_manager.get_parts().keys():
                    self.part_combo.addItem(f"Part {i}")
                self.part_combo.setCurrentIndex(new_part_num - 1)
            
            self._load_part_selection(new_part_num)
            self._persist_selections()
        finally:
            self._suspend_apply = False

    def _show_preview(self, item: QListWidgetItem | None):
        if item is None:
            self.preview_label.clear()
            self._original_pixmap = None
            return
        pno = item.data(Qt.UserRole)
        if pno is None:
            self.preview_label.setText(item.text())
            self._original_pixmap = None
            return
        # PDF preview path
        if self._doc is not None:
            try:
                pixmap = self._render_page_image(int(pno))
                self._original_pixmap = pixmap
                # Let overlay know which page is active
                try:
                    if isinstance(self.preview_label, CropOverlayLabel):
                        self.preview_label.set_page_index(int(pno))
                except Exception:
                    pass
                self._update_fit_to_page()
                self._update_crop_overlay_for_current()
            except Exception as e:
                self.preview_label.setText(f"[Error rendering page: {e}]")
                self._original_pixmap = None
            return
        # Text document preview path (DOCX/EPUB/etc.)
        if self._text_pages is not None:
            pages = self._text_pages or []
            idx = int(pno)
            text = pages[idx] if 0 <= idx < len(pages) else "(blank)"
            self.preview_label.setText(text[:5000] if text else "(blank)")
            self._original_pixmap = None
            # Clear overlay (no pixmap to draw on)
            try:
                if isinstance(self.preview_label, CropOverlayLabel):
                    self.preview_label.update()
            except Exception:
                pass
            return
        try:
            pixmap = self._render_page_image(int(pno))
            self._original_pixmap = pixmap
            # Let overlay know which page is active
            try:
                if isinstance(self.preview_label, CropOverlayLabel):
                    self.preview_label.set_page_index(int(pno))
            except Exception:
                pass
            self._update_fit_to_page()
            self._update_crop_overlay_for_current()
        except Exception as e:
            self.preview_label.setText(f"[Error rendering page: {e}]")
            self._original_pixmap = None

    def _finalize_text_document_load(
        self,
        *,
        path: str,
        pages: list[str],
        source_label: str,
        label_prefix: str,
        titles: list[str] | None = None,
        status_message: str | None = None,
    ) -> None:
        # Normalize pages and ensure we have content to display
        normalized_pages = [p or "" for p in pages] if pages else []
        if not normalized_pages:
            self.statusBar().showMessage(f"No readable content found in {source_label}", 6000)
            return

        # Close any active PDF document
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
        self._doc = None

        self._pdf_path = path  # reuse for persistence/output naming
        self._text_pages = normalized_pages
        self._text_titles = titles or []
        self._text_source = source_label
        self.pages_list.clear()

        # Reset selection manager and parts UI
        self.selection_manager = PageSelectionManager()
        total = len(normalized_pages)
        self.selection_manager.set_total_pages(total)

        self.part_combo.blockSignals(True)
        self.part_combo.clear()
        self.part_combo.addItem("Part 1")
        self.part_combo.setCurrentIndex(0)
        self.part_combo.blockSignals(False)

        for idx, text in enumerate(normalized_pages):
            display_title = ""
            if titles and idx < len(titles):
                display_title = (titles[idx] or "").strip()
            preview_text = (text or "").replace("\n", " ").strip()
            preview = preview_text[:160] if preview_text else "(blank)"
            sequence_prefix = f"{idx + 1}- "
            if display_title:
                item_text = f"{sequence_prefix}{display_title}"
            else:
                item_text = f"{sequence_prefix}{label_prefix} {idx+1}: {preview}"
            item = QListWidgetItem(item_text)
            item.setData(Qt.UserRole, idx)
            if preview:
                item.setToolTip(preview)
            self.pages_list.addItem(item)

        message = status_message or f"Loaded {source_label} with {total} sections"
        self.statusBar().showMessage(message, 3000)

        # Reset preview and focus first entry
        try:
            self.preview_label.clear()
            self._original_pixmap = None
        except Exception:
            pass
        try:
            if self.pages_list.count() > 0:
                first_item = self.pages_list.item(0)
                self.pages_list.setCurrentRow(0)
                self._show_preview(first_item)
        except Exception:
            pass

        # Update spin bounds for selection helpers
        self.range_from.setMaximum(max(1, total))
        self.range_to.setMaximum(max(1, total))
        self.range_from.setValue(1)
        self.range_to.setValue(min(5, total))

        # Clear selection inputs and labels
        with QSignalBlocker(self.ranges_input):
            self.ranges_input.setText("")
            try:
                self.ranges_input.setModified(False)
            except Exception:
                pass
        self._update_selection_label()

        # Reset manual output override and set default output based on document
        try:
            exp = self._settings.setdefault("export", {})
            exp["use_manual_output_dir"] = False
            exp["output_dir_manual"] = ""
        except Exception:
            pass
        self._maybe_set_output_dir_for_document(path)
        self._set_default_filename(force=True)

        # Restore any saved selections/crop data for this document
        self._restore_selections_if_any()

    def _load_docx_pages(self, path: str):
        # Load a DOCX and split it into pseudo-pages by length
        try:
            import docx  # type: ignore
        except Exception as e:
            # Clarify which dependency failed (python-docx or one of its deps like lxml)
            msg = f"Failed to import python-docx: {e}. Try installing with: pip install python-docx lxml"
            try:
                self.logger.error(msg)
            except Exception:
                pass
            self.statusBar().showMessage(msg, 8000)
            return
        try:
            d = docx.Document(path)
        except Exception as e:
            self.statusBar().showMessage(f"Failed to open DOCX: {e}", 8000)
            return

        # Collect text from paragraphs (ignore tables/images for now)
        paras: list[str] = []
        try:
            for p in d.paragraphs:
                t = (p.text or "").strip()
                if t:
                    paras.append(t)
        except Exception:
            pass
        full_text = "\n\n".join(paras).strip()
        # Split into pseudo-pages by character budget
        page_chars = 1800  # ~1-2 pages worth depending on font
        pages: list[str] = []
        i = 0
        while i < len(full_text):
            chunk = full_text[i:i+page_chars]
            # Try not to cut in the middle of a paragraph
            if i + page_chars < len(full_text):
                cut = chunk.rfind("\n\n")
                if cut >= 400:  # only if reasonable
                    chunk = chunk[:cut]
                    i += cut
                else:
                    i += page_chars
            else:
                i += page_chars
            pages.append(chunk)
        if not pages:
            pages = [full_text] if full_text else []

        segments = pages or []
        if not segments:
            self.statusBar().showMessage("DOCX appears to be empty", 6000)
            return

        self._finalize_text_document_load(
            path=path,
            pages=segments,
            source_label="DOCX",
            label_prefix="Page",
            status_message=f"Loaded DOCX with {len(segments)} pseudo-pages",
        )

    def _load_epub_chapters(self, path: str):
        self._epub_chunking_state = None
        try:
            from ttos.ingestion.epub_parser import parse_epub
        except ImportError as e:
            msg = f"Failed to import EPUB parser dependencies: {e}. Try installing with: pip install ebooklib beautifulsoup4 lxml"
            try:
                self.logger.error(msg)
            except Exception:
                pass
            self.statusBar().showMessage(msg, 8000)
            return

        try:
            chapters = parse_epub(path)
        except ImportError as e:
            msg = f"EPUB support requires ebooklib and beautifulsoup4: {e}"
            try:
                self.logger.error(msg)
            except Exception:
                pass
            self.statusBar().showMessage(msg, 8000)
            return
        except Exception as e:
            self.statusBar().showMessage(f"Failed to open EPUB: {e}", 8000)
            return

        if not chapters:
            self.statusBar().showMessage("EPUB contains no readable chapters", 6000)
            return

        file_hash = ""
        overrides = None
        analyses: list | None = None
        effective_config = ChunkingConfig()
        try:
            file_hash = compute_file_hash(path)
        except Exception:
            file_hash = ""
        try:
            overrides = extract_overrides(self._settings, file_hash) if file_hash else None
        except Exception:
            overrides = None
        try:
            analyses = analyze_book(chapters, config=effective_config, overrides=overrides)
            if overrides and (overrides.target_words_per_chunk or overrides.words_per_minute):
                target = overrides.target_words_per_chunk
                wpm = overrides.words_per_minute
                effective_config = effective_config.with_overrides(
                    target_words_per_chunk=target if target and target > 0 else effective_config.target_words_per_chunk,
                    words_per_minute=wpm if wpm and wpm > 0 else effective_config.words_per_minute,
                )
        except Exception as analysis_error:
            analyses = None
            try:
                if hasattr(self, "logger"):
                    self.logger.exception("EPUB chunk analysis failed", exc_info=analysis_error)
            except Exception:
                pass

        if analyses is not None:
            persisted_overrides = overrides or (BookChunkingOverrides(file_hash=file_hash) if file_hash else None)
            self._epub_chunking_state = {
                "path": path,
                "file_hash": file_hash,
                "analyses": analyses,
                "overrides": persisted_overrides,
                "config": effective_config,
                "chapters": chapters,
            }
        else:
            self._epub_chunking_state = None

        texts: list[str] = []
        titles: list[str] = []
        use_chunk_segments = False

        if analyses and self._epub_chunking_state:
            dialog_outcome = self._show_epub_chunk_dialog(self._epub_chunking_state)
            if dialog_outcome is None:
                self._epub_chunking_state = None
                self.statusBar().showMessage("EPUB import canceled", 4000)
                return
            analyses = self._epub_chunking_state.get("analyses") or analyses
            effective_config = self._epub_chunking_state.get("config") or effective_config
            overrides = self._epub_chunking_state.get("overrides") or overrides
            self._epub_chunking_state["segments"] = None

            if dialog_outcome.get("skip"):
                self._epub_chunking_state["skip"] = True
            else:
                segment_payload = build_chunk_segments(analyses, effective_config)
                filtered_segments = [seg for seg in segment_payload if (seg.text or "").strip()]
                if filtered_segments:
                    texts = [seg.text.strip() for seg in filtered_segments]
                    titles = [seg.title.strip() or f"Chunk {seg.chunk_index}" for seg in filtered_segments]
                    use_chunk_segments = True
                    self._epub_chunking_state["segments"] = filtered_segments
                    if overrides and overrides.file_hash:
                        try:
                            default_cfg = ChunkingConfig()
                            has_custom = bool(overrides.chapter_overrides)
                            target_override = overrides.target_words_per_chunk
                            wpm_override = overrides.words_per_minute
                            if target_override and target_override != default_cfg.target_words_per_chunk:
                                has_custom = True
                            if wpm_override and wpm_override != default_cfg.words_per_minute:
                                has_custom = True
                            if has_custom:
                                store_overrides(self._settings, overrides)
                            else:
                                clear_overrides(self._settings, overrides.file_hash)
                            self._save_settings()
                        except Exception:
                            pass
                else:
                    log_info_to_file(
                        "EPUB chunking produced no filtered segments",
                        {
                            "path": path,
                            "file_hash": file_hash,
                            "chapters": len(chapters),
                            "analyses": len(analyses),
                        },
                    )
                self._epub_chunking_state["skip"] = False

        if not texts:
            if analyses:
                for analysis, chapter in zip(analyses, chapters):
                    candidate = (analysis.raw_text or chapter.text or "").strip()
                    if not candidate:
                        continue
                    texts.append(candidate)
                    title = analysis.title or chapter.title or f"Chapter {chapter.index + 1}"
                    titles.append(str(title).strip())
            else:
                for chapter in chapters:
                    txt = (chapter.text or "").strip()
                    if not txt:
                        continue
                    texts.append(txt)
                    titles.append((chapter.title or f"Chapter {chapter.index + 1}").strip())

        if not texts:
            self.statusBar().showMessage("EPUB produced no text after cleaning", 6000)
            return

        self._finalize_text_document_load(
            path=path,
            pages=texts,
            source_label="EPUB",
            label_prefix="Chunk" if use_chunk_segments else "Chapter",
            titles=titles,
            status_message=f"Loaded EPUB with {len(texts)} sections",
        )

    def _show_epub_chunk_dialog(self, state: dict | None) -> dict | None:
        if not state:
            return {"skip": True}

        chapters = state.get("chapters") or []
        analyses = state.get("analyses") or []
        config = state.get("config") or ChunkingConfig()
        overrides = state.get("overrides")
        file_hash = state.get("file_hash") or ""

        if not chapters or not analyses:
            message = "Chunk suggestions are unavailable because this EPUB did not produce any readable chapters."
            log_info_to_file(
                "EPUB chunk dialog skipped (no chapters or analyses)",
                {
                    "path": state.get("path"),
                    "chapters": len(chapters),
                    "analyses": len(analyses),
                    "file_hash": file_hash,
                },
            )
            QMessageBox.warning(self, "Chunk suggestions unavailable", message)
            self.statusBar().showMessage(message, 7000)
            return {"skip": True}

        if len(chapters) != len(analyses):
            message = (
                "Chunk suggestions could not be prepared because the parsed chapters "
                "did not align with the analysis results. The EPUB will be loaded without chunking."
            )
            log_info_to_file(
                "EPUB chunk dialog skipped (length mismatch)",
                {
                    "path": state.get("path"),
                    "chapters": len(chapters),
                    "analyses": len(analyses),
                    "file_hash": file_hash,
                },
            )
            QMessageBox.warning(self, "Chunk suggestions unavailable", message)
            self.statusBar().showMessage(message, 7000)
            return {"skip": True}

        original_analyses = list(analyses)
        original_config = config
        original_overrides = overrides

        dialog = EpubChunkDialog(
            chapters=chapters,
            analyses=analyses,
            config=config,
            overrides=overrides,
            file_hash=file_hash,
            parent=self,
        )

        result_code = dialog.exec()
        results = dialog.results()
        try:
            dialog.deleteLater()
        except Exception:
            pass

        if results.get("analyses"):
            state["analyses"] = results["analyses"]
        else:
            state["analyses"] = original_analyses

        if results.get("config"):
            state["config"] = results["config"]
        else:
            state["config"] = original_config

        if results.get("overrides"):
            state["overrides"] = results["overrides"]
        else:
            state["overrides"] = original_overrides

        if results.get("skip"):
            log_info_to_file(
                "User skipped EPUB chunk dialog",
                {
                    "path": state.get("path"),
                    "file_hash": file_hash,
                    "chapters": len(chapters),
                },
            )
            return {
                "skip": True,
                "analyses": state.get("analyses", original_analyses),
                "config": state.get("config", original_config),
                "overrides": state.get("overrides", original_overrides),
            }

        accepted_code = getattr(QDialog.DialogCode, "Accepted", QDialog.Accepted)
        if result_code != int(accepted_code):
            state["analyses"] = original_analyses
            state["config"] = original_config
            state["overrides"] = original_overrides
            log_info_to_file(
                "EPUB chunk dialog canceled",
                {
                    "path": state.get("path"),
                    "file_hash": file_hash,
                    "chapters": len(chapters),
                },
            )
            return None

        finalized_analyses = state.get("analyses", original_analyses)
        finalized_config = state.get("config", original_config)
        overrides_map = state.get("overrides", original_overrides)
        total_chunks = 0
        total_words = 0
        total_seconds = 0.0
        details: list[dict[str, object]] = []
        for analysis in finalized_analyses:
            chunk_count = max(analysis.effective_chunk_count(), 0)
            total_chunks += chunk_count
            total_words += analysis.total_words
            total_seconds += analysis.estimated_total_seconds
            details.append(
                {
                    "chapter_index": analysis.chapter_index,
                    "title": analysis.title,
                    "chunks": chunk_count,
                    "words": analysis.total_words,
                }
            )

        log_info_to_file(
            "EPUB chunk dialog confirmed",
            {
                "path": state.get("path"),
                "file_hash": file_hash,
                "chapters": len(chapters),
                "chunks": total_chunks,
                "words": total_words,
                "estimated_minutes": round(total_seconds / 60.0, 2),
                "overrides": (overrides_map.chapter_overrides if overrides_map else None),
                "details": details[:20],
            },
        )

        return {
            "skip": False,
            "analyses": finalized_analyses,
            "config": finalized_config,
            "overrides": overrides_map,
        }

    def _render_page_image(self, pno: int, dpi: int = 150) -> QPixmap | None:
        try:
            import fitz  # PyMuPDF
        except Exception:
            return None
        if self._doc is None:
            return None
        page = self._doc[pno]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        qimg = qimg.copy()  # detach from buffer
        return QPixmap.fromImage(qimg)

    def _update_fit_to_page(self):
        if not self._original_pixmap:
            return
        viewport = self.preview_scroll.viewport()
        if viewport is None:
            return
        pix = self._original_pixmap
        if pix.isNull():
            return
        if self._zoom_mode == 'fit':
            avail_w = max(1, viewport.width() - 8)
            avail_h = max(1, viewport.height() - 8)
            scale = min(avail_w / pix.width(), avail_h / pix.height())
        else:
            scale = max(0.05, min(8.0, float(self._zoom_scale)))
        target_w = max(1, int(pix.width() * scale))
        target_h = max(1, int(pix.height() * scale))
        scaled = pix.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview_label.setPixmap(scaled)
        try:
            # Ensure label matches pixmap size so scrollbars reflect actual size
            self.preview_label.adjustSize()
        except Exception:
            pass
        # Ensure overlay repaints with latest pixmap size
        try:
            self.preview_label.update()
        except Exception:
            pass
        self._last_display_scale = float(scale)
        self._update_zoom_label()

    # ---------- Settings persistence ----------

    def _load_settings(self) -> dict:
        try:
            if SETTINGS_PATH.exists():
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_settings(self):
        try:
            SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self._settings, f, indent=2)
        except Exception:
            pass

    # ---------- Compute device ----------
    def _get_compute_device(self) -> str:
        try:
            if hasattr(self, 'compute_combo'):
                return 'GPU' if self.compute_combo.currentIndex() == 1 else 'CPU'
        except Exception:
            pass
        # Fallback to settings or CPU
        try:
            dev = (self._settings.get('compute', {}) or {}).get('device', 'CPU')
            return 'GPU' if str(dev).upper() == 'GPU' else 'CPU'
        except Exception:
            return 'CPU'

    def _on_compute_changed(self, index: int):
        # Persist choice immediately
        try:
            dev = 'GPU' if int(index) == 1 else 'CPU'
            self._settings.setdefault('compute', {})['device'] = dev
            self._save_settings()
            self.statusBar().showMessage(f"Compute device set to {dev}", 2500)
        except Exception:
            pass

    # ---------- Crop overlay wiring ----------
    def _apply_loaded_crop_settings(self):
        # Load global crop from settings root (app-level), fallback to defaults
        try:
            root = self._settings.get("crop_global")
            if isinstance(root, (list, tuple)) and len(root) == 2:
                self._crop_global = (float(root[0]), float(root[1]))
        except Exception:
            pass
        # Update UI elements if present
        try:
            self._update_crop_value_label(self._crop_global[0], self._crop_global[1], self._crop_global[2], self._crop_global[3])
            if isinstance(self.preview_label, CropOverlayLabel):
                self.preview_label.set_crop_percents(self._crop_global[0], self._crop_global[1], self._crop_global[2], self._crop_global[3])
        except Exception:
            pass

    def _current_crop_for_active_page(self) -> tuple[float, float, float, float]:
        # Use per-page override if scope is page-only and exists; else global
        try:
            if self._crop_scope_page_only and isinstance(self.preview_label, CropOverlayLabel):
                idx = getattr(self.preview_label, "_page_index", -1)
                if idx in self._crop_per_page:
                    return self._crop_per_page[idx]
        except Exception:
            pass
        return self._crop_global

    def _update_crop_overlay_for_current(self):
        try:
            top, bot, left, right = self._current_crop_for_active_page()
            if isinstance(self.preview_label, CropOverlayLabel):
                self.preview_label.set_crop_percents(top, bot, left, right)
            self._update_crop_value_label(top, bot, left, right)
        except Exception:
            pass

    def _update_crop_value_label(self, top: float, bot: float, left: float, right: float):
        try:
            if hasattr(self, 'crop_value_label'):
                self.crop_value_label.setText(
                    f"Top {int(round(top*100))}%, Bottom {int(round(bot*100))}% · Left {int(round(left*100))}%, Right {int(round(right*100))}%"
                )
        except Exception:
            pass

    # UI event handlers for crop controls
    # (Edit crop toggle removed; overlay is always editable)

    def _on_crop_scope_changed(self, index: int):
        self._crop_scope_page_only = (index == 1)
        # Refresh overlay with the appropriate values for current page/global
        self._update_crop_overlay_for_current()

    def _on_crop_reset_clicked(self):
        # Reset current scope (global or current page)
        if self._crop_scope_page_only and isinstance(self.preview_label, CropOverlayLabel):
            idx = getattr(self.preview_label, "_page_index", -1)
            if idx >= 0 and idx in self._crop_per_page:
                self._crop_per_page.pop(idx, None)
        else:
            self._crop_global = (0.06, 0.06, 0.0, 0.0)
            # Save app-level global instantly
            try:
                self._settings["crop_global"] = [self._crop_global[0], self._crop_global[1], self._crop_global[2], self._crop_global[3]]
                self._save_settings()
            except Exception:
                pass
        self._update_crop_overlay_for_current()
        self._persist_selections()

    def _on_crop_changed(self, top_pct: float, bot_pct: float, left_pct: float, right_pct: float, page_index: int):
        # Update model; write to the chosen scope and persist
        if self._crop_scope_page_only and page_index >= 0:
            self._crop_per_page[page_index] = (float(top_pct), float(bot_pct), float(left_pct), float(right_pct))
        else:
            self._crop_global = (float(top_pct), float(bot_pct), float(left_pct), float(right_pct))
            # Persist global crop at app level
            try:
                self._settings["crop_global"] = [self._crop_global[0], self._crop_global[1], self._crop_global[2], self._crop_global[3]]
            except Exception:
                pass
        self._update_crop_value_label(float(top_pct), float(bot_pct), float(left_pct), float(right_pct))
        self._persist_selections()

    # ---------- Synthesis helpers ----------
    def _browse_output_dir(self):
        start_dir = self.output_dir_edit.text() or (str(self._recent_dir) if self._recent_dir else str(Path.home()))
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Folder", start_dir)
        if chosen:
            self.output_dir_edit.setText(chosen)
            # Persist manual override so it sticks for subsequent documents
            try:
                exp = self._settings.setdefault("export", {})
                exp["use_manual_output_dir"] = True
                exp["output_dir_manual"] = str(chosen)
                self._save_settings()
            except Exception:
                pass
            # Only auto-fill a name if a document is already open and the field is empty
            if not self.output_name_edit.text().strip() and bool(self._pdf_path):
                self._set_default_filename()

    def _set_default_filename(self, force: bool = False):
        # Set base name from the opened document; if none open, leave empty
        try:
            if self._pdf_path:
                if force or not (self.output_name_edit.text().strip() if hasattr(self, 'output_name_edit') else ""):
                    base = Path(self._pdf_path).stem + ".mp3"
                    self.output_name_edit.setText(base)
                    return
        except Exception:
            pass
        try:
            self.output_name_edit.clear()
        except Exception:
            pass

    # ---------- Output folder defaulting ----------
    def _dir_is_writable(self, folder: Path) -> bool:
        try:
            folder = Path(folder)
            if not folder.exists():
                return False
            test_path = folder / ".__write_test__.tmp"
            with open(test_path, "wb") as f:
                f.write(b"ok")
            try:
                test_path.unlink(missing_ok=True)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _maybe_set_output_dir_for_document(self, doc_path: str | Path):
        try:
            exp = self._settings.setdefault("export", {})
            # Honor manual override if present
            if bool(exp.get("use_manual_output_dir", False)) and str(exp.get("output_dir_manual", "")).strip():
                # Keep the manual choice; ensure field is in sync
                if hasattr(self, 'output_dir_edit'):
                    cur = self.output_dir_edit.text().strip()
                    man = str(exp.get("output_dir_manual")).strip()
                    if not cur:
                        self.output_dir_edit.setText(man)
                return
            # Otherwise default to the document's folder
            folder = Path(doc_path).parent
            if self._dir_is_writable(folder):
                if hasattr(self, 'output_dir_edit'):
                    self.output_dir_edit.setText(str(folder))
            else:
                self.statusBar().showMessage("Document folder is not writable. Please select an output folder.", 6000)
        except Exception:
            pass

    def _on_synthesize(self):
        # Collect inputs
        out_dir = self.output_dir_edit.text().strip()
        base_name_in = (self.output_name_edit.text() or "").strip()
        model_choice = self.model_combo.currentText()
        # Per-page export flag
        try:
            per_page = bool(self.per_page_check.isChecked())
        except Exception:
            per_page = False

        if not out_dir:
            self.synth_status.setText("Select an output folder")
            return
        try:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
        except Exception as e:
            self.synth_status.setText(f"Folder error: {e}")
            return

        # Build job queue: (part_num, page_num or None, text)
        jobs: list[tuple[int, int | None, str]] = []
        all_parts = self.selection_manager.get_parts()
        if per_page:
            for pnum in sorted(all_parts.keys()):
                sel = all_parts.get(pnum)
                pages = sorted(list(sel.pages)) if sel else []
                for page in pages:
                    txt = self._gather_pages_text({int(page)})
                    if txt:
                        jobs.append((pnum, int(page), txt))
        else:
            for pnum in sorted(all_parts.keys()):
                sel = all_parts.get(pnum)
                pages = sel.pages if sel else set()
                if not pages:
                    continue
                txt = self._gather_pages_text(pages)
                if txt:
                    jobs.append((pnum, None, txt))

        if not jobs:
            self.synth_status.setText("No pages selected in any part")
            return

        combined_text = " ".join(t for (_, _, t) in jobs if t)
        if len(combined_text) > 20000:
            combined_text = combined_text[:20000]

        switch_msg = auto_select_compatible_model(combined_text, getattr(self, "model_combo", None))
        if switch_msg:
            try:
                self.statusBar().showMessage(switch_msg, 4000)
            except Exception:
                pass
            try:
                model_choice = self.model_combo.currentText()
            except Exception:
                pass

        is_valid, error_msg, suggestion = validate_model_for_text(model_choice, combined_text)
        if not is_valid:
            self.synth_status.setText(error_msg)
            try:
                QMessageBox.warning(
                    self,
                    "Language Compatibility Issue",
                    error_msg,
                    QMessageBox.Ok,
                )
            except Exception:
                pass
            if suggestion:
                try:
                    idx = self.model_combo.findText(suggestion)
                    if idx >= 0:
                        self.model_combo.setCurrentIndex(idx)
                except Exception:
                    pass
            return

        total_chars_all = sum(len(t) for (_, _, t) in jobs)

        # Worker function to synthesize sequentially
        def _work(progress_cb):
            def norm_base_and_ext(name_text: str) -> tuple[str, str]:
                n = (name_text or "").strip()
                if not n:
                    n = (Path(self._pdf_path).stem if self._pdf_path else "output") + ".mp3"
                stem = Path(n).stem
                ext = ".mp3"  # always mp3
                return stem, ext

            def suffix_for_part(stem: str, pnum: int) -> str:
                return f"{stem} - Part {pnum}"

            def pages_to_str(pages: set[int]) -> str:
                nums = sorted(pages)
                if not nums:
                    return ""
                segments: list[str] = []
                start = prev = nums[0]
                for n in nums[1:]:
                    if n == prev + 1:
                        prev = n
                    else:
                        segments.append(f"{start}-{prev}" if start != prev else f"{start}")
                        start = prev = n
                segments.append(f"{start}-{prev}" if start != prev else f"{start}")
                return ",".join(segments)

            done_offset = 0
            stem, ext = norm_base_and_ext(base_name_in)
            saved_paths: list[Path] = []
            all_parts_local = self.selection_manager.get_parts()
            for pnum, page_num, ptxt in jobs:
                sel = all_parts_local.get(pnum)
                part_pages = sel.pages if sel else set()
                pages_str = pages_to_str(set(part_pages)) if page_num is None else None
                fname = self._build_output_filename(stem, pnum, pages_str, page_num, ext, out_dir)
                target_path = self._unique_path(Path(out_dir) / fname)

                def pcb(done_chars_part: int, total_chars_inner: int | None = None):
                    progress_cb(done_offset + done_chars_part, total_chars_all)

                if model_choice.startswith("Kokoro English"):
                    ok, msg = self._synth_with_kokoro(ptxt, target_path, progress_cb=pcb, model_choice=model_choice)
                elif model_choice.startswith("Piper Persian"):
                    ok, msg = self._synth_with_piper(ptxt, target_path, progress_cb=pcb)
                else:
                    return False, "Unknown model"
                if not ok:
                    if page_num is not None:
                        return False, f"Part {pnum}, page {page_num} failed: {msg}"
                    return False, f"Part {pnum} failed: {msg}"
                saved_paths.append(target_path)
                done_offset += len(ptxt)
            return True, f"Done. Saved {len(saved_paths)} file(s)."

        class FuncWorker(QThread):
            done = Signal(object)
            progress = Signal(int, float, float)
            def __init__(self, fn, total_chars: int):
                super().__init__()
                self.fn = fn
                self.total_chars = max(1, int(total_chars))
            def run(self):
                try:
                    start = time.time()
                    def cb(done_chars: int, total_chars_inner: int | None = None):
                        total = max(1, int(total_chars_inner or self.total_chars))
                        done = max(0, min(total, int(done_chars)))
                        frac = (done / total) if total else 0.0
                        elapsed = time.time() - start
                        eta = (elapsed * (1.0 - frac) / frac) if frac > 0.0 else 0.0
                        self.progress.emit(int(frac * 100), float(elapsed), float(eta))
                    res = self.fn(cb)
                except Exception as e:
                    res = (False, f"Error: {e}")
                self.done.emit(res)

        # Start worker and show progress
        self.generate_btn.setEnabled(False)
        self.synth_part_progress.setVisible(True)
        self.synth_part_progress.setValue(0)
        self.synth_part_progress.setFormat("00:00 elapsed · ~--:-- left")
        self.synth_status.setText("Processing…")

        # Start elapsed timer
        try:
            import time as _time
            self._synth_start_time = float(_time.time())
            self._synth_last_frac = 0.0
            self._synth_tick.start()
        except Exception:
            self._synth_start_time = None

        self._worker = FuncWorker(_work, total_chars=total_chars_all)
        self._worker.done.connect(self._on_synth_finished)
        self._worker.progress.connect(self._on_synth_progress)
        self._worker.start()

    # ---------- Piper (fa) synthesis ----------
    def _find_piper_model(self) -> tuple[bool, str, Path | None, Path | None]:
        try:
            root = MODELS_ROOT / "piper"
            if not root.exists():
                return False, "Piper models folder not found (models/piper). Run the downloader to fetch voices.", None, None
            candidates: list[tuple[Path, Path]] = []
            # Search recursively for any .onnx and a sibling .onnx.json or any .json
            # Support layouts like models/piper/fa/<voice>/<voice>.onnx
            for onnx in root.rglob("*.onnx"):
                # Prefer Persian by folder/name hint
                low = str(onnx).lower()
                if not ("fa" in low or "fa-ir" in low or "persian" in low):
                    continue
                # primary: <voice>.onnx + <voice>.onnx.json
                if onnx.name.endswith(".onnx"):
                    cfg = onnx.with_suffix(onnx.suffix + ".json")
                else:
                    cfg = onnx.parent / (onnx.stem + ".onnx.json")
                if cfg.exists():
                    candidates.append((onnx, cfg))
                    continue
                # fallback: any json next to it
                js = list(onnx.parent.glob("*.json"))
                if js:
                    candidates.append((onnx, js[0]))
            # If nothing found, try known layout folders (some repos name model.onnx)
            if not candidates:
                for p in root.rglob("model.onnx"):
                    low = str(p).lower()
                    if ("fa" in low or "fa-ir" in low or "persian" in low):
                        js = list(p.parent.glob("*.json"))
                        if js:
                            candidates.append((p, js[0]))
                            break
            if not candidates:
                return False, (
                    "No Persian Piper (.onnx + .json) found under models/piper. "
                    "Download once and keep locally; e.g.:\n"
                    "python -m ttos.dev.download_models --piper-fa-voice ganji"
                ), None, None
            # Pick the first; prefer names containing 'ganji' or 'medium'
            def score(t: tuple[Path, Path]) -> int:
                s = str(t[0]).lower()
                sc = 0
                if "ganji" in s:
                    sc += 2
                if "medium" in s:
                    sc += 1
                return -sc  # lower is better for sorted()
            candidates.sort(key=score)
            onnx, cfg = candidates[0]
            return True, "", onnx, cfg
        except Exception as e:
            return False, f"Error locating Piper model: {e}", None, None

    def _synth_with_piper(self, text: str, mp3_path: Path, progress_cb=None) -> tuple[bool, str]:
        try:
            import numpy as np  # type: ignore
            import lameenc  # type: ignore
        except Exception as e:
            return False, f"Missing deps: {e} (pip install numpy lameenc)"

        ok, msg, model_path, config_path = self._find_piper_model()
        if not ok or not model_path or not config_path:
            return False, msg

        python_exe = Path(sys.executable)
        if not python_exe.exists():
            return False, "Embedded Python runtime not found; cannot launch Piper module"

        # Build chunks and synthesize one WAV per chunk, then concatenate
        clean_all = self._sanitize_for_tts(text)
        print(f"DEBUG: Original text length: {len(text)}, after sanitization: {len(clean_all)}")
        
        chunks = self._split_text_chunks(clean_all, max_chars=300)
        if not chunks:
            return False, "No text to synthesize"
        import tempfile, subprocess, wave
        audios: list[np.ndarray] = []
        sr = 22050
        total_chars = sum(len(c) for c in chunks)
        done_chars = 0
        for chunk in chunks:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tf:
                wav_path = Path(tf.name)
            try:
                # Call Piper using a UTF-8 temp text file to avoid Windows stdin decoding issues
                # (stdin on Windows may decode with surrogateescape and leak U+DCxx surrogates)
                safe_chunk = self._sanitize_for_tts(chunk)
                print(f"DEBUG: About to send to Piper - chunk length: {len(safe_chunk)}")
                print(f"DEBUG: Chunk preview: {repr(safe_chunk[:100])}")

                # Final verification before sending to Piper
                for i, ch in enumerate(safe_chunk):
                    cp = ord(ch)
                    if 0xD800 <= cp <= 0xDFFF:
                        print(f"CRITICAL: Surrogate {repr(ch)} at pos {i} about to be sent to Piper!")
                        # Force remove it
                        safe_chunk = safe_chunk[:i] + safe_chunk[i+1:]
                        # no break: continue scanning to remove any others

                # Write chunk as a single UTF-8 line
                with tempfile.NamedTemporaryFile(delete=False, suffix=".txt", mode="w", encoding="utf-8", newline="\n") as tf_in:
                    tf_in.write(safe_chunk.strip().replace("\r\n", "\n").replace("\r", "\n") + "\n")
                    txt_path = Path(tf_in.name)

                cmd = [
                    str(python_exe),
                    "-m",
                    "piper",
                    "--model",
                    str(model_path),
                    "--config",
                    str(config_path),
                    "--output_file",
                    str(wav_path),
                    "--input-file",
                    str(txt_path),
                ]

                # Set UTF-8 environment for subprocess (PYTHONUTF8 ensures UTF-8 stdio on Windows)
                env = dict(os.environ)
                env['PYTHONUTF8'] = '1'
                env['LC_ALL'] = 'C.UTF-8'
                env['LANG'] = 'C.UTF-8'
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                )
                if proc.returncode != 0:
                    err = (proc.stderr or b"").decode("utf-8", errors="ignore").strip()
                    print(f"DEBUG: Piper failed with chunk: {repr(safe_chunk[:200])}")
                    print(f"DEBUG: Piper stderr: {err}")
                    return False, f"Piper error: {err or 'non-zero exit'}"
                # Read WAV
                with wave.open(str(wav_path), "rb") as w:
                    sr = int(w.getframerate())
                    n = w.getnframes()
                    raw = w.readframes(n)
                    import numpy as _np
                    x = _np.frombuffer(raw, dtype=_np.int16).astype(_np.float32) / 32768.0
                    # Piper outputs mono by default; if stereo, downmix
                    if w.getnchannels() == 2:
                        x = x.reshape(-1, 2).mean(axis=1)
                audios.append(x)
            finally:
                try:
                    # Clean temp text file if created
                    try:
                        txt_path.unlink(missing_ok=True)  # type: ignore[name-defined]
                    except Exception:
                        pass
                    wav_path.unlink(missing_ok=True)
                except Exception:
                    pass
            done_chars += len(chunk)
            if progress_cb:
                progress_cb(done_chars, total_chars)
        if not audios:
            return False, "Piper returned no audio"
        import numpy as _np
        y = _np.concatenate(audios)
        # Encode MP3
        y = _np.clip(y, -1.0, 1.0)
        y16 = (y * 32767.0).astype(_np.int16)
        enc = lameenc.Encoder()
        enc.set_bit_rate(128)
        enc.set_quality(2)
        enc.set_in_sample_rate(int(sr))
        enc.set_channels(1)
        mp3_bytes = enc.encode(y16.tobytes()) + enc.flush()
        try:
            with open(mp3_path, 'wb') as f:
                f.write(mp3_bytes)
        except Exception as e:
            return False, f"Save error: {e}"
        return True, "Done"

    # ---------- Filename helpers ----------
    def _sanitize_component(self, s: str) -> str:
        try:
            s = (s or "").strip()
            # Remove Windows-illegal filename characters and collapse spaces
            import re as _re
            s = _re.sub(r"[\\/:*?\"<>|]", " ", s)
            s = _re.sub(r"\s+", " ", s).strip()
            # Avoid trailing dots/spaces
            s = s.rstrip(" .")
            # Guard empty
            return s or "output"
        except Exception:
            return "output"

    def _build_output_filename(self, stem: str, part_num: int, pages_str: str | None, page_num: int | None, ext: str, out_dir: str | Path) -> str:
        # Compose according to spec and cap total Windows path length by truncating pages/stem when needed
        safe_stem = self._sanitize_component(stem)
        if page_num is not None:
            name = f"{safe_stem} - Part {int(part_num)} - p{int(page_num)}{ext}"
        else:
            pages = self._sanitize_component(pages_str or "")
            name = f"{safe_stem} - Part {int(part_num)} - {pages}{ext}" if pages else f"{safe_stem} - Part {int(part_num)}{ext}"
        # Cap total length (~240 chars for full path for safety)
        try:
            MAX_TOTAL = 240
            full = str(Path(out_dir) / name)
            if len(full) > MAX_TOTAL:
                # Try truncating pages component first
                if page_num is None and (pages_str or ""):
                    pages = self._sanitize_component(pages_str or "")
                    if len(pages) > 10:
                        keep = max(10, 60 - len(safe_stem))
                        short_pages = (pages[:keep] + "…") if len(pages) > keep else pages
                        name = f"{safe_stem} - Part {int(part_num)} - {short_pages}{ext}"
                        full = str(Path(out_dir) / name)
                # If still too long, truncate stem
                if len(full) > MAX_TOTAL:
                    base_len = max(8, 40)
                    short_stem = (safe_stem[:base_len] + "…") if len(safe_stem) > base_len else safe_stem
                    if page_num is not None:
                        name = f"{short_stem} - Part {int(part_num)} - p{int(page_num)}{ext}"
                    else:
                        pages = self._sanitize_component(pages_str or "")
                        name = f"{short_stem} - Part {int(part_num)} - {pages}{ext}" if pages else f"{short_stem} - Part {int(part_num)}{ext}"
        except Exception:
            pass
        return name

    def _on_export_text_pdf(self):
        # Export the cleaned, cropped text to a PDF for review
        try:
            if self._doc is None:
                self.synth_status.setText("Open a PDF first")
                return
            out_dir = self.output_dir_edit.text().strip() or str(Path.home())
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            base_name_in = (self.output_name_edit.text() or "").strip() or (Path(self._pdf_path).stem + ".pdf")
            stem = Path(base_name_in).stem
            target = self._unique_path(Path(out_dir) / f"{stem} - Text.pdf")

            # Gather text according to current selection mode (per-page checkbox just affects synthesis filenames; here we export all selected pages per part into one PDF)
            all_parts = self.selection_manager.get_parts()
            items: list[tuple[int, int | None, str]] = []
            for pnum in sorted(all_parts.keys()):
                sel = all_parts.get(pnum)
                pages = sel.pages if sel else set()
                if not pages:
                    continue
                txt = self._gather_pages_text(pages)
                if txt:
                    items.append((pnum, None, txt))
            if not items:
                self.synth_status.setText("No pages selected to export")
                return

            ok, msg = self._write_text_pdf(target, items)
            self.synth_status.setText(msg)
            if ok:
                self.statusBar().showMessage(f"Saved: {target}", 4000)
        except Exception as e:
            self.synth_status.setText(f"Export failed: {e}")

    def _write_text_pdf(self, path: Path, items: list[tuple[int, int | None, str]]) -> tuple[bool, str]:
        # Minimal dependency PDF writer using reportlab
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
            from reportlab.lib.units import cm
        except Exception:
            return False, "Missing dependency: reportlab (pip install reportlab)"

        try:
            doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2*cm, rightMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
            styles = getSampleStyleSheet()
            story = []
            for idx, (pnum, _, text) in enumerate(items, start=1):
                title = f"Part {pnum}"
                story.append(Paragraph(title, styles['Heading2']))
                # Escape paragraph text into simple <br/> separated chunks to keep paragraphs
                for para in (text or "").split("\n\n"):
                    safe = para.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    story.append(Paragraph(safe.replace("\n", "<br/>"), styles['BodyText']))
                    story.append(Spacer(1, 0.3*cm))
                if idx < len(items):
                    story.append(PageBreak())
            doc.build(story)
            return True, "Exported cleaned text PDF"
        except Exception as e:
            return False, f"PDF write error: {e}"

    def _on_per_page_toggled(self, state: int):
        # Persist immediately when the checkbox changes
        try:
            exp = self._settings.setdefault("export", {})
            exp["per_page"] = bool(self.per_page_check.isChecked())
            self._save_settings()
        except Exception:
            pass

    def _on_auto_hf_toggled(self, state: int):
        # Persist and (re)analyze current doc to suggest bands; user can still tweak
        try:
            exp = self._settings.setdefault("export", {})
            exp["auto_hf"] = bool(self.auto_hf_check.isChecked())
            self._save_settings()
        except Exception:
            pass
        try:
            if self._doc is not None and bool(self.auto_hf_check.isChecked()):
                bands = detect_header_footer_bands(self._doc, sample_pages=min(12, len(self._doc)), max_pct=0.15)
                if bands:
                    # Apply suggested top/bottom/left/right
                    self._crop_global = (
                        float(bands.top_pct),
                        float(bands.bottom_pct),
                        float(getattr(bands, 'left_pct', 0.0) or 0.0),
                        float(getattr(bands, 'right_pct', 0.0) or 0.0),
                    )
                    # Update UI and persist
                    self._update_crop_overlay_for_current()
                    self._persist_selections()
                    self.statusBar().showMessage(
                        f"Auto crop applied (T{int(bands.top_pct*100)} B{int(bands.bottom_pct*100)} L{int(self._crop_global[2]*100)} R{int(self._crop_global[3]*100)}%)",
                        4000,
                    )
        except Exception:
            pass

    def _fmt_hms(self, secs: float) -> str:
        secs = max(0, int(secs))
        h, rem = divmod(secs, 3600)
        m, s = divmod(rem, 60)
        return (f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}")

    def _on_synth_progress(self, percent: int, elapsed_sec: float, eta_sec: float):
        self.synth_part_progress.setValue(max(0, min(100, int(percent))))
        self.synth_part_progress.setFormat(f"{self._fmt_hms(elapsed_sec)} elapsed · ~{self._fmt_hms(eta_sec)} left")
        try:
            self._synth_last_frac = max(0.0, min(1.0, float(percent) / 100.0))
        except Exception:
            pass

    def _on_synth_finished(self, result: object):
        ok, msg = result if isinstance(result, tuple) else (False, str(result))
        self.synth_status.setText(msg)
        self.generate_btn.setEnabled(True)
        self.synth_part_progress.setVisible(False)
        try:
            self._synth_tick.stop()
        except Exception:
            pass
        if ok:
            self.statusBar().showMessage("Synthesis complete", 3000)
        else:
            try:
                QMessageBox.critical(
                    self,
                    "Synthesis Error",
                    f"Failed to synthesize audio.\n\nDetails: {msg}",
                    QMessageBox.Ok,
                )
            except Exception:
                pass

    def _on_synth_tick(self):
        # Update elapsed/ETA once per second even if no progress callbacks arrive
        try:
            if not hasattr(self, 'synth_part_progress'):
                return
            if not getattr(self, '_worker', None) or not getattr(self._worker, 'isRunning', lambda: False)():
                return
            if self._synth_start_time is None:
                return
            import time as _time
            elapsed = float(_time.time() - float(self._synth_start_time))
            frac = float(self._synth_last_frac or 0.0)
            eta = (elapsed * (1.0 - frac) / frac) if frac > 0.0 else 0.0
            self.synth_part_progress.setFormat(f"{self._fmt_hms(elapsed)} elapsed · ~{self._fmt_hms(eta)} left")
        except Exception:
            pass

    def _sanitize_for_tts(self, text: str) -> str:
        """Remove problematic characters for CLI TTS tools (e.g., Piper),
        especially UTF-16 surrogate code points and non-text controls.
        """
        try:
            if not text:
                return ""
            
            # Debug: log problematic characters
            import unicodedata as _ud
            problematic = []
            for i, ch in enumerate(text):
                cp = ord(ch)
                if 0xD800 <= cp <= 0xDFFF:
                    problematic.append(f"pos {i}: U+{cp:04X} ({repr(ch)})")
            
            if problematic:
                print(f"DEBUG: Found surrogates before cleaning: {', '.join(problematic)}")
                print(f"DEBUG: Text snippet around surrogates: {repr(text[:50])}")
            
            # Brute force approach: only keep characters that can be encoded
            out = []
            for i, ch in enumerate(text):
                try:
                    # Test if character can be encoded to UTF-8
                    test_bytes = ch.encode('utf-8')
                    # Additional checks for problematic ranges
                    cp = ord(ch)
                    if 0xD800 <= cp <= 0xDFFF:  # Surrogates - should never pass encode test
                        print(f"DEBUG: Surrogate {repr(ch)} at pos {i} somehow passed encode test!")
                        continue
                    if cp < 32 and ch not in ("\t", "\n", "\r"):  # Controls
                        continue
                    if 0x7F <= cp <= 0x9F:  # C1 controls
                        continue
                    if 0xFDD0 <= cp <= 0xFDEF or (cp & 0xFFFF) in (0xFFFE, 0xFFFF):  # Non-characters
                        continue
                    # Character passed all tests
                    out.append(ch)
                except UnicodeEncodeError as e:
                    print(f"DEBUG: Character {repr(ch)} at pos {i} failed UTF-8 encode: {e}")
                    continue
                except Exception as e:
                    print(f"DEBUG: Character {repr(ch)} at pos {i} failed with error: {e}")
                    continue
            
            result = "".join(out)
            
            # Verify no surrogates remain
            remaining_surrogates = []
            for i, ch in enumerate(result):
                cp = ord(ch)
                if 0xD800 <= cp <= 0xDFFF:
                    remaining_surrogates.append(f"pos {i}: U+{cp:04X} ({repr(ch)})")
            
            if remaining_surrogates:
                print(f"ERROR: Surrogates still present after cleaning: {', '.join(remaining_surrogates)}")
                print(f"ERROR: Result text: {repr(result[:50])}")
                # Emergency fallback - remove by regex
                import re
                result = re.sub(r'[\uD800-\uDFFF]', '', result)
                print(f"DEBUG: After regex cleanup: {repr(result[:50])}")
            
            return result
            
        except Exception as e:
            print(f"ERROR: Exception in _sanitize_for_tts: {e}")
            # Last resort: byte-level cleaning
            try:
                return text.encode('utf-8', errors='ignore').decode('utf-8', errors='ignore')
            except Exception:
                return ""

    def _gather_pages_text(self, pages: set[int]) -> str:
        if not pages:
            return ""
        # PDF path
        if self._doc is not None:
            total = len(self._doc)
            valid = sorted(p for p in pages if 1 <= p <= total)
            if not valid:
                return ""
            chunks: list[str] = []
            try:
                for p in valid:
                    txt = self._page_text_with_crop(p - 1)
                    if txt:
                        chunks.append(txt)
            except Exception:
                return ""
            raw = "\n\n".join(chunks).strip()
            cleaned = basic_clean(raw)
            return self._sanitize_for_tts(cleaned)
        # Text document path (DOCX/EPUB/etc.)
        if self._text_pages is not None:
            total = len(self._text_pages or [])
            valid = sorted(p for p in pages if 1 <= p <= total)
            if not valid:
                return ""
            chunks = [(self._text_pages[p-1] or "").strip() for p in valid]
            raw = "\n\n".join(c for c in chunks if c)
            cleaned = basic_clean(raw)
            return self._sanitize_for_tts(cleaned)
        return ""

    def _get_effective_crop_for_page(self, page_index: int) -> tuple[float, float]:
        try:
            if page_index in self._crop_per_page:
                return self._crop_per_page.get(page_index, self._crop_global)
        except Exception:
            pass
        return self._crop_global

    def _page_text_with_crop(self, page_index: int) -> str:
        if self._doc is None or page_index < 0 or page_index >= len(self._doc):
            return ""
        try:
            import fitz  # PyMuPDF
        except Exception:
            return ""
        page = self._doc[page_index]
        top_pct, bot_pct, left_pct, right_pct = self._get_effective_crop_for_page(page_index)
        rect = page.rect
        H = float(rect.height)
        W = float(rect.width)
        if H <= 0:
            return page.get_text("text") or ""
        y_top = float(rect.y0) + H * float(top_pct)
        y_bottom = float(rect.y1) - H * float(bot_pct)
        x_left = float(rect.x0) + W * float(left_pct)
        x_right = float(rect.x1) - W * float(right_pct)
        try:
            full_text = page.get_text("text") or ""
            # Sanitize immediately after extraction
            full_text = self._sanitize_for_tts(full_text)
        except Exception:
            full_text = ""
        try:
            blocks = page.get_text("blocks") or []
        except Exception:
            return full_text
        kept: list[str] = []
        # First pass: keep blocks whose centers fall inside the crop rect (robust against tiny overflow)
        for b in blocks:
            # Expect: (x0, y0, x1, y1, text, ...)
            if not isinstance(b, (list, tuple)) or len(b) < 5:
                continue
            try:
                x0, y0, x1, y1, content = b[:5]
            except Exception:
                continue
            if not isinstance(content, str) or not content.strip():
                continue
            # Sanitize block content immediately
            content = self._sanitize_for_tts(content)
            if not content.strip():
                continue
            cx = (float(x0) + float(x1)) * 0.5
            cy = (float(y0) + float(y1)) * 0.5
            if (x_left <= cx <= x_right) and (y_top <= cy <= y_bottom):
                kept.append(content.strip())
        # Fallback: if nothing was kept, include blocks that intersect the crop rect at all
        if not kept:
            for b in blocks:
                if not isinstance(b, (list, tuple)) or len(b) < 5:
                    continue
                try:
                    x0, y0, x1, y1, content = b[:5]
                except Exception:
                    continue
                if not isinstance(content, str) or not content.strip():
                    continue
                # Sanitize block content immediately
                content = self._sanitize_for_tts(content)
                if not content.strip():
                    continue
                ix0 = max(float(x0), x_left)
                iy0 = max(float(y0), y_top)
                ix1 = min(float(x1), x_right)
                iy1 = min(float(y1), y_bottom)
                if (ix1 > ix0) and (iy1 > iy0):
                    kept.append(content.strip())
        kept_text = "\n".join(kept).strip()
        # Final fallback: if still empty or implausibly short, return full page text
        if not kept_text:
            return full_text
        if full_text and len(kept_text) < max(40, len(full_text) // 10):
            # If cropped text is < 10% of full page or under 40 chars, assume over-crop
            return full_text
        return kept_text

        # If auto H/F is enabled, suggest/apply bands now
        try:
            if hasattr(self, 'auto_hf_check') and bool(self.auto_hf_check.isChecked()):
                bands = detect_header_footer_bands(self._doc, sample_pages=min(12, len(self._doc)), max_pct=0.15)
                if bands:
                    self._crop_global = (
                        float(bands.top_pct),
                        float(bands.bottom_pct),
                        float(getattr(bands, 'left_pct', 0.0) or 0.0),
                        float(getattr(bands, 'right_pct', 0.0) or 0.0),
                    )
                    self._update_crop_overlay_for_current()
                    self._persist_selections()
                    self.statusBar().showMessage(
                        f"Auto crop applied (T{int(bands.top_pct*100)} B{int(bands.bottom_pct*100)} L{int(self._crop_global[2]*100)} R{int(self._crop_global[3]*100)}%)",
                        4000,
                    )
        except Exception:
            pass

    def _split_text_chunks(self, text: str, max_chars: int = 400) -> list[str]:
        # Delegate to shared helper
        return split_text_chunks(text, max_chars=max_chars)

    def _resolve_kokoro_path(self, choice: str) -> tuple[Path | None, Path | None]:
        base = MODELS_ROOT / "kokoro"
        # Use the 82M-v1.0 model
        d = base / "82M-v1.0"

        # Find model
        m = d / "onnx" / "model.onnx"
        if not m.exists():
            # Try to find any .onnx in onnx/
            try:
                m = next((d / "onnx").glob("*.onnx"))
            except StopIteration:
                m = None

        # Find voices
        v = d / "voices-v1.0.bin"
        if not v.exists():
            v = base / "voices-v1.0.bin"

        return m, v

    def _synth_with_kokoro(self, text: str, mp3_path: Path, progress_cb=None, model_choice: str = "") -> tuple[bool, str]:
        # Use ONNX with the specific model selected by user
        model_path, voices_path = self._resolve_kokoro_path(model_choice)

        if not model_path or not model_path.exists():
            return False, f"Model file not found: {model_path}"
        
        if not voices_path or not voices_path.exists():
            return False, f"Voices file not found: {voices_path}"

        try:
            print(f"DEBUG: Using ONNX model: {model_path}")
            import numpy as np
            import lameenc
            from ttos.ui.tts_kokoro import SafeKokoro

            ko = SafeKokoro(str(model_path), str(voices_path))

            audios: list[np.ndarray] = []
            chunks = self._split_text_chunks(text, max_chars=400)
            total_chars = sum(len(c) for c in chunks) or len(text)
            done_chars = 0

            for chunk in chunks:
                # Use helper from tts_kokoro
                audio, sr = kokoro_create_audio(ko, chunk, voice='af_sarah')
                audios.append(audio)
                done_chars += len(chunk)
                if progress_cb:
                    progress_cb(done_chars, total_chars)

            if not audios:
                return False, "Kokoro returned no audio"

            y = np.concatenate(audios)

            # Convert float32 to int16 for lameenc
            if y.dtype == np.float32:
                y = (y * 32767).clip(-32768, 32767).astype(np.int16)

            # Encode to MP3
            encoder = lameenc.Encoder()
            encoder.set_bit_rate(192)
            encoder.set_in_sample_rate(sr)
            encoder.set_channels(1)
            encoder.set_quality(2)
            mp3_data = encoder.encode(y.tobytes())
            mp3_data += encoder.flush()

            with open(mp3_path, "wb") as f:
                f.write(mp3_data)

            print(f"DEBUG: Successfully generated audio using {model_path.parent.parent.name}")
            return True, ""

        except Exception as e:
            import traceback
            print(f"ERROR: ONNX synthesis failed with {model_path}")
            print(f"Exception: {e}")
            print(traceback.format_exc())
            return False, f"Kokoro synthesis error: {e} (pip install numpy lameenc kokoro-onnx)"


            # Locate ONNX model and voices file
            ok, msg, model_path, voices_path = self._find_kokoro_onnx_files()
            if not ok:
                return False, msg
            
            # Log diagnostic info for debugging
            try:
                log_info_to_file(
                    "Kokoro initialization starting",
                    context={
                        "app_root": PROJECT_ROOT,
                        "model_path": model_path,
                        "voices_path": voices_path,
                        "model_exists": model_path.exists() if model_path else False,
                        "voices_exists": voices_path.exists() if voices_path else False,
                        "sys.executable": sys.executable,
                        "sys.frozen": getattr(sys, 'frozen', False),
                    },
                    app_root=PROJECT_ROOT
                )
            except Exception:
                pass  # Don't fail if logging fails
            
            try:
                # Choose providers based on compute setting and availability
                providers = ["CPUExecutionProvider"]
                try:
                    desired_gpu = (self._get_compute_device() == 'GPU')
                    if desired_gpu:
                        av = ort.get_available_providers()
                        # Prefer CUDA if available; else try DirectML on Windows
                        if "CUDAExecutionProvider" in av:
                            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                        elif "DmlExecutionProvider" in av:
                            providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
                except Exception:
                    pass

                # kokoro-onnx Kokoro() may not accept a 'providers' kwarg; create the instance
                # and then replace its ONNX Runtime session with one configured for our providers.
                ko = KO(model_path=str(model_path), voices_path=str(voices_path))  # type: ignore
                try:
                    # Replace underlying session to enforce selected execution providers
                    _new_sess = ort.InferenceSession(str(model_path), providers=providers)
                    # Create a proxy that coerces inputs to the expected dtypes for this session
                    class _ORTSessionProxy:
                        def __init__(self, sess):
                            self._s = sess
                            try:
                                self._in_types = {i.name: i.type for i in sess.get_inputs()}
                            except Exception:
                                self._in_types = {}
                        def __getattr__(self, name):
                            return getattr(self._s, name)
                        def run(self, output_names, input_feed, run_options=None):
                            import numpy as _np
                            converted = {}
                            try:
                                meta = self._in_types
                                for k, v in (input_feed or {}).items():
                                    exp = meta.get(k)
                                    arr = v
                                    try:
                                        if exp:
                                            if not isinstance(arr, _np.ndarray):
                                                arr = _np.asarray(arr)
                                            if "float16" in exp or "float" in exp:
                                                arr = arr.astype(_np.float32, copy=False)
                                            elif "int64" in exp:
                                                arr = arr.astype(_np.int64, copy=False)
                                            elif "int32" in exp:
                                                arr = arr.astype(_np.int32, copy=False)
                                    except Exception:
                                        pass
                                    converted[k] = arr
                            except Exception:
                                converted = input_feed
                            return self._s.run(output_names, converted, run_options)

                    proxy = _ORTSessionProxy(_new_sess)
                    if hasattr(ko, 'sess'):
                        setattr(ko, 'sess', proxy)
                    elif hasattr(ko, 'session'):
                        setattr(ko, 'session', proxy)
                except Exception:
                    # If this fails, the default session from the library will be used (likely CPU)
                    pass
                # Chunk text to avoid oversize inputs that can lead to internal concat mismatches
                # Use a slightly smaller chunk size for ONNX to avoid long phoneme sequences
                chunks = self._split_text_chunks(text, max_chars=300)
                total_chars = sum(len(c) for c in chunks) or len(text)
                done_chars = 0
                audios: list[np.ndarray] = []
                sr = 24000
                for chunk in chunks:
                    audio, sr = kokoro_create_audio(
                        ko,
                        chunk,
                        voice='af_sarah',
                        speed=1.0,
                        lang='en-us',
                        trim=True,
                    )
                    if audio.size:
                        audios.append(audio)
                    done_chars += len(chunk)
                    if progress_cb:
                        progress_cb(done_chars, total_chars)
                if not audios:
                    return False, "Kokoro-ONNX returned no audio"
                y = np.concatenate(audios)
            except Exception as e3:
                # Write detailed error log
                try:
                    log_file = log_error_to_file(
                        e3,
                        context={
                            "app_root": PROJECT_ROOT,
                            "model_path": model_path,
                            "voices_path": voices_path,
                            "model_path_str": str(model_path),
                            "voices_path_str": str(voices_path),
                            "model_exists": model_path.exists() if model_path else False,
                            "voices_exists": voices_path.exists() if voices_path else False,
                            "model_size": model_path.stat().st_size if model_path and model_path.exists() else "N/A",
                            "voices_size": voices_path.stat().st_size if voices_path and voices_path.exists() else "N/A",
                            "sys.executable": sys.executable,
                            "sys.frozen": getattr(sys, 'frozen', False),
                            "providers": providers if 'providers' in locals() else "N/A",
                        },
                        app_root=PROJECT_ROOT
                    )
                    error_msg = f"Kokoro-ONNX error (model={model_path.name}): {e3}\nError log: {log_file}"
                except Exception:
                    error_msg = f"Kokoro-ONNX error (model={model_path.name}): {e3}"
                
                return False, error_msg

        try:
            # Normalize and convert to int16 then encode as MP3
            import numpy as np  # type: ignore
            import lameenc  # type: ignore
            y = np.clip(y, -1.0, 1.0)
            y16 = (y * 32767.0).astype(np.int16)
            enc = lameenc.Encoder()
            enc.set_bit_rate(128)
            enc.set_quality(2)
            enc.set_in_sample_rate(sr)
            enc.set_channels(1)
            mp3_bytes = enc.encode(y16.tobytes()) + enc.flush()
            with open(mp3_path, 'wb') as f:
                f.write(mp3_bytes)
            return True, "Done"
        except Exception as e:
            return False, f"Encoding error: {e}"

    def _find_kokoro_onnx_files(self) -> tuple[bool, str, Path | None, Path | None]:
        """Try to find ONNX model and voices file for kokoro-onnx.
        Returns: (ok, msg, model_path, voices_path)
        """
        ok, msg, model_path, voices_path = find_kokoro_onnx_files(_KOKORO_SEARCH_ROOT)
        if not ok and MODELS_ROOT != _KOKORO_SEARCH_ROOT:
            # Fallback: attempt search relative to the resolved models directory itself
            try:
                alt_root = MODELS_ROOT.parent if MODELS_ROOT.parent != MODELS_ROOT else MODELS_ROOT
                if alt_root != _KOKORO_SEARCH_ROOT:
                    ok, msg, model_path, voices_path = find_kokoro_onnx_files(alt_root)
            except Exception:
                pass
        return ok, msg, model_path, voices_path

    # ---------- Qt event filter to auto-commit on focus-out ----------
    def eventFilter(self, obj, event):
        try:
            from PySide6.QtCore import QEvent
            if obj is self.ranges_input and event.type() == QEvent.FocusOut:
                # The textEdited signal already handles saving, so this might be redundant
                # but can serve as a final commit.
                self._on_ranges_edited(self.ranges_input.text() or "")
            # Ctrl+Wheel zoom on preview viewport
            if obj is getattr(self.preview_scroll, 'viewport', lambda: None)() and event.type() == QEvent.Wheel:
                # Always zoom on wheel; use scrollbars to pan
                try:
                    dy = 0
                    try:
                        dy = event.angleDelta().y()
                    except Exception:
                        dy = getattr(event, 'delta', lambda: 0)()
                    if dy > 0:
                        self._on_zoom_step(1)
                    elif dy < 0:
                        self._on_zoom_step(-1)
                    event.accept()
                    return True
                except Exception:
                    pass
        except Exception:
            pass
        return super().eventFilter(obj, event)

    # ---------- Helpers ----------
    def _unique_path(self, path: Path) -> Path:
        """If path exists, add numeric suffix to make it unique."""
        p = Path(path)
        if not p.exists():
            return p
        stem = p.stem
        ext = p.suffix
        parent = p.parent
        i = 1
        while True:
            cand = parent / f"{stem} ({i}){ext}"
            if not cand.exists():
                return cand
            i += 1

    # ---------- Zoom controls ----------
    def _on_zoom_step(self, direction: int):
        try:
            direction = 1 if int(direction) >= 0 else -1
        except Exception:
            direction = 1
        self._zoom_mode = 'manual'
        factor = 1.25 if direction > 0 else 0.8
        self._zoom_scale = max(0.05, min(8.0, float(self._zoom_scale) * factor))
        self._update_fit_to_page()

    def _on_zoom_fit(self):
        self._zoom_mode = 'fit'
        self._update_fit_to_page()

    def _update_zoom_label(self):
        try:
            if hasattr(self, 'zoom_label'):
                if self._zoom_mode == 'fit':
                    self.zoom_label.setText(f"{int(round(self._last_display_scale*100))}% (Fit)")
                else:
                    self.zoom_label.setText(f"{int(round(self._zoom_scale*100))}%")
        except Exception:
            pass


def run():
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()

