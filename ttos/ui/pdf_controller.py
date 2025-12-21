from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QListWidgetItem

# Forward-declare types to avoid circular imports if MainWindow is type-hinted
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .app import MainWindow

class PDFController:
    def __init__(self, main_window: MainWindow):
        self.mw = main_window
        self._doc = None
        self._pdf_path: str | None = None
        self._original_pixmap: QPixmap | None = None

    def doc(self):
        return self._doc

    def pdf_path(self) -> str | None:
        return self._pdf_path
    
    def original_pixmap(self) -> QPixmap | None:
        return self._original_pixmap

    def load_pdf_pages(self, path: str):
        try:
            import fitz  # PyMuPDF
        except Exception:
            self.mw.statusBar().showMessage("PyMuPDF not installed (pip install pymupdf)", 5000)
            return

        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass

        self._pdf_path = path
        self.mw._pdf_path = path # Also update in main window for now
        self._doc = fitz.open(path)
        self.mw.pages_list.clear()
        
        # Reset selection manager for the new document
        self.mw.selection_manager.set_total_pages(len(self._doc))
        
        for pno in range(len(self._doc)):
            page = self._doc[pno]
            txt = page.get_text("text").strip().splitlines()
            first = " ".join(txt[:5])[:160] if txt else "(blank)"
            item = QListWidgetItem(f"Page {pno+1}: {first}")
            item.setData(Qt.UserRole, pno)
            self.mw.pages_list.addItem(item)
        self.mw.statusBar().showMessage(f"Loaded {len(self._doc)} pages", 3000)
        
        total = len(self._doc)
        self.mw.range_from.setMaximum(max(1, total))
        self.mw.range_to.setMaximum(max(1, total))
        self.mw.range_from.setValue(1)
        self.mw.range_to.setValue(min(5, total))

    def show_preview(self, item: QListWidgetItem | None):
        if item is None:
            self.mw.preview_label.clear()
            self._original_pixmap = None
            return
        pno = item.data(Qt.UserRole)
        if pno is None or self._doc is None:
            self.mw.preview_label.setText(item.text())
            self._original_pixmap = None
            return
        try:
            pixmap = self._render_page_image(int(pno))
            self._original_pixmap = pixmap
            self.update_fit_to_page()
        except Exception as e:
            self.mw.preview_label.setText(f"[Error rendering page: {e}]")
            self._original_pixmap = None

    def _render_page_image(self, pno: int, dpi: int = 150) -> QPixmap | None:
        try:
            import fitz  # PyMuPDF  # noqa: F401
        except Exception:
            return None
        if self._doc is None:
            return None
        page = self._doc[pno]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        qimg = qimg.copy()  # detach from buffer
        return QPixmap.fromImage(qimg)

    def update_fit_to_page(self):
        if not self._original_pixmap:
            return
        viewport = self.mw.preview_scroll.viewport()
        if viewport is None:
            return
        avail_w = max(1, viewport.width() - 8)
        avail_h = max(1, viewport.height() - 8)
        pix = self._original_pixmap
        if pix.isNull():
            return
        scale = min(avail_w / pix.width(), avail_h / pix.height())
        target_w = max(1, int(pix.width() * scale))
        target_h = max(1, int(pix.height() * scale))
        scaled = pix.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.mw.preview_label.setPixmap(scaled)

    def gather_pages_text(self, pages: set[int]) -> str:
        if self._doc is None or not pages:
            return ""
        total = len(self._doc)
        valid = sorted(p for p in pages if 1 <= p <= total)
        if not valid:
            return ""
        chunks: list[str] = []
        try:
            for p in valid:
                page = self._doc[p - 1]
                txt = page.get_text("text") or ""
                if txt:
                    chunks.append(txt)
        except Exception:
            return ""
        raw = "\n\n".join(chunks).strip()
        
        # basic_clean is imported in app.py, call it from there
        return self.mw.basic_clean(raw)

