from typing import List, Optional
from .models import Chapter
from .cleaners import basic_clean
from .header_footer import detect_header_footer_bands


def parse_pdf(path: str, prefer: str = "pymupdf", page_limit: Optional[int] = None, auto_header_footer: bool = False) -> List[Chapter]:
    if prefer != "pymupdf":
        raise ValueError("Only 'pymupdf' is supported in stage 01")

    try:
        import fitz  # type: ignore  # PyMuPDF
    except Exception as e:
        raise ImportError("PyMuPDF (fitz) is required for PDF parsing in stage 01") from e

    doc = fitz.open(path)
    texts = []
    total_pages = len(doc)
    end = min(total_pages, page_limit) if page_limit else total_pages
    bands = None
    if auto_header_footer:
        try:
            bands = detect_header_footer_bands(doc, sample_pages=min(12, end), max_pct=0.15)
        except Exception:
            bands = None
    for pno in range(end):
        page = doc[pno]
        if not bands:
            txt = page.get_text("text")
        else:
            # Filter blocks within bands (top/bottom and optionally left/right)
            rect = page.rect
            H = float(rect.height)
            W = float(rect.width)
            try:
                blocks = page.get_text("blocks") or []
            except Exception:
                blocks = []
            if not blocks or H <= 0:
                txt = page.get_text("text")
            else:
                y_top = float(rect.y0) + H * float(bands.top_pct)
                y_bottom = float(rect.y1) - H * float(bands.bottom_pct)
                left_pct = float(getattr(bands, 'left_pct', 0.0) or 0.0)
                right_pct = float(getattr(bands, 'right_pct', 0.0) or 0.0)
                x_left = float(rect.x0) + W * left_pct
                x_right = float(rect.x1) - W * right_pct
                kept = []
                for b in blocks:
                    if not isinstance(b, (list, tuple)) or len(b) < 5:
                        continue
                    x0, y0, x1, y1, content = b[:5]
                    if (
                        isinstance(content, str) and content.strip()
                        and y0 >= y_top and y1 <= y_bottom
                        and x0 >= x_left and x1 <= x_right
                    ):
                        kept.append(content.strip())
                txt = "\n".join(kept)
        texts.append(txt)

    raw = "\n\n".join(texts)
    cleaned = basic_clean(raw)

    title = doc.metadata.get("title") or path.split("/")[-1].split("\\")[-1]
    chapter = Chapter(title=title or "Document", text=cleaned, index=0, source_range=(0, end - 1))
    return [chapter]

