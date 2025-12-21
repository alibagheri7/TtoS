from __future__ import annotations
import os
import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
from PySide6.QtCore import Qt

# Ensure project root is importable so `scripts` package can be found
THIS_FILE = Path(__file__).resolve()
PROJECT_ROOT = THIS_FILE.parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ttos.ui.app import MainWindow  # noqa: E402


class FakeDoc:
    def __init__(self, n):
        self._n = n
    def __len__(self):
        return self._n


def populate_pages(win: MainWindow, n=30):
    # Populate pages_list with dummy items and set a fake doc so apply works
    win._doc = FakeDoc(n)
    win.pages_list.clear()
    for i in range(n):
        from PySide6.QtWidgets import QListWidgetItem
        item = QListWidgetItem(f"Page {i+1}")
        item.setData(Qt.UserRole, i)
        win.pages_list.addItem(item)
    # update range bounds
    win.range_from.setMaximum(n)
    win.range_to.setMaximum(n)


def test_typing_and_part_switch(app: QApplication):
    win = MainWindow()
    populate_pages(win, 40)

    # Part 1: type without pressing Enter; then add a Part (should commit)
    win.ranges_input.setText("10-12,15")
    try:
        win.ranges_input.setModified(True)
    except Exception:
        pass
    win._on_add_part()  # switch to Part 2
    parts = win.selection_manager.get_parts()
    assert 1 in parts
    ps1 = parts[1]
    assert hasattr(ps1, 'pages') and ps1.pages == {10,11,12,15}, f"Part1 mismatch: {ps1}"
    assert (
        hasattr(ps1, 'raw_text') and ps1.raw_text.replace(' ', '') in {"10-12,15", "10-12,15,"}
    ), f"Part1 raw mismatch: {ps1.raw_text!r}"

    # Part 2: type pages then switch to Part 1
    win.ranges_input.setText("20-21")
    try:
        win.ranges_input.setModified(True)
    except Exception:
        pass
    # simulate combo switch to Part 1
    win.part_combo.setCurrentIndex(0)
    assert win.selection_manager.get_current_part_num() == 1

    # Check Part 2 saved
    parts = win.selection_manager.get_parts()
    ps2 = parts[2]
    assert ps2.pages == {20,21}, f"Part2 mismatch: {ps2}"

    # Switch back to Part 2 and verify ranges_input shows 20-21
    win.part_combo.setCurrentIndex(1)
    assert win.selection_manager.get_current_part_num() == 2
    assert win.selection_manager.get_parts()[2].pages == {20,21}
    # After UI update, ranges_input should reflect selection
    text = win.ranges_input.text().replace(" ", "")
    assert text == "20-21", f"ranges_input not updated: {text}"

    print("OK: typing commit + part switch persistence works")


if __name__ == "__main__":
    import sys
    # Use offscreen to avoid GUI requirements in CI/headless
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(sys.argv)
    try:
        # Set a generic sans-serif font to avoid missing Times New Roman warnings in headless
        app.setFont(QFont("DejaVu Sans"))
    except Exception:
        pass
    test_typing_and_part_switch(app)

