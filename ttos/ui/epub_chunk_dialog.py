from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

from PySide6.QtCore import Qt, QSortFilterProxyModel, QModelIndex
from PySide6.QtGui import QStandardItem, QStandardItemModel, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableView,
    QTextEdit,
    QVBoxLayout,
)

from ttos.ingestion.epub_chunking import (
    BookChunkingOverrides,
    ChapterAnalysis,
    ChunkingConfig,
    analyze_book,
    estimate_audio_seconds,
)
from ttos.ingestion.models import Chapter


@dataclass
class ChapterRow:
    index: int
    title: str
    word_count: int
    suggested_chunks: int
    target_words_per_chunk: int
    target_chunk_override: Optional[int]
    average_words: float
    estimated_seconds: float


class _ChapterTableModel(QStandardItemModel):
    COLUMN_HEADERS = [
        "Chapter",
        "Words",
        "Suggested",
        "Target words/chunk",
        "Target chunks",
        "Avg / chunk",
        "Audio (min)",
    ]

    COL_TITLE = 0
    COL_WORDS = 1
    COL_SUGGESTED = 2
    COL_TARGET_WORDS = 3
    COL_TARGET_CHUNKS = 4
    COL_AVG = 5
    COL_AUDIO = 6

    def __init__(self, parent=None):
        super().__init__(0, len(self.COLUMN_HEADERS), parent)
        self.setHorizontalHeaderLabels(self.COLUMN_HEADERS)

    def load_rows(self, rows: Iterable[ChapterRow]) -> None:
        self.setRowCount(0)
        for row in rows:
            title_item = QStandardItem(row.title)
            title_item.setEditable(False)

            words_item = QStandardItem(f"{row.word_count:,}")
            words_item.setEditable(False)
            words_item.setData(row.word_count, Qt.UserRole)

            suggested_item = QStandardItem(str(row.suggested_chunks))
            suggested_item.setEditable(False)
            suggested_item.setData(row.suggested_chunks, Qt.UserRole)

            target_words_item = QStandardItem(f"{row.target_words_per_chunk:,}")
            target_words_item.setEditable(False)
            target_words_item.setData(row.target_words_per_chunk, Qt.UserRole)

            target_chunks_text = "" if not row.target_chunk_override else str(row.target_chunk_override)
            target_chunks_item = QStandardItem(target_chunks_text)
            target_chunks_item.setEditable(True)
            target_chunks_item.setData(bool(row.target_chunk_override), Qt.UserRole + 1)

            avg_item = QStandardItem(f"{row.average_words:.1f}")
            avg_item.setEditable(False)
            avg_item.setData(row.average_words, Qt.UserRole)

            audio_minutes = row.estimated_seconds / 60.0
            audio_item = QStandardItem(f"{audio_minutes:.1f}")
            audio_item.setEditable(False)
            audio_item.setData(row.estimated_seconds, Qt.UserRole)

            self.appendRow(
                [
                    title_item,
                    words_item,
                    suggested_item,
                    target_words_item,
                    target_chunks_item,
                    avg_item,
                    audio_item,
                ]
            )

    def rows_as_overrides(self) -> dict[int, int]:
        overrides: dict[int, int] = {}
        for row in range(self.rowCount()):
            idx = self.item(row, self.COL_TITLE).data(Qt.UserRole)
            try:
                idx_int = int(idx)
            except (TypeError, ValueError):
                continue
            target_item = self.item(row, self.COL_TARGET_CHUNKS)
            if target_item is None:
                continue
            override_text = target_item.text().strip()
            if not override_text:
                continue
            if not target_item.data(Qt.UserRole + 1):
                suggested = self.item(row, self.COL_SUGGESTED)
                try:
                    suggested_val = int(suggested.data(Qt.UserRole)) if suggested else None
                except (TypeError, ValueError):
                    suggested_val = None
                try:
                    maybe_count = int(override_text)
                except ValueError:
                    continue
                if suggested_val is not None and maybe_count == suggested_val:
                    continue
                count = maybe_count
            else:
                try:
                    count = int(override_text)
                except ValueError:
                    continue
            if count > 0:
                overrides[idx_int] = count
        return overrides


