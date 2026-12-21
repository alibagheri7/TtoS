"""Exercise the reader's controls and disk state together, using small real PDFs."""

import json
from functools import partial
from unittest.mock import Mock

import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from ttos.export import check_output_folder
from ttos.settings import SettingsStore
from ttos.ui import app


@pytest.fixture
def settings_path(tmp_path):
    return tmp_path / "app_settings.json"


@pytest.fixture
def window(qt_app, settings_path):
    reader = app.MainWindow(SettingsStore(settings_path))
    yield reader
    reader.close()
    reader.deleteLater()
    qt_app.processEvents()


def make_pdf(path):
    with pymupdf.open() as doc:
        for i in range(3):
            page = doc.new_page(width=300, height=500)
            page.insert_text((30, 16), "Repeated heading")
            page.insert_text((30, 150), f"{path.stem} content {i + 1}")
            page.insert_text((30, 480), "Repeated footer")
        doc.save(path)
    return path


def saved_parts(settings_path, pdf):
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    return data["selections"][str(pdf.resolve())]["parts"]


def test_selection_controls_sync_highlights_count_and_disk(window, tmp_path, settings_path):
    pdf = make_pdf(tmp_path / "book.pdf")
    window.load_document(pdf)
    buttons = {button.text(): button for button in window.findChildren(QPushButton)}

    def check(text, pages):
        assert window.ranges_input.text() == text
        assert window.selection_label.text() == f"{len(pages)} pages selected"
        assert [
            i + 1 for i in range(3) if window.pages_list.item(i).background().style() != Qt.NoBrush
        ] == pages
        assert saved_parts(settings_path, pdf) == [{"raw_text": text, "pages": pages}]

    buttons["Select All"].click()
    check("1-3", [1, 2, 3])
    window.pages_list.itemDoubleClicked.emit(window.pages_list.item(1))
    check("1,3", [1, 3])
    buttons["Clear Selection"].click()
    check("", [])
    window.range_from.setValue(2)
    window.range_to.setValue(3)
    buttons["Select Pages"].click()
    check("2-3", [2, 3])


def test_typing_updates_immediately_and_saves_once(window, tmp_path, settings_path, monkeypatch):
    pdf = make_pdf(tmp_path / "book.pdf")
    window.load_document(pdf)
    save = Mock(wraps=window._save_settings)
    monkeypatch.setattr(window, "_save_settings", save)
    QTest.keyClicks(window.ranges_input, "1-2,3")
    assert window.selection_label.text() == "3 pages selected"
    save.assert_not_called()
    QTest.qWait(550)
    assert saved_parts(settings_path, pdf)[0]["pages"] == [1, 2, 3]
    QTest.keyClick(window.ranges_input, Qt.Key_Return)
    save.assert_called_once()


def test_switch_and_close_flush_typing_to_correct_file(window, tmp_path, settings_path):
    a = make_pdf(tmp_path / "first.pdf")
    b = make_pdf(tmp_path / "second.pdf")
    window.load_document(a)
    QTest.keyClicks(window.ranges_input, "1,3")
    window.load_document(b)
    assert window.ranges_input.text() == ""
    assert window.pages_list.item(0).background().style() == Qt.NoBrush
    QTest.keyClicks(window.ranges_input, "2")
    window.load_document(a)
    assert window.ranges_input.text() == "1,3"
    assert window.pages_list.item(0).background().style() != Qt.NoBrush
    QTest.keyClicks(window.ranges_input, ",2")
    window.close()
    assert saved_parts(settings_path, a)[0]["pages"] == [1, 2, 3]
    assert saved_parts(settings_path, b)[0]["pages"] == [2]


def test_part_switch_commits_pending_text_and_restores_highlights(window, tmp_path, settings_path):
    pdf = make_pdf(tmp_path / "parts.pdf")
    window.load_document(pdf)
    QTest.keyClicks(window.ranges_input, "1")
    window.part_add_btn.click()
    QTest.keyClicks(window.ranges_input, "2-3")
    window.part_combo.setCurrentIndex(0)
    assert window.ranges_input.text() == "1"
    assert window.pages_list.item(0).background().style() != Qt.NoBrush
    assert window.pages_list.item(1).background().style() == Qt.NoBrush
    assert saved_parts(settings_path, pdf) == [
        {"raw_text": "1", "pages": [1]},
        {"raw_text": "2-3", "pages": [2, 3]},
    ]


