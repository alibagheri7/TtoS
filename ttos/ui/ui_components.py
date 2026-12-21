from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ttos.settings import DEVICES
from ttos.synthesis import MODELS

from .crop_overlay import CropOverlayLabel

if TYPE_CHECKING:
    from .app import MainWindow


class ReaderView(QMainWindow):
    """Own the controls shared by the layout builder and window handlers."""

    def __init__(self) -> None:
        super().__init__()
        self.pages_list = QListWidget()
        self.selection_label = QLabel("0 pages selected")
        self.range_from = QSpinBox()
        self.range_to = QSpinBox()
        self.ranges_input = QLineEdit()
        self.preview_label = CropOverlayLabel()
        self.preview_scroll = QScrollArea()
        self.zoom_out_btn = QPushButton("-")
        self.zoom_in_btn = QPushButton("+")
        self.zoom_fit_btn = QPushButton("Fit")
        self.zoom_label = QLabel("100%")
        self.crop_scope_combo = QComboBox()
        self.crop_reset_btn = QPushButton("Reset")
        self.crop_value_label = QLabel()
        self.model_combo = QComboBox()
        self.compute_combo = QComboBox()
        self.part_combo = QComboBox()
        self.part_add_btn = QPushButton("Add")
        self.part_remove_btn = QPushButton("Remove")
        self.output_dir_edit = QLineEdit()
        self.output_name_edit = QLineEdit()
        self.per_page_check = QCheckBox("One file per page")
        self.auto_hf_check = QCheckBox("Auto header/footer")
        self.generate_btn = QPushButton("Synthesize to MP3")
        self.export_text_btn = QPushButton("Export Text PDF")
        self.synth_status = QLabel("")
        self.synth_total_progress = QProgressBar()
        self.synth_part_progress = QProgressBar()


