from dataclasses import dataclass
from typing import Optional


@dataclass
class Chapter:
    title: str
    text: str
    index: int
    source_range: Optional[tuple] = None  # e.g., (start_page, end_page) for PDFs

