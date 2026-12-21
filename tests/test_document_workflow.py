"""Exercise format-specific ingestion and the shared workflow without a window."""

import subprocess
import sys
from dataclasses import replace

import docx
import pymupdf
import pytest
from ebooklib import epub

from ttos import export
from ttos.documents import open_document
from ttos.ingestion import parse_pdf
from ttos.settings import AppSettings, SettingsStore
from ttos.synthesis import KOKORO, PIPER


@pytest.fixture
def pdf_path(tmp_path):
    path = tmp_path / "paper.pdf"
    with pymupdf.open() as pdf:
        for number in (1, 2, 3):
            page = pdf.new_page()
            page.insert_text((75, 24), "Repeated header")
            page.insert_text(
                (75, 275),
                f"Page {number} contains enough body text to keep after trimming the margins.",
            )
            page.insert_text((75, 820), "Repeated footer")
        pdf.save(path)
    return path


@pytest.fixture
def word_path(tmp_path):
    path = tmp_path / "notes.docx"
    word = docx.Document()
    word.add_paragraph("First section & <text>. " * 50)
    word.add_paragraph("Second section. " * 60)
    word.save(path)
    return path


@pytest.fixture
def book_path(tmp_path):
    path = tmp_path / "novel.epub"
    book = epub.EpubBook()
    book.set_identifier("novel")
    book.set_title("Novel")
    book.set_language("en")
    intro = epub.EpubHtml(title="Opening", file_name="intro.xhtml")
    intro.content = "<p>First sentence. Second sentence. Third sentence. Last sentence.</p>"
    book.add_item(intro)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.toc = [epub.Link("intro.xhtml", "Opening", "intro")]
    book.spine = [intro]
    epub.write_epub(str(path), book)
    return path


def test_headless_pipeline_never_imports_qt(pdf_path, tmp_path):
    script = """
import sys
from pathlib import Path
from ttos.documents import open_document
from ttos.export import export_text_pdf, prepare_audio
from ttos.synthesis import KOKORO

with open_document(sys.argv[1]) as doc:
    assert doc.pdf.render(0).width > 0
    doc.selection.select_all()
    assert len(prepare_audio(doc, Path(sys.argv[2]), KOKORO).jobs) == 1
    assert export_text_pdf(doc, Path(sys.argv[2])).is_file()
assert not any(name.startswith(('PySide6','ttos.ui')) for name in sys.modules)
"""
    subprocess.run([sys.executable, "-c", script, str(pdf_path), str(tmp_path)], check=True)


def test_shared_selection_round_trip(pdf_path, word_path, book_path, tmp_path):
    store = SettingsStore(tmp_path / "prefs.json")
    settings = store.load()
    for path, count in ((pdf_path, 3), (word_path, 2), (book_path, 1)):
        with open_document(path, settings) as doc:
            assert doc.format == path.suffix[1:].upper()
            assert len(doc.sections) == count
            assert doc.output_name == f"{path.stem}.mp3"
            assert doc.selection.get_current_pages() == set()
            doc.selection.toggle_page(count)
            doc.remember(settings)
    store.save(settings)
    for path, page in ((pdf_path, 3), (word_path, 2), (book_path, 1)):
        with open_document(path, store.load()) as doc:
            assert doc.selection.get_current_pages() == {page}
            assert doc.gather_text([page])


def test_pdf_cropping_is_shared_with_parser(pdf_path):
    settings = AppSettings()
    settings.export.auto_hf = True
    with open_document(pdf_path, settings) as doc:
        assert "Repeated header" in doc.pdf.text(0, cropped=False)
        assert "Repeated header" not in doc.gather_text([1])
        assert (
            doc.gather_text([1, 2, 3]) == parse_pdf(str(pdf_path), auto_header_footer=True)[0].text
        )
        doc.pdf.crop.per_page[1] = (0, 0, 0, 0)
        assert "Repeated header" in doc.gather_text([2])
        assert "Repeated footer" not in doc.gather_text([1])


def test_epub_chunk_choice_and_persistence(book_path, tmp_path):
    settings = AppSettings()
    assert open_document(book_path, settings, choose_chunks=lambda _: None) is None
    with open_document(book_path, settings, choose_chunks=lambda p: replace(p, skip=True)) as doc:
        assert doc.sections[0].title == "Opening"
        assert not doc.epub_overrides

    def split(plan):
        plan.overrides.chapter_overrides[0] = 2
        plan.analyses[0].override_chunk_count = 2
        return plan

    with open_document(book_path, settings, choose_chunks=split) as doc:
        assert len(doc.sections) == 2
        doc.remember(settings)
    store = SettingsStore(tmp_path / "app.json")
    store.save(settings)
    with open_document(book_path, store.load()) as restored:
        assert len(restored.sections) == 2
        assert "First sentence" in restored.sections[0].text
        assert "Last sentence" in restored.sections[1].text


