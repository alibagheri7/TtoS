import os

import pytest
from PySide6.QtWidgets import QApplication

from ttos.ingestion.epub_chunking import (
    BookChunkingOverrides,
    ChunkingConfig,
    analyze_book,
)
from ttos.ingestion.models import Chapter
from ttos.ui.epub_chunk_dialog import EpubChunkDialog, _ChapterTableModel


@pytest.fixture(scope="session")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _make_chapter(text: str, idx: int, title: str | None = None) -> Chapter:
    return Chapter(title=title or f"Chapter {idx+1}", text=text, index=idx)


def test_dialog_applies_manual_override(qt_app):
    sentences = ["Sentence one." , "Sentence two." , "Sentence three." , "Sentence four." ]
    chapters = [_make_chapter(" ".join(sentences), idx=0)]
    cfg = ChunkingConfig(target_words_per_chunk=60)
    analyses = analyze_book(chapters, config=cfg)
    overrides = BookChunkingOverrides(file_hash="hash", chapter_overrides={0: 2})

    dialog = EpubChunkDialog(
        chapters=chapters,
        analyses=analyses,
        config=cfg,
        overrides=overrides,
        file_hash="hash",
    )

    try:
        summary_text = dialog._summary_label.text()
        assert "1 chapters" in summary_text
        assert "2 chunks" in summary_text

        model = dialog._table_model
        override_item = model.item(0, _ChapterTableModel.COL_TARGET_CHUNKS)
        override_item.setText("3")
        dialog._on_item_changed(override_item)

        results = dialog.results()
        assert results["overrides"].chapter_overrides[0] == 3
        assert "3 chunks" in dialog._summary_label.text()
    finally:
        dialog.done(0)
        dialog.deleteLater()


def test_dialog_skip_sets_flag(qt_app):
    sentences = ["Short sentence one." , "Short sentence two." ]
    chapters = [_make_chapter(" ".join(sentences), idx=0)]
    cfg = ChunkingConfig(target_words_per_chunk=40)
    analyses = analyze_book(chapters, config=cfg)

    dialog = EpubChunkDialog(
        chapters=chapters,
        analyses=analyses,
        config=cfg,
        overrides=None,
        file_hash="hash",
    )

    try:
        dialog._on_skip()
        results = dialog.results()
        assert results["skip"] is True
    finally:
        dialog.done(0)
        dialog.deleteLater()

