"""Split Word paragraphs into selectable pseudo-pages."""

from pathlib import Path


def parse_docx(path: Path | str) -> list[str]:
    try:
        from docx import Document
    except ImportError as exc:
        raise ImportError("DOCX support requires python-docx and lxml") from exc

    paragraphs = (p.text.strip() for p in Document(str(path)).paragraphs)
    text = "\n\n".join(p for p in paragraphs if p)
    pages = []
    start = 0
    while start < len(text):
        end = start + 1800
        if end < len(text):
            boundary = text.rfind("\n\n", start, end)
            if boundary >= start + 400:
                end = boundary
        pages.append(text[start:end])
        start = end
    return pages
