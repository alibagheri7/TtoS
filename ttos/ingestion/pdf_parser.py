"""The PyMuPDF boundary shared by ingestion, preview and export."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .cleaners import basic_clean
from .header_footer import detect_header_footer_bands
from .models import Chapter

Margins = tuple[float, float, float, float]
DEFAULT_MARGINS: Margins = (0.06, 0.06, 0.0, 0.0)


@dataclass
class Crop:
    margins: Margins = DEFAULT_MARGINS
    per_page: dict[int, Margins] = field(default_factory=dict)

    def for_page(self, index: int) -> Margins:
        return self.per_page.get(index, self.margins)


class PdfDocument:
    """Owns an open file. Page indices (including crop keys) are zero-based."""

    def __init__(self, path: Path | str) -> None:
        try:
            import pymupdf
        except ImportError as exc:
            raise ImportError("PDF support requires PyMuPDF") from exc
        self.path = Path(path)
        self._doc = pymupdf.open(str(path))
        if self._doc.needs_pass or not self._doc.is_pdf or not len(self._doc):
            self.close()
            raise ValueError("Expected a readable, unencrypted PDF with at least one page")
        self.crop = Crop()

    def __len__(self) -> int:
        return len(self._doc)

    def __enter__(self) -> PdfDocument:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if not self._doc.is_closed:
            self._doc.close()

    @property
    def title(self) -> str:
        return self._doc.metadata.get("title") or self.path.name

    def detect_margins(self, limit: int = 12) -> Margins | None:
        bands = detect_header_footer_bands(self, sample_pages=min(12, limit))
        if bands:
            return bands.top_pct, bands.bottom_pct, bands.left_pct, bands.right_pct
        return None

    def render(self, index: int, dpi: int = 150):
        return self._doc[index].get_pixmap(dpi=dpi, alpha=False)

    def layout(self, index: int):
        """Return page geometry and text blocks for cropping and margin detection."""
        page = self._doc[index]
        return page.rect, page.get_text("blocks") or []

    def text(self, index: int, *, cropped: bool = True) -> str:
        full = self._doc[index].get_text("text") or ""
        if not cropped:
            return full
        top, bottom, left, right = self.crop.for_page(index)
        if not any((top, bottom, left, right)):
            return full
        rect, blocks = self.layout(index)
        if not rect.width or not rect.height:
            return full
        x_min = rect.x0 + left * rect.width
        x_max = rect.x1 - right * rect.width
        y_min = rect.y0 + top * rect.height
        y_max = rect.y1 - bottom * rect.height
        centered, overlapping = [], []
        for x0, y0, x1, y1, content, *_ in blocks:
            if not isinstance(content, str) or not content.strip():
                continue
            if x_min <= (x0 + x1) / 2 <= x_max and y_min <= (y0 + y1) / 2 <= y_max:
                centered.append(content.strip())
            elif x0 < x_max and x1 > x_min and y0 < y_max and y1 > y_min:
                overlapping.append(content.strip())
        # Retain the reader's over-crop safeguard for sparse pages.
        kept = "\n".join(centered or overlapping)
        return full if len(kept) < max(40, len(full) // 10) else kept


def parse_pdf(
    path: str,
    prefer: str = "pymupdf",
    page_limit: int | None = None,
    auto_header_footer: bool = False,
) -> list[Chapter]:
    """Return the selected page span as one chapter with a zero-based page range."""
    if prefer != "pymupdf":
        raise ValueError("Only 'pymupdf' is supported")
    with PdfDocument(path) as doc:
        end = min(len(doc), page_limit) if page_limit else len(doc)
        margins = doc.detect_margins(end) if auto_header_footer else None
        if margins:
            doc.crop.margins = margins
        text = basic_clean("\n\n".join(doc.text(i, cropped=bool(margins)) for i in range(end)))
        return [Chapter(title=doc.title, text=text, index=0, source_range=(0, end - 1))]
