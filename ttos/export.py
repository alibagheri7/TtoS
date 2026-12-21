"""Prepare immutable export jobs so workers never need a window or an open document."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

from .documents import Document
from .synthesis import Progress, compatible_model, synthesize


def check_output_folder(folder: Path) -> None:
    """Probe with an exclusively created file, preserving any existing files."""
    with NamedTemporaryFile(dir=folder) as probe:
        probe.write(b"ok")


def _clean_text(text: str) -> str:
    return "".join(
        char
        for char in text
        if (ord(char) >= 32 or char in "\t\n\r")
        and not 0x7F <= ord(char) <= 0x9F
        and not 0xD800 <= ord(char) <= 0xDFFF
        and not 0xFDD0 <= ord(char) <= 0xFDEF
        and (ord(char) & 0xFFFF) not in (0xFFFE, 0xFFFF)
    )


@dataclass(frozen=True)
class ExportItem:
    part: int
    page: int | None
    pages: str
    text: str


def selected_items(doc: Document, per_page: bool = False) -> tuple[ExportItem, ...]:
    items = []
    for part, selection in sorted(doc.selection.get_parts().items()):
        pages = sorted(selection.pages)
        if not pages:
            continue
        for page in pages if per_page else [None]:
            text = _clean_text(doc.gather_text([page] if page else pages))
            if text.strip():
                label = f"p{page}" if page else doc.selection.pages_to_text(selection.pages)
                items.append(ExportItem(part, page, label, text))
    if not items:
        raise ValueError("Select at least one page containing readable text")
    return tuple(items)


def _stem(doc: Document, name: str) -> str:
    stem = Path(name.strip() or doc.output_name).stem
    return re.sub(r'[\\/:*?"<>|\s]+', " ", stem).strip(" .") or "output"


def _shorten(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _audio_path(folder: Path, stem: str, item: ExportItem) -> Path:
    middle = f" - Part {item.part} - "
    budget = 240 - len(str(folder / (middle + ".mp3")))
    if budget < 2:
        raise ValueError("Output folder path is too long")
    pages = _shorten(item.pages, max(1, budget - min(len(stem), max(1, budget // 2))))
    return folder / f"{_shorten(stem, budget - len(pages))}{middle}{pages}.mp3"


def _candidates(target: Path) -> Iterator[Path]:
    yield target
    for i in count(1):
        yield target.with_name(f"{target.stem} ({i}){target.suffix}")


def _write_unique(target: Path, data: bytes) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    for path in _candidates(target):
        try:
            stream = path.open("xb")
        except FileExistsError:
            continue
        try:
            with stream:
                stream.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path
    raise RuntimeError("Cannot allocate output filename")


@dataclass(frozen=True)
class AudioJob:
    path: Path
    item: ExportItem


@dataclass(frozen=True)
class AudioExport:
    model: str
    device: str
    jobs: tuple[AudioJob, ...]

    def run(self, progress: Progress | None = None) -> list[Path]:
        total = sum(len(job.item.text) for job in self.jobs)
        saved = []
        offset = 0
        for job in self.jobs:
            item = job.item

            item_size = len(item.text)

            def report(done: int, length: int, start=offset, size=item_size) -> None:
                if progress:
                    progress(start + int(size * done / max(1, length)), total)

            try:
                data = synthesize(item.text, self.model, self.device, report)
                if not data:
                    raise ValueError("No MP3 audio was generated")
                saved.append(_write_unique(job.path, data))
            except Exception as exc:
                where = f"Part {item.part}" + (f", page {item.page}" if item.page else "")
                raise RuntimeError(f"{where} failed ({job.path}): {exc}") from exc
            offset += item_size
            if progress:
                progress(offset, total)
        return saved


def prepare_audio(
    doc: Document,
    folder: Path,
    model: str,
    *,
    name: str = "",
    per_page: bool = False,
    device: str = "CPU",
) -> AudioExport:
    items = selected_items(doc, per_page)
    sample = " ".join(item.text for item in items)[:20000]
    model = compatible_model(sample, model)
    stem = _stem(doc, name)
    folder.mkdir(parents=True, exist_ok=True)
    check_output_folder(folder)
    return AudioExport(
        model, device, tuple(AudioJob(_audio_path(folder, stem, item), item) for item in items)
    )


def export_text_pdf(doc: Document, folder: Path, name: str = "") -> Path:
    """Export one review PDF with a heading and page break for each selected part."""
    from io import BytesIO

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    items = selected_items(doc)
    styles = getSampleStyleSheet()
    story = []
    for i, item in enumerate(items):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(f"Part {item.part}", styles["Heading2"]))
        for para in item.text.split("\n\n"):
            story.append(Paragraph(escape(para).replace("\n", "<br/>"), styles["BodyText"]))
            story.append(Spacer(1, 0.3 * cm))
    buffer = BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    ).build(story)
    return _write_unique(folder / f"{_stem(doc, name)} - Text.pdf", buffer.getvalue())
