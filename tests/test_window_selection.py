"""Check that changing parts commits the page range without pressing Enter."""

import pymupdf
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from ttos.settings import SettingsStore
from ttos.ui.app import MainWindow


def test_typing_and_part_switch(qt_app, tmp_path, monkeypatch) -> None:
    path = tmp_path / "sample.pdf"
    with pymupdf.open() as document:
        for _ in range(21):
            document.new_page()
        document.save(path)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(path), ""))
    window = MainWindow(SettingsStore(tmp_path / "settings.json"))
    try:
        assert window.windowTitle() == "TtoS"
        window.open_document()
        QTest.keyClicks(window.ranges_input, "10-12,15")
        window.part_add_btn.click()
        first = window.selection_manager.get_parts()[1]
        assert first.pages == {10, 11, 12, 15}
        assert first.raw_text == "10-12,15"

        QTest.keyClicks(window.ranges_input, "20-21")
        window.part_combo.setCurrentIndex(0)
        assert window.selection_manager.get_current_part_num() == 1
        assert window.ranges_input.text() == "10-12,15"
        assert window.selection_manager.get_parts()[2].pages == {20, 21}

        window.part_combo.setCurrentIndex(1)
        assert window.selection_manager.get_current_part_num() == 2
        assert window.ranges_input.text() == "20-21"
    finally:
        window.close()
        window.deleteLater()
