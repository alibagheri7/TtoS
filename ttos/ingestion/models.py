from dataclasses import dataclass


@dataclass
class Chapter:
    """Extracted text and its location in the source document."""

    title: str
    text: str
    index: int
    source_range: tuple[int, int] | None = None  # e.g., (start_page, end_page) for PDFs
