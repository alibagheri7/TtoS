from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ttos.settings import PRIORITIES, THREADS, CPUSettings


class CpuSettingsDialog(QDialog):
    def __init__(self, parent=None, current: CPUSettings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("CPU Usage")
        self.setModal(True)
        self.resize(380, 160)

        current = current or CPUSettings()

        root = QVBoxLayout(self)

        row1 = QWidget(self)
        row1_l = QHBoxLayout(row1)
        row1_l.setContentsMargins(0, 0, 0, 0)
        row1_l.addWidget(QLabel("Max CPU threads:"))
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, THREADS)
        self.threads_spin.setValue(current.max_threads)
        row1_l.addWidget(self.threads_spin)
        row1_l.addWidget(QLabel(f"/ {THREADS}"))
        root.addWidget(row1)

        row2 = QWidget(self)
        row2_l = QHBoxLayout(row2)
        row2_l.setContentsMargins(0, 0, 0, 0)
        row2_l.addWidget(QLabel("Process priority:"))
        self.priority_combo = QComboBox()
        self.priority_combo.addItems(PRIORITIES)
        self.priority_combo.setCurrentText(current.priority)
        row2_l.addWidget(self.priority_combo)
        root.addWidget(row2)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def get_values(self) -> CPUSettings:
        return CPUSettings(self.threads_spin.value(), self.priority_combo.currentText())
