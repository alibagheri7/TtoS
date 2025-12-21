from __future__ import annotations
from pathlib import Path  # noqa: F401 - used by callers for hints
import sys

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None  # type: ignore


def open_pdf(path: str):
    if fitz is None:
        raise RuntimeError("PyMuPDF not installed (pip install pymupdf)")
    return fitz.open(path)


def page_texts(doc) -> list[str]:
    if doc is None:
        return []
    out: list[str] = []
    for pno in range(len(doc)):
        page = doc[pno]
        txt = page.get_text("text") or ""
        out.append(txt)
    return out


def render_page_pixmap(doc, pno: int, dpi: int = 150):
    if fitz is None or doc is None:
        return None
    page = doc[pno]
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return pix


def get_app_root() -> Path:
    """Get the application root directory, whether running from source or frozen."""
    if getattr(sys, 'frozen', False):
        # Running as a PyInstaller bundle - use the install directory (parent of exe)
        # NOT _MEIPASS (which is a temp extraction dir), so models live at {app}\models\
        return Path(sys.executable).resolve().parent
    # Running from source, assuming this util is in scripts/ui/
    return Path(__file__).resolve().parents[2]

