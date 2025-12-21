from __future__ import annotations
from typing import Optional
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QWidget,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QComboBox,
    QDialogButtonBox,
)


class CpuSettingsDialog(QDialog):
    def __init__(self, parent=None, total_threads: int = 4, current: Optional[dict] = None):
        super().__init__(parent)
        self.setWindowTitle("CPU Usage")
        self.setModal(True)
        self.resize(380, 160)

        self._total_threads = max(1, int(total_threads))
        cur_threads = min(
            self._total_threads,
            max(1, int((current or {}).get("max_threads", self._total_threads))),
        )
        cur_pri = (current or {}).get("priority", "Normal")

        root = QVBoxLayout(self)

        row1 = QWidget(self)
        row1_l = QHBoxLayout(row1)
        row1_l.setContentsMargins(0, 0, 0, 0)
        row1_l.addWidget(QLabel("Max CPU threads:"))
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, self._total_threads)
        self.threads_spin.setValue(cur_threads)
        row1_l.addWidget(self.threads_spin)
        row1_l.addWidget(QLabel(f"/ {self._total_threads}"))
        root.addWidget(row1)

        row2 = QWidget(self)
        row2_l = QHBoxLayout(row2)
        row2_l.setContentsMargins(0, 0, 0, 0)
        row2_l.addWidget(QLabel("Process priority:"))
        self.priority_combo = QComboBox()
        self.priority_combo.addItems(["Low", "Below Normal", "Normal"])
        try:
            idx = ["Low", "Below Normal", "Normal"].index(cur_pri)
        except ValueError:
            idx = 2
        self.priority_combo.setCurrentIndex(idx)
        row2_l.addWidget(self.priority_combo)
        root.addWidget(row2)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def get_values(self) -> dict:
        return {
            "max_threads": int(self.threads_spin.value()),
            "priority": str(self.priority_combo.currentText()),
        }