def test_crops_are_document_specific_even_without_saved_selections(qt_app, settings_path, tmp_path):
    a = make_pdf(tmp_path / "first.pdf")
    b = make_pdf(tmp_path / "second.pdf")
    margins = (0.1, 0.12, 0.04, 0.03)
    settings_path.write_text(
        json.dumps(
            {
                "crop_global": margins,
                "crop": {str(a.resolve()): {"per_page": {"0": [0.02, 0.03]}}},
            }
        ),
        encoding="utf-8",
    )
    reader = app.MainWindow(SettingsStore(settings_path))
    try:
        reader.crop_scope_combo.setCurrentIndex(1)
        reader.load_document(a)
        assert reader.preview_label.get_crop_percents() == (0.02, 0.03, 0.0, 0.0)
        reader.load_document(b)
        assert reader.preview_label.get_crop_percents() == margins
        reader.preview_label.cropChanged.emit(0.11, 0.07, 0.03, 0.02, 0)
        reader.load_document(a)
        assert reader.preview_label.get_crop_percents() == (0.02, 0.03, 0.0, 0.0)
        reader.load_document(b)
        assert reader.preview_label.get_crop_percents() == (0.11, 0.07, 0.03, 0.02)
    finally:
        reader.close()


def test_saved_auto_detection_applies_when_opening_each_pdf(qt_app, settings_path, tmp_path):
    settings_path.write_text(
        json.dumps(
            {
                "export": {"auto_hf": True},
                "crop_global": [0.08, 0.09],
            }
        ),
        encoding="utf-8",
    )
    reader = app.MainWindow(SettingsStore(settings_path))
    try:
        assert reader.preview_label.get_crop_percents() == (0.08, 0.09, 0.0, 0.0)
        for name in ("one.pdf", "two.pdf"):
            reader.load_document(make_pdf(tmp_path / name))
            top, bottom, *_ = reader.preview_label.get_crop_percents()
            assert 0 < top < 0.06
            assert 0 < bottom < 0.08
    finally:
        reader.close()


@pytest.mark.parametrize("failure", ["broken.pdf", "later.pdf", "broken.docx", "broken.epub"])
def test_failed_import_keeps_selection_and_working_preview(
    window, tmp_path, monkeypatch, settings_path, failure
):
    book = make_pdf(tmp_path / "readable.pdf")
    window.load_document(book)
    QTest.keyClicks(window.ranges_input, "1")
    old_preview = window.preview_label.pixmap().cacheKey()
    broken = tmp_path / failure
    if failure == "later.pdf":
        make_pdf(broken)
        original = pymupdf.Page.get_text

        def read_page(page, *args, **kwargs):
            if page.number == 1 and page.parent.name == str(broken):
                raise OSError("Could not read the second page")
            return original(page, *args, **kwargs)

        monkeypatch.setattr(pymupdf.Page, "get_text", read_page)
    else:
        broken.write_bytes(b"bad input")
    monkeypatch.setattr(app, "log_error_to_file", partial(app.log_error_to_file, app_root=tmp_path))
    window.load_document(broken)
    assert window.ranges_input.text() == "1"
    assert window.output_name_edit.text() == "readable.mp3"
    assert window.preview_label.pixmap().cacheKey() == old_preview
    window.pages_list.itemDoubleClicked.emit(window.pages_list.item(2))
    assert window.preview_label.pixmap().cacheKey() != old_preview
    assert saved_parts(settings_path, book)[0]["pages"] == [1, 3]
    log = next(tmp_path.glob("TtoS_error_*.log")).read_text(encoding="utf-8")
    assert failure in log
    assert "Traceback (most recent call last)" in log
    if failure == "later.pdf":
        assert "Could not read the second page" in log


def test_output_folder_probe_preserves_existing_files(tmp_path):
    sentinel = tmp_path / ".__write_test__.tmp"
    sentinel.write_bytes(b"important")
    check_output_folder(tmp_path)
    assert sentinel.read_bytes() == b"important"
    assert list(tmp_path.iterdir()) == [sentinel]
    with pytest.raises(OSError):
        check_output_folder(tmp_path / "missing")


def test_four_global_margins_survive_restart(window, tmp_path, settings_path):
    window.load_document(make_pdf(tmp_path / "book.pdf"))
    margins = (0.02, 0.04, 0.06, 0.08)
    window.preview_label.cropChanged.emit(*margins, 0)
    window.close()
    reader = app.MainWindow(SettingsStore(settings_path))
    try:
        reader.load_document(make_pdf(tmp_path / "new.pdf"))
        assert reader.preview_label.get_crop_percents() == margins
    finally:
        reader.close()


def test_wheel_scrolls_and_ctrl_wheel_zooms(window, qt_app, tmp_path):
    window.show()
    qt_app.processEvents()
    window.load_document(make_pdf(tmp_path / "book.pdf"))
    scroll = window.preview_scroll

    def wheel(delta, modifiers=Qt.NoModifier):
        event = QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(),
            QPoint(0, delta),
            Qt.NoButton,
            modifiers,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(scroll.viewport(), event)
        qt_app.processEvents()

    width = window.preview_label.pixmap().width()
    wheel(120, Qt.ControlModifier)
    enlarged = window.preview_label.pixmap().width()
    assert enlarged > width
    wheel(-120)
    assert window.preview_label.pixmap().width() == enlarged
    assert scroll.verticalScrollBar().value() > 0
    wheel(-120, Qt.ControlModifier)
    assert window.preview_label.pixmap().width() < enlarged