def test_review_pdf_uses_parts_and_preserves_existing_files(word_path, tmp_path):
    with open_document(word_path) as doc:
        doc.selection.toggle_page(2)
        doc.selection.add_part()
        doc.selection.toggle_page(1)
        target = tmp_path / "notes - Text.pdf"
        target.write_bytes(b"existing")
        saved = export.export_text_pdf(doc, tmp_path)
        assert target.read_bytes() == b"existing"
        assert saved.name == "notes - Text (1).pdf"
    text = parse_pdf(str(saved))[0].text
    assert text.index("Part 1") < text.index("Second section") < text.index("Part 2")
    assert "First section & <text>" in text


def test_audio_jobs_survive_document_close_and_selection_changes(pdf_path, tmp_path, monkeypatch):
    with open_document(pdf_path) as doc:
        doc.selection.update_selection_from_text(1, "1,3")
        batch = export.prepare_audio(doc, tmp_path, PIPER, per_page=True)
        assert batch.model == KOKORO
        combined = export.prepare_audio(doc, tmp_path, KOKORO)
        assert combined.jobs[0].path.name == "paper - Part 1 - 1,3.mp3"
        doc.selection.clear_all()
    progress = []

    def record(text, model, device, callback):
        callback(1, 2)
        return text.encode()

    monkeypatch.setattr(export, "synthesize", record)
    paths = batch.run(lambda done, total: progress.append(done / total))
    assert [p.name for p in paths] == ["paper - Part 1 - p1.mp3", "paper - Part 1 - p3.mp3"]
    assert b"Page 3" in paths[1].read_bytes()
    assert progress == sorted(progress)
    assert progress[-1] == 1

    def fail(*args):
        raise OSError("missing voice")

    monkeypatch.setattr(export, "synthesize", fail)
    with pytest.raises(RuntimeError, match="Part 1, page 1.*missing voice") as info:
        batch.run()
    assert isinstance(info.value.__cause__, OSError)


def test_switch_after_canceled_epub_keeps_pdf(
    qt_app, pdf_path, book_path, word_path, tmp_path, monkeypatch
):
    from ttos.ui.app import MainWindow
    from ttos.ui.dialogs import EpubChunkDialog

    window = MainWindow(SettingsStore(tmp_path / "prefs.json"))
    try:
        window.load_document(pdf_path)
        original = window.document
        window._select_all(True)
        monkeypatch.setattr(
            EpubChunkDialog, "exec", lambda self: EpubChunkDialog.DialogCode.Rejected
        )
        window.load_document(book_path)
        assert "cancel" in window.statusBar().currentMessage().lower()
        assert window.document is original
        assert "Page 2" in original.gather_text([2])
        window.load_document(word_path)
        assert window.document.format == "DOCX"
        assert window.selection_label.text() == "0 pages selected"
        assert "First section" in window.preview_label.text()
        assert window.output_name_edit.text() == "notes.mp3"
        assert window.range_to.maximum() == 2
        monkeypatch.setattr(
            EpubChunkDialog, "exec", lambda self: EpubChunkDialog.DialogCode.Accepted
        )
        window.load_document(book_path)
        assert window.document.format == "EPUB"
        assert "First sentence" in window.preview_label.text()
    finally:
        window.close()
        window.deleteLater()


def test_worker_forwards_traceback_and_restores_controls(qt_app, pdf_path, tmp_path, monkeypatch):
    from functools import partial

    from PySide6.QtWidgets import QMessageBox

    from ttos.ui import app

    def fail(*args):
        raise RuntimeError("voice unavailable")

    errors = []
    monkeypatch.setattr(export, "synthesize", fail)
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: errors.append(text))
    monkeypatch.setattr(app, "log_error_to_file", partial(app.log_error_to_file, app_root=tmp_path))
    reader = app.MainWindow(SettingsStore(tmp_path / "prefs.json"))
    try:
        reader.load_document(pdf_path)
        reader._select_all(True)
        reader.generate_btn.click()
        assert not reader.generate_btn.isEnabled()
        assert reader._worker.wait(5000)
        qt_app.processEvents()
        assert reader.generate_btn.isEnabled()
        assert "voice unavailable" in errors[0]
        diagnostic = next(tmp_path.glob("TtoS_error_*.log")).read_text(encoding="utf-8")
        assert "Part 1" in diagnostic and "voice unavailable" in diagnostic
        assert "test_document_workflow.py" in diagnostic
    finally:
        reader.close()
        reader.deleteLater()


def test_manual_output_folder_and_reset(qt_app, word_path, pdf_path, tmp_path):
    from ttos.ui.app import MainWindow

    store = SettingsStore(tmp_path / "prefs.json")
    folder = tmp_path / "audio"
    folder.mkdir()
    prefs = store.load()
    prefs.export.set_folder(str(folder))
    store.save(prefs)
    reader = MainWindow(store)
    try:
        reader.load_document(word_path)
        assert reader.output_dir_edit.text() == str(folder)
        reader.output_dir_edit.clear()
        reader.output_dir_edit.editingFinished.emit()
        assert not store.load().export.use_manual_output_dir
        reader.load_document(pdf_path)
        assert reader.output_dir_edit.text() == str(pdf_path.parent)
    finally:
        reader.close()
        reader.deleteLater()
