# Stage 01 – Ingestion (EPUB/PDF, no OCR)

Purpose
- Load EPUB and PDF and return a clean text representation per logical unit (chapter or document).
- No OCR in this stage (scanned PDFs are out-of-scope for now).

Key choices
- EPUB: EbookLib (+ BeautifulSoup) – parse spine/TOC, clean HTML to text.
- PDF: PyMuPDF (fitz) primary – fast, page text and outline; fallback later to pdfminer if needed.

Deliverables
- parse_epub(path) → list[Chapter]
- parse_pdf(path, prefer="pymupdf") → list[Chapter]
- Basic text cleaners (ligatures, de-hyphenation, whitespace)

Notes
- Imports of heavy libs are inside functions; modules import even if deps not installed.
- Chapter detection for PDFs via outline will be added later; for now, at least a single Chapter.
- OCR, advanced header/footer removal, and footnotes come in a later stage.
