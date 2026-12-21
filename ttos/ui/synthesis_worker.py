"""Qt adapter for one self-contained audio export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ttos.export import AudioExport


class SynthesisWorker(QThread):
    progress = Signal(int)

    def __init__(self, export: AudioExport, parent=None) -> None:
        super().__init__(parent)
        self.export = export
        self.saved: list[Path] = []
        self.error: Exception | None = None

    def run(self) -> None:
        try:
            self.saved = self.export.run(self._progress)
        except Exception as exc:
            # Forward the original exception and traceback to the UI error handler.
            self.error = exc

    def _progress(self, done: int, total: int) -> None:
        self.progress.emit(int(100 * done / max(1, total)))
