"""Open and prepare a complete document before replacing a reader's active one."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .ingestion import Chapter, basic_clean, parse_docx, parse_epub
from .ingestion.epub_chunking import (
    BookChunkingOverrides,
    ChapterAnalysis,
    ChunkingConfig,
    analyze_book,
    build_chunk_segments,
    compute_file_hash,
)
from .ingestion.pdf_parser import Crop, PdfDocument
from .selection_manager import PageSelectionManager
from .settings import AppSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Section:
    title: str
    text: str  # A short excerpt for PDFs, which keep the original page on disk.

    @property
    def excerpt(self) -> str:
        return self.text.replace("\n", " ").strip()[:160] or "(blank)"


@dataclass
class EpubPlan:
    chapters: list[Chapter]
    analyses: list[ChapterAnalysis]
    config: ChunkingConfig
    overrides: BookChunkingOverrides
    skip: bool = False


ChooseChunks = Callable[[EpubPlan], EpubPlan | None]


@dataclass
class Document:
    path: Path
    format: Literal["PDF", "EPUB", "DOCX"]
    sections: list[Section]
    pdf: PdfDocument | None = None
    selection: PageSelectionManager = field(default_factory=PageSelectionManager, init=False)
    warning: str = ""
    epub_overrides: BookChunkingOverrides | None = None

    def __post_init__(self) -> None:
        if (self.format == "PDF") != (self.pdf is not None):
            raise ValueError("Only PDF documents must have an open PDF handle")
        if not self.sections:
            raise ValueError(f"No readable content in {self.format}")
        self.selection.set_total_pages(len(self.sections))

    @property
    def output_name(self) -> str:
        return f"{self.path.stem}.mp3"

    def remember(self, settings: AppSettings) -> None:
        key = str(self.path)
        settings.selections[key] = self.selection.get_all_parts_for_persistence()
        if self.pdf:
            settings.crops[key] = Crop(self.pdf.crop.margins, self.pdf.crop.per_page.copy())
        if self.epub_overrides:
            settings.remember_epub(self.epub_overrides)

    def gather_text(self, pages: Iterable[int]) -> str:
        """Read one-based selections in document order, applying each page's crop."""
        chunks = []
        for page in sorted(set(pages)):
            if 1 <= page <= len(self.sections):
                index = page - 1
                text = self.pdf.text(index) if self.pdf else self.sections[index].text
                if text.strip():
                    chunks.append(text.strip())
        return basic_clean("\n\n".join(chunks))

    def close(self) -> None:
        if self.pdf is not None:
            self.pdf.close()

    def __enter__(self) -> Document:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _load_epub(path: Path, settings: AppSettings, choose: ChooseChunks | None) -> Document | None:
    chapters = parse_epub(str(path))
    sections = [
        Section(ch.title or f"Chapter {ch.index + 1}", ch.text)
        for ch in chapters
        if ch.text.strip()
    ]
    document = Document(path, "EPUB", sections)
    file_hash = compute_file_hash(path)
    overrides = settings.epub_chunking.get(file_hash, BookChunkingOverrides(file_hash))
    if not choose and file_hash not in settings.epub_chunking:
        return document
    config = ChunkingConfig()
    config = config.with_reading_preferences(
        overrides.target_words_per_chunk or config.target_words_per_chunk,
        overrides.words_per_minute or config.words_per_minute,
    )
    try:
        analyses = analyze_book(chapters, config=config, overrides=overrides)
        if not analyses or len(analyses) != len(chapters):
            raise ValueError("Chunk analysis did not cover every chapter")
    except Exception as exc:
        logger.exception("Could not analyze chapters in %s", path)
        document.warning = f"Loaded original chapters. Chunk analysis failed: {exc}"
        return document
    proposed = EpubPlan(chapters, analyses, config, overrides)
    plan = choose(proposed) if choose else proposed
    if plan is None:
        return None
    if plan.skip:
        return document
    segments = build_chunk_segments(plan.analyses, plan.config)
    chunks = [
        Section(seg.title.strip() or f"Chunk {seg.chunk_index}", seg.text.strip())
        for seg in segments
        if seg.text.strip()
    ]
    if not chunks:
        logger.warning("No usable chunks for %s", path)
        document.warning = "No readable chunks. Loaded original chapters."
        return document
    return Document(path, "EPUB", chunks, epub_overrides=plan.overrides)


def _load_pdf(path: Path, settings: AppSettings) -> Document:
    pdf = PdfDocument(path)
    try:
        sections = []
        for i in range(len(pdf)):
            lines = pdf.text(i, cropped=False).strip().splitlines()
            excerpt = " ".join(lines[:5])[:160] or "(blank)"
            sections.append(Section(f"Page {i + 1}: {excerpt}", excerpt))
        document = Document(path, "PDF", sections, pdf=pdf)
        saved = settings.crops.get(str(path), Crop(settings.crop_global))
        pdf.crop = Crop(
            saved.margins, {i: m for i, m in saved.per_page.items() if 0 <= i < len(pdf)}
        )
        if settings.export.auto_hf:
            try:
                pdf.crop.margins = pdf.detect_margins() or saved.margins
            except Exception as exc:
                logger.exception("Could not detect margins in %s", path)
                document.warning = f"Loaded PDF. Automatic crop failed: {exc}"
        return document
    except Exception:
        pdf.close()
        raise


def open_document(
    path: Path | str,
    settings: AppSettings | None = None,
    *,
    choose_chunks: ChooseChunks | None = None,
) -> Document | None:
    """Without a chooser, use saved EPUB overrides or original chapters. None means cancel."""
    path = Path(path).resolve()
    settings = settings or AppSettings()
    document: Document | None
    match path.suffix.lower():
        case ".pdf":
            document = _load_pdf(path, settings)
        case ".docx":
            sections = []
            for i, text in enumerate(parse_docx(path), 1):
                excerpt = text.replace("\n", " ").strip()[:160]
                sections.append(Section(f"{i}- Page {i}: {excerpt}", text))
            document = Document(path, "DOCX", sections)
        case ".epub":
            document = _load_epub(path, settings, choose_chunks)
            if document is None:
                return None
        case _:
            raise ValueError(f"Unsupported file type: {path.suffix}")
    document.selection.load_parts_from_persistence(settings.selections.get(str(path), []))
    return document