def setup_ui(main_window: MainWindow) -> None:
    """Build the reader controls and connect them to the window's handlers."""
    # Left: pages list and controls
    main_window.pages_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
    main_window.pages_list.itemClicked.connect(main_window._on_item_clicked)
    main_window.pages_list.itemDoubleClicked.connect(main_window._on_item_double_clicked)

    # From/To additive range row
    range_row = QWidget()
    range_layout = QHBoxLayout(range_row)
    range_layout.setContentsMargins(0, 0, 0, 0)
    main_window.range_from.setMinimum(1)
    main_window.range_to.setMinimum(1)
    range_add_btn = QPushButton("Select Pages")
    range_add_btn.clicked.connect(main_window._add_range_from_to)
    range_layout.addWidget(QLabel("From"))
    range_layout.addWidget(main_window.range_from)
    range_layout.addWidget(QLabel("To"))
    range_layout.addWidget(main_window.range_to)
    range_layout.addWidget(range_add_btn)

    # Selected pages box (type to edit)
    pages_row = QWidget()
    pages_layout = QHBoxLayout(pages_row)
    pages_layout.setContentsMargins(0, 0, 0, 0)
    main_window.ranges_input.setPlaceholderText("e.g., 10-14,16-18,21")
    main_window.ranges_input.textChanged.connect(main_window._on_ranges_edited)
    pages_layout.addWidget(QLabel("Pages"))
    pages_layout.addWidget(main_window.ranges_input)

    select_all_btn = QPushButton("Select All")
    select_none_btn = QPushButton("Clear Selection")
    select_all_btn.clicked.connect(lambda: main_window._select_all(True))
    select_none_btn.clicked.connect(lambda: main_window._select_all(False))

    left_box = QFrame()
    left_box.setFrameShape(QFrame.Shape.StyledPanel)
    left_layout = QVBoxLayout(left_box)
    left_layout.addWidget(QLabel("Pages"))
    left_layout.addWidget(main_window.pages_list)
    left_layout.addWidget(main_window.selection_label)
    left_layout.addWidget(range_row)
    left_layout.addWidget(pages_row)
    left_layout.addWidget(select_all_btn)
    left_layout.addWidget(select_none_btn)

    # Right: PDF page preview (with crop overlay)
    main_window.preview_label.setAlignment(
        Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter
    )
    # Let the pixmap's size hint set the scrollable extent at manual zoom.
    main_window.preview_label.setWordWrap(True)
    main_window.preview_label.setToolTip("Scroll to pan. Hold Ctrl and scroll to zoom.")
    main_window.preview_scroll.setWidgetResizable(True)
    main_window.preview_scroll.setWidget(main_window.preview_label)

    # Zoom controls
    zoom_row = QWidget()
    zoom_layout = QHBoxLayout(zoom_row)
    zoom_layout.setContentsMargins(0, 0, 0, 0)
    main_window.zoom_out_btn.clicked.connect(lambda: main_window._on_zoom_step(-1))
    main_window.zoom_in_btn.clicked.connect(lambda: main_window._on_zoom_step(1))
    main_window.zoom_fit_btn.clicked.connect(main_window._on_zoom_fit)
    zoom_layout.addWidget(QLabel("Zoom"))
    zoom_layout.addWidget(main_window.zoom_out_btn)
    zoom_layout.addWidget(main_window.zoom_in_btn)
    zoom_layout.addWidget(main_window.zoom_fit_btn)
    zoom_layout.addStretch(1)
    zoom_layout.addWidget(main_window.zoom_label)

    # Cropper controls
    crop_row = QWidget()
    crop_layout = QHBoxLayout(crop_row)
    crop_layout.setContentsMargins(0, 0, 0, 0)
    main_window.crop_scope_combo.addItems(["Global (app)", "This page"])  # scope for saving changes
    # Hook up handlers implemented in MainWindow
    main_window.crop_scope_combo.currentIndexChanged.connect(main_window._on_crop_scope_changed)
    main_window.crop_reset_btn.clicked.connect(main_window._on_crop_reset_clicked)
    # Overlay emits cropChanged(top, bottom, left, right, page_idx)
    main_window.preview_label.cropChanged.connect(main_window._on_crop_changed)
    crop_layout.addWidget(QLabel("Scope"))
    crop_layout.addWidget(main_window.crop_scope_combo)
    crop_layout.addWidget(main_window.crop_reset_btn)
    crop_layout.addStretch(1)
    crop_layout.addWidget(main_window.crop_value_label)

    # Synthesis controls
    synth_box = QFrame()
    synth_box.setFrameShape(QFrame.Shape.StyledPanel)
    synth_layout = QVBoxLayout(synth_box)
    synth_layout.addWidget(QLabel("Synthesis"))

    # Model row
    model_row = QWidget()
    model_layout = QHBoxLayout(model_row)
    model_layout.setContentsMargins(0, 0, 0, 0)
    model_layout.addWidget(QLabel("Model"))
    main_window.model_combo.addItems(MODELS)
    model_layout.addWidget(main_window.model_combo, 1)
    synth_layout.addWidget(model_row)

    # Compute device row
    compute_row = QWidget()
    compute_layout = QHBoxLayout(compute_row)
    compute_layout.setContentsMargins(0, 0, 0, 0)
    compute_layout.addWidget(QLabel("Compute"))
    main_window.compute_combo.addItems(DEVICES)  # default CPU
    main_window.compute_combo.currentIndexChanged.connect(main_window._on_compute_changed)
    compute_layout.addWidget(main_window.compute_combo, 1)
    synth_layout.addWidget(compute_row)

    # Parts row
    parts_row = QWidget()
    parts_layout = QHBoxLayout(parts_row)
    parts_layout.setContentsMargins(0, 0, 0, 0)
    parts_layout.addWidget(QLabel("Part"))
    main_window.part_combo.addItem("Part 1")
    main_window.part_combo.currentIndexChanged.connect(main_window._on_part_changed)
    main_window.part_add_btn.clicked.connect(main_window._on_add_part)
    main_window.part_remove_btn.clicked.connect(main_window._on_remove_part)
    parts_layout.addWidget(main_window.part_combo, 1)
    parts_layout.addWidget(main_window.part_add_btn)
    parts_layout.addWidget(main_window.part_remove_btn)
    synth_layout.addWidget(parts_row)

    # Output location
    out_row = QWidget()
    out_layout = QHBoxLayout(out_row)
    out_layout.setContentsMargins(0, 0, 0, 0)
    out_layout.addWidget(QLabel("Output folder"))
    main_window.output_dir_edit.setPlaceholderText("Choose folder to save the MP3")
    main_window.output_dir_edit.editingFinished.connect(main_window._on_output_dir_edited)
    out_browse = QPushButton("Browse…")
    out_browse.clicked.connect(main_window._browse_output_dir)
    out_layout.addWidget(main_window.output_dir_edit, 1)
    out_layout.addWidget(out_browse)
    synth_layout.addWidget(out_row)

    # Filename row
    name_row = QWidget()
    name_layout = QHBoxLayout(name_row)
    name_layout.setContentsMargins(0, 0, 0, 0)
    name_layout.addWidget(QLabel("Filename"))
    main_window.output_name_edit.setPlaceholderText("Will default to document name when opened…")
    name_layout.addWidget(main_window.output_name_edit, 1)
    synth_layout.addWidget(name_row)

    # Export options
    export_row = QWidget()
    export_layout = QHBoxLayout(export_row)
    export_layout.setContentsMargins(0, 0, 0, 0)
    main_window.per_page_check.toggled.connect(main_window._on_per_page_toggled)
    main_window.auto_hf_check.toggled.connect(main_window._on_auto_hf_toggled)
    export_layout.addWidget(main_window.per_page_check)
    export_layout.addWidget(main_window.auto_hf_check)
    export_layout.addStretch(1)
    synth_layout.addWidget(export_row)

    # Generate button
    gen_row = QWidget()
    gen_layout = QHBoxLayout(gen_row)
    gen_layout.setContentsMargins(0, 0, 0, 0)
    main_window.generate_btn.clicked.connect(main_window._on_synthesize)
    main_window.export_text_btn.clicked.connect(main_window._on_export_text_pdf)
    gen_layout.addWidget(main_window.generate_btn)
    gen_layout.addWidget(main_window.export_text_btn)
    gen_layout.addWidget(main_window.synth_status, 1)

    # Progress bars (Total above Current Part)
    main_window.synth_total_progress.setRange(0, 100)
    main_window.synth_total_progress.setTextVisible(True)
    main_window.synth_total_progress.setFormat("%p% · 00:00 elapsed")
    main_window.synth_total_progress.setMinimumHeight(28)
    main_window.synth_total_progress.setVisible(False)
    main_window.synth_total_progress.setStyleSheet(
        """
            QProgressBar {
                border: 1px solid grey;
                border-radius: 6px;
                padding: 2px;
                text-align: center;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #3cb371; /* mediumseagreen */
                margin: 0px;
            }
        """
    )

    main_window.synth_part_progress.setRange(0, 100)
    main_window.synth_part_progress.setTextVisible(True)
    main_window.synth_part_progress.setFormat("%p% · 00:00 elapsed")
    main_window.synth_part_progress.setMinimumHeight(26)
    main_window.synth_part_progress.setVisible(False)
    main_window.synth_part_progress.setStyleSheet(
        """
            QProgressBar {
                border: 1px solid grey;
                border-radius: 6px;
                padding: 2px;
                text-align: center;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #66cdaa; /* mediumaquamarine */
                margin: 0px;
            }
        """
    )
    # Add bars above the generate row
    synth_layout.addWidget(QLabel("Total"))
    synth_layout.addWidget(main_window.synth_total_progress)
    synth_layout.addWidget(QLabel("Current part"))
    synth_layout.addWidget(main_window.synth_part_progress)
    synth_layout.addWidget(gen_row)

    right_box = QFrame()
    right_box.setFrameShape(QFrame.Shape.StyledPanel)
    right_layout = QVBoxLayout(right_box)
    right_layout.addWidget(QLabel("Preview"))
    right_layout.addWidget(main_window.preview_scroll)
    right_layout.addWidget(zoom_row)
    right_layout.addWidget(crop_row)
    right_layout.addWidget(synth_box)

    splitter = QSplitter()
    splitter.addWidget(left_box)
    splitter.addWidget(right_box)
    splitter.setStretchFactor(0, 1)
    splitter.setStretchFactor(1, 2)
    splitter.setHandleWidth(10)

    container = QWidget()
    layout = QVBoxLayout(container)
    layout.addWidget(splitter)
    main_window.setCentralWidget(container)
