from __future__ import annotations
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QPushButton,
    QLabel,
    QSplitter,
    QSpinBox,
    QLineEdit,
    QScrollArea,
    QFrame,
    QComboBox,
    QCheckBox,
    QProgressBar,
)
from .crop_overlay import CropOverlayLabel


def setup_ui(main_window) -> None:
    """Builds the UI for the given QMainWindow instance.

    This function creates widgets, sets up layouts, connects signals to
    methods on the provided main_window, and assigns created widgets as
    attributes on main_window so other methods can access them.
    """
    # Left: pages list and controls
    main_window.pages_list = QListWidget()
    main_window.pages_list.setSelectionMode(QListWidget.NoSelection)
    main_window.pages_list.itemClicked.connect(main_window._on_item_clicked)
    main_window.pages_list.itemDoubleClicked.connect(main_window._on_item_double_clicked)

    main_window.selection_label = QLabel("0 pages selected")

    # From/To additive range row
    range_row = QWidget()
    range_layout = QHBoxLayout(range_row)
    range_layout.setContentsMargins(0, 0, 0, 0)
    main_window.range_from = QSpinBox()
    main_window.range_to = QSpinBox()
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
    main_window.ranges_input = QLineEdit()
    main_window.ranges_input.setPlaceholderText("e.g., 10-14,16-18,21")
    main_window.ranges_input.textEdited.connect(main_window._on_ranges_edited)
    main_window.ranges_input.installEventFilter(main_window)
    pages_layout.addWidget(QLabel("Pages"))
    pages_layout.addWidget(main_window.ranges_input)

    select_all_btn = QPushButton("Select All")
    select_none_btn = QPushButton("Clear Selection")
    select_all_btn.clicked.connect(lambda: main_window._select_all(True))
    select_none_btn.clicked.connect(lambda: main_window._select_all(False))

    left_box = QFrame()
    left_box.setFrameShape(QFrame.StyledPanel)
    left_layout = QVBoxLayout(left_box)
    left_layout.addWidget(QLabel("Pages"))
    left_layout.addWidget(main_window.pages_list)
    left_layout.addWidget(main_window.selection_label)
    left_layout.addWidget(range_row)
    left_layout.addWidget(pages_row)
    left_layout.addWidget(select_all_btn)
    left_layout.addWidget(select_none_btn)

    # Right: PDF page preview (with crop overlay)
    main_window.preview_label = CropOverlayLabel()
    main_window.preview_label.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
    main_window.preview_label.setMinimumSize(QSize(200, 200))
    main_window.preview_scroll = QScrollArea()
    main_window.preview_scroll.setWidgetResizable(True)
    main_window.preview_scroll.setWidget(main_window.preview_label)

    # Zoom controls
    zoom_row = QWidget()
    zoom_layout = QHBoxLayout(zoom_row)
    zoom_layout.setContentsMargins(0, 0, 0, 0)
    main_window.zoom_out_btn = QPushButton("-")
    main_window.zoom_in_btn = QPushButton("+")
    main_window.zoom_fit_btn = QPushButton("Fit")
    main_window.zoom_label = QLabel("100%")
    try:
        main_window.zoom_out_btn.clicked.connect(lambda: main_window._on_zoom_step(-1))
        main_window.zoom_in_btn.clicked.connect(lambda: main_window._on_zoom_step(1))
        main_window.zoom_fit_btn.clicked.connect(main_window._on_zoom_fit)
    except Exception:
        pass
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
    main_window.crop_scope_combo = QComboBox()
    main_window.crop_scope_combo.addItems(["Global (app)", "This page"])  # scope for saving changes
    main_window.crop_reset_btn = QPushButton("Reset")
    main_window.crop_value_label = QLabel("Top 6%, Bottom 6%")
    # Hook up handlers implemented in MainWindow
    try:
        main_window.crop_scope_combo.currentIndexChanged.connect(main_window._on_crop_scope_changed)
        main_window.crop_reset_btn.clicked.connect(main_window._on_crop_reset_clicked)
    # Overlay emits cropChanged(top, bottom, left, right, page_idx)
        main_window.preview_label.cropChanged.connect(main_window._on_crop_changed)
    except Exception:
        pass
    crop_layout.addWidget(QLabel("Scope"))
    crop_layout.addWidget(main_window.crop_scope_combo)
    crop_layout.addWidget(main_window.crop_reset_btn)
    crop_layout.addStretch(1)
    crop_layout.addWidget(main_window.crop_value_label)

    # Synthesis controls
    synth_box = QFrame()
    synth_box.setFrameShape(QFrame.StyledPanel)
    synth_layout = QVBoxLayout(synth_box)
    synth_layout.addWidget(QLabel("Synthesis"))

    # Model row
    model_row = QWidget()
    model_layout = QHBoxLayout(model_row)
    model_layout.setContentsMargins(0, 0, 0, 0)
    model_layout.addWidget(QLabel("Model"))
    main_window.model_combo = QComboBox()
    main_window.model_combo.addItems([
        "Kokoro English (82M)",
        "Piper Persian – ganji (medium)",
    ])
    model_layout.addWidget(main_window.model_combo, 1)
    synth_layout.addWidget(model_row)

    # Compute device row
    compute_row = QWidget()
    compute_layout = QHBoxLayout(compute_row)
    compute_layout.setContentsMargins(0, 0, 0, 0)
    compute_layout.addWidget(QLabel("Compute"))
    main_window.compute_combo = QComboBox()
    main_window.compute_combo.addItems(["CPU", "GPU"])  # default CPU
    try:
        main_window.compute_combo.currentIndexChanged.connect(main_window._on_compute_changed)
    except Exception:
        pass
    compute_layout.addWidget(main_window.compute_combo, 1)
    synth_layout.addWidget(compute_row)

    # Parts row
    parts_row = QWidget()
    parts_layout = QHBoxLayout(parts_row)
    parts_layout.setContentsMargins(0, 0, 0, 0)
    parts_layout.addWidget(QLabel("Part"))
    main_window.part_combo = QComboBox()
    main_window.part_combo.addItem("Part 1")
    main_window.part_combo.currentIndexChanged.connect(main_window._on_part_changed)
    main_window.part_add_btn = QPushButton("Add")
    main_window.part_add_btn.clicked.connect(main_window._on_add_part)
    main_window.part_remove_btn = QPushButton("Remove")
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
    main_window.output_dir_edit = QLineEdit()
    main_window.output_dir_edit.setPlaceholderText("Choose folder to save the MP3")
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
    main_window.output_name_edit = QLineEdit()
    # Leave empty until a document is opened; it will auto-fill to the document name
    main_window.output_name_edit.setPlaceholderText("Will default to document name when opened…")
    name_layout.addWidget(main_window.output_name_edit, 1)
    synth_layout.addWidget(name_row)

    # Export options
    export_row = QWidget()
    export_layout = QHBoxLayout(export_row)
    export_layout.setContentsMargins(0, 0, 0, 0)
    main_window.per_page_check = QCheckBox("One file per page")
    main_window.auto_hf_check = QCheckBox("Auto header/footer")
    # Handler is optional; wired in MainWindow to persist settings
    try:
        main_window.per_page_check.stateChanged.connect(main_window._on_per_page_toggled)
        main_window.auto_hf_check.stateChanged.connect(main_window._on_auto_hf_toggled)
    except Exception:
        pass
    export_layout.addWidget(main_window.per_page_check)
    export_layout.addWidget(main_window.auto_hf_check)
    export_layout.addStretch(1)
    synth_layout.addWidget(export_row)

    # Generate button
    gen_row = QWidget()
    gen_layout = QHBoxLayout(gen_row)
    gen_layout.setContentsMargins(0, 0, 0, 0)
    main_window.generate_btn = QPushButton("Synthesize to MP3")
    main_window.generate_btn.clicked.connect(main_window._on_synthesize)
    main_window.export_text_btn = QPushButton("Export Text PDF")
    main_window.export_text_btn.clicked.connect(main_window._on_export_text_pdf)
    gen_layout.addWidget(main_window.generate_btn)
    gen_layout.addWidget(main_window.export_text_btn)
    main_window.synth_status = QLabel("")
    gen_layout.addWidget(main_window.synth_status, 1)

    # Progress bars (Total above Current Part)
    main_window.synth_total_progress = QProgressBar()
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

    main_window.synth_part_progress = QProgressBar()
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
    right_box.setFrameShape(QFrame.StyledPanel)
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

    # Ensure default filename is set if the field is empty after setup
    has_name = (
        main_window.output_name_edit.text().strip()
        if hasattr(main_window, 'output_name_edit')
        else ""
    )
    if not has_name:
        main_window._set_default_filename()