class EpubChunkDialog(QDialog):
    def __init__(
        self,
        *,
        chapters: List[Chapter],
        analyses: List[ChapterAnalysis],
        config: ChunkingConfig,
        overrides: Optional[BookChunkingOverrides],
        file_hash: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("EPUB Chunking Suggestions")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self._file_hash = file_hash or (overrides.file_hash if overrides else "")
        self._chapters = list(chapters)
        self._analyses = list(analyses)
        self._base_config = config
        self._config = config
        self._original_overrides = self._clone_overrides(overrides)
        self._working_overrides = self._clone_overrides(overrides)
        self._ensure_override_defaults()
        self._apply_overrides_to_analyses(self._analyses)

        self._table_model = _ChapterTableModel(self)
        self._proxy = QSortFilterProxyModel(self)
        self._proxy.setSourceModel(self._table_model)

        self._table_view = QTableView(self)
        self._table_view.setModel(self._proxy)
        self._table_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table_view.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table_view.horizontalHeader().setStretchLastSection(True)
        self._table_view.verticalHeader().setVisible(False)
        self._table_view.setAlternatingRowColors(True)
        self._table_view.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.SelectedClicked
            | QAbstractItemView.EditKeyPressed
        )

        self._preview = QTextEdit(self)
        self._preview.setReadOnly(True)
        # Wrap text to the widget width and ensure long lines break at
        # boundaries (or anywhere if needed) so the preview always fits
        # inside the visible area.
        self._preview.setLineWrapMode(QTextEdit.WidgetWidth)
        self._preview.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self._preview.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Ensure the preview background is white for EPUB content to improve
        # readability (overrides system/theme backgrounds for this widget).
        self._preview.setStyleSheet("background-color: white;")

        self._target_spin = QSpinBox(self)
        self._target_spin.setRange(100, 6000)
        self._target_spin.setValue(self._config.target_words_per_chunk)
        self._target_spin.setSuffix(" words")
        self._target_spin.setKeyboardTracking(False)

        self._wpm_spin = QSpinBox(self)
        self._wpm_spin.setRange(80, 300)
        self._wpm_spin.setValue(self._config.words_per_minute)
        self._wpm_spin.setSuffix(" wpm")
        self._wpm_spin.setKeyboardTracking(False)

        self._recalc_button = QPushButton("Re-run Analysis", self)
        self._reset_button = QPushButton("Reset to Suggested", self)
        self._short_btn = QPushButton("Short (~250)", self)
        self._default_btn = QPushButton("Default (~380)", self)
        self._long_btn = QPushButton("Long (~520)", self)
        self._xlong_btn = QPushButton("X Long (~1000)", self)
        self._xxlong_btn = QPushButton("XX Long (~3000)", self)

        self._summary_label = QLabel(self)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Review chapter chunk suggestions before import:", self))

        table_group = QGroupBox("Chapters", self)
        table_layout = QVBoxLayout(table_group)
        table_layout.addWidget(self._table_view)
        layout.addWidget(table_group, stretch=1)

        controls_group = QGroupBox("Chunking Controls", self)
        controls_layout = QGridLayout(controls_group)
        controls_layout.addWidget(QLabel("Target words per chunk:"), 0, 0)
        controls_layout.addWidget(self._target_spin, 0, 1)
        preset_layout = QHBoxLayout()
        preset_layout.addWidget(self._short_btn)
        preset_layout.addWidget(self._default_btn)
        preset_layout.addWidget(self._long_btn)
        preset_layout.addWidget(self._xlong_btn)
        preset_layout.addWidget(self._xxlong_btn)
        controls_layout.addLayout(preset_layout, 0, 2)
        controls_layout.addWidget(QLabel("Narrator speed:"), 1, 0)
        controls_layout.addWidget(self._wpm_spin, 1, 1)
        controls_layout.addWidget(self._recalc_button, 1, 2)
        controls_layout.addWidget(self._reset_button, 2, 2)
        layout.addWidget(controls_group)

        preview_group = QGroupBox("Chunk Preview", self)
        preview_layout = QVBoxLayout(preview_group)
        preview_layout.addWidget(self._preview)
        layout.addWidget(preview_group, stretch=1)

        footer_layout = QHBoxLayout()
        footer_layout.addWidget(self._summary_label, stretch=1)
        layout.addLayout(footer_layout)

        buttons = QDialogButtonBox(self)
        self._confirm_btn = buttons.addButton("Confirm", QDialogButtonBox.AcceptRole)
        self._skip_btn = buttons.addButton("Skip", QDialogButtonBox.DestructiveRole)
        self._cancel_btn = buttons.addButton("Cancel", QDialogButtonBox.RejectRole)
        layout.addWidget(buttons)

        self._table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._target_spin.valueChanged.connect(self._on_target_changed)
        self._wpm_spin.valueChanged.connect(self._on_wpm_changed)
        self._short_btn.clicked.connect(lambda: self._apply_preset(250))
        self._default_btn.clicked.connect(lambda: self._apply_preset(380))
        self._long_btn.clicked.connect(lambda: self._apply_preset(520))
        self._xlong_btn.clicked.connect(lambda: self._apply_preset(1000))
        self._xxlong_btn.clicked.connect(lambda: self._apply_preset(3000))
        self._recalc_button.clicked.connect(self._recalculate_analysis)
        self._reset_button.clicked.connect(self._reset_overrides)
        self._table_model.itemChanged.connect(self._on_item_changed)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._skip_btn.clicked.connect(self._on_skip)

        self._skip_requested = False

        self._sync_spinners_from_overrides()
        self._populate_table()
        self._update_summary()
        if self._table_model.rowCount() > 0:
            self._table_view.selectRow(0)

    def _populate_table(self) -> None:
        rows: List[ChapterRow] = []
        override_map = dict(self._working_overrides.chapter_overrides or {})
        for chapter, analysis in zip(self._chapters, self._analyses):
            override = override_map.get(chapter.index)
            if override and override > 0:
                analysis.override_chunk_count = override
            else:
                analysis.override_chunk_count = None
            effective_chunks = max(analysis.effective_chunk_count(), 1)
            average_words = float(analysis.total_words or 0) / float(effective_chunks)
            est_seconds = estimate_audio_seconds(analysis.total_words, self._config.words_per_minute)
            rows.append(
                ChapterRow(
                    index=chapter.index,
                    title=analysis.title or chapter.title,
                    word_count=analysis.total_words,
                    suggested_chunks=analysis.suggested_chunk_count or 0,
                    target_words_per_chunk=self._config.target_words_per_chunk,
                    target_chunk_override=override if override and override > 0 else None,
                    average_words=average_words,
                    estimated_seconds=est_seconds,
                )
            )
        self._table_model.load_rows(rows)
        for row_idx, row in enumerate(rows):
            title_item = self._table_model.item(row_idx, _ChapterTableModel.COL_TITLE)
            if title_item:
                title_item.setData(row.index, Qt.UserRole)
            words_item = self._table_model.item(row_idx, _ChapterTableModel.COL_WORDS)
            if words_item:
                words_item.setData(row.word_count, Qt.UserRole)
            target_words_item = self._table_model.item(row_idx, _ChapterTableModel.COL_TARGET_WORDS)
            if target_words_item:
                target_words_item.setData(row.target_words_per_chunk, Qt.UserRole)
            avg_item = self._table_model.item(row_idx, _ChapterTableModel.COL_AVG)
            if avg_item:
                avg_item.setData(row.average_words, Qt.UserRole)
            audio_item = self._table_model.item(row_idx, _ChapterTableModel.COL_AUDIO)
            if audio_item:
                audio_item.setData(row.estimated_seconds, Qt.UserRole)

    def _on_selection_changed(self, selected, _deselected) -> None:
        index = selected.indexes()[0] if selected.indexes() else QModelIndex()
        if not index.isValid():
            self._preview.clear()
            return
        source_index = self._proxy.mapToSource(index)
        row = source_index.row()
        if row < 0 or row >= len(self._analyses):
            self._preview.clear()
            return
        analysis = self._analyses[row]
        preview_content = "\n\n".join(analysis.sentences[:3])
        if analysis.sentences:
            preview_content += "\n\n…\n\n" + "\n\n".join(analysis.sentences[-3:])
        self._preview.setPlainText(preview_content.strip())

    def _update_summary(self) -> None:
        total_chunks = 0
        total_words = 0
        total_seconds = 0.0
        for analysis in self._analyses:
            count = max(analysis.effective_chunk_count(), 0)
            total_chunks += count
            total_words += analysis.total_words
            total_seconds += estimate_audio_seconds(analysis.total_words, self._config.words_per_minute)
        self._summary_label.setText(
            f"{len(self._chapters)} chapters → {total_chunks} chunks • {total_words:,} words • {total_seconds/60.0:.1f} min"
        )

    def _apply_preset(self, words: int) -> None:
        self._target_spin.setValue(words)

    def _sync_spinners_from_overrides(self) -> None:
        target = self._working_overrides.target_words_per_chunk or self._config.target_words_per_chunk
        wpm = self._working_overrides.words_per_minute or self._config.words_per_minute
        prev_target_block = self._target_spin.blockSignals(True)
        self._target_spin.setValue(target)
        self._target_spin.blockSignals(prev_target_block)
        prev_wpm_block = self._wpm_spin.blockSignals(True)
        self._wpm_spin.setValue(wpm)
        self._wpm_spin.blockSignals(prev_wpm_block)

    def _derive_chunk_bounds(self, target: int) -> tuple[int, int]:
        safe_target = max(target, 100)
        min_words = max(100, int(safe_target * 0.6))
        max_words = max(min_words + 50, int(safe_target * 1.5))
        return min_words, max_words

    def _ensure_override_defaults(self) -> None:
        target = self._working_overrides.target_words_per_chunk or self._base_config.target_words_per_chunk
        wpm = self._working_overrides.words_per_minute or self._base_config.words_per_minute
        if not target or target <= 0:
            target = self._base_config.target_words_per_chunk
        if not wpm or wpm <= 0:
            wpm = self._base_config.words_per_minute
        self._working_overrides.target_words_per_chunk = target
        self._working_overrides.words_per_minute = wpm
        min_words, max_words = self._derive_chunk_bounds(target)
        self._config = self._base_config.with_overrides(
            target_words_per_chunk=target,
            words_per_minute=wpm,
            min_words_per_chunk=min_words,
            max_words_per_chunk=max_words,
        )

    def _apply_overrides_to_analyses(self, analyses: List[ChapterAnalysis]) -> None:
        mapping = dict(self._working_overrides.chapter_overrides or {})
        for analysis in analyses:
            override = mapping.get(analysis.chapter_index)
            analysis.override_chunk_count = override if override and override > 0 else None

    def _refresh_row_metrics(self, model_row: int) -> None:
        if model_row < 0 or model_row >= len(self._analyses):
            return
        analysis = self._analyses[model_row]
        effective_chunks = max(analysis.effective_chunk_count(), 1)
        average_words = float(analysis.total_words or 0) / float(effective_chunks)
        audio_seconds = estimate_audio_seconds(analysis.total_words, self._config.words_per_minute)
        prev_block = self._table_model.blockSignals(True)
        try:
            avg_item = self._table_model.item(model_row, _ChapterTableModel.COL_AVG)
            if avg_item:
                avg_item.setText(f"{average_words:.1f}")
                avg_item.setData(average_words, Qt.UserRole)
            audio_item = self._table_model.item(model_row, _ChapterTableModel.COL_AUDIO)
            if audio_item:
                audio_item.setText(f"{audio_seconds/60.0:.1f}")
                audio_item.setData(audio_seconds, Qt.UserRole)
        finally:
            self._table_model.blockSignals(prev_block)

    def _on_target_changed(self, value: int) -> None:
        if self._working_overrides:
            self._working_overrides.target_words_per_chunk = value
        self._recalculate_analysis()

    def _on_wpm_changed(self, value: int) -> None:
        if self._working_overrides:
            self._working_overrides.words_per_minute = value
        self._recalculate_analysis()

    def _reset_overrides(self) -> None:
        self._working_overrides = self._clone_overrides(self._original_overrides)
        self._ensure_override_defaults()
        self._sync_spinners_from_overrides()
        self._recalculate_analysis()

    def _recalculate_analysis(self) -> None:
        current_source_row = self._proxy.mapToSource(self._table_view.currentIndex()).row()
        target = int(self._target_spin.value())
        wpm = int(self._wpm_spin.value())
        overrides_map = dict(self._working_overrides.chapter_overrides or {})
        min_words, max_words = self._derive_chunk_bounds(target)
        self._config = self._base_config.with_overrides(
            target_words_per_chunk=target,
            words_per_minute=wpm,
            min_words_per_chunk=min_words,
            max_words_per_chunk=max_words,
        )
        self._working_overrides = BookChunkingOverrides(
            file_hash=self._file_hash,
            target_words_per_chunk=target,
            words_per_minute=wpm,
            chapter_overrides=overrides_map,
        )
        analyses = analyze_book(self._chapters, config=self._config, overrides=self._working_overrides)
        self._analyses = list(analyses)
        self._apply_overrides_to_analyses(self._analyses)
        self._populate_table()
        if 0 <= current_source_row < self._table_model.rowCount():
            proxy_index = self._proxy.mapFromSource(self._table_model.index(current_source_row, 0))
            if proxy_index.isValid():
                self._table_view.selectRow(proxy_index.row())
        elif self._table_model.rowCount() > 0:
            self._table_view.selectRow(0)
        self._update_summary()

    def _on_skip(self) -> None:
        self._skip_requested = True
        self.reject()

    def results(self):
        return {
            "skip": self._skip_requested,
            "config": self._config,
            "overrides": self._clone_overrides(self._working_overrides),
            "analyses": list(self._analyses),
        }

    def _clone_overrides(self, overrides: Optional[BookChunkingOverrides]) -> BookChunkingOverrides:
        if overrides:
            return BookChunkingOverrides(
                file_hash=overrides.file_hash,
                chapter_overrides=dict(overrides.chapter_overrides or {}),
                target_words_per_chunk=overrides.target_words_per_chunk,
                words_per_minute=overrides.words_per_minute,
            )
        return BookChunkingOverrides(file_hash=self._file_hash)

    def _on_item_changed(self, item: QStandardItem) -> None:
        if item.column() != _ChapterTableModel.COL_TARGET_CHUNKS:
            return
        row = item.row()
        if row < 0 or row >= len(self._analyses):
            return
        text = (item.text() or "").strip()
        override_value: Optional[int]
        if not text:
            override_value = None
        else:
            try:
                override_value = int(text)
            except ValueError:
                prev_block = self._table_model.blockSignals(True)
                item.setText("")
                self._table_model.blockSignals(prev_block)
                override_value = None
            else:
                if override_value <= 0:
                    override_value = None
        normalized_text = "" if override_value is None else str(override_value)
        if item.text().strip() != normalized_text:
            prev_block = self._table_model.blockSignals(True)
            item.setText(normalized_text)
            self._table_model.blockSignals(prev_block)
        item.setData(override_value is not None, Qt.UserRole + 1)

        chapter_index = self._analyses[row].chapter_index
        if override_value is None:
            self._working_overrides.chapter_overrides.pop(chapter_index, None)
        else:
            self._working_overrides.chapter_overrides[chapter_index] = override_value
        self._analyses[row].override_chunk_count = override_value
        self._refresh_row_metrics(row)
        self._update_summary()

