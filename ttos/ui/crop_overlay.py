from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel

from ttos.ingestion.pdf_parser import DEFAULT_MARGINS


class CropOverlayLabel(QLabel):
    """
    QLabel subclass that draws two horizontal crop guides (top/bottom)
    with semi-transparent red shaded regions outside the kept band.

    - Uses normalized percents (0..1) of the visible pixmap height.
    - Supports an 'edit' mode with mouse dragging on the guide lines.
    - Can act in global or per-page mode (page index provided by host).
    """

    # Emitted whenever the current effective percents change due to user drag
    # Args: top_pct, bottom_pct, left_pct, right_pct, page_index (or -1 if unknown)
    cropChanged = Signal(float, float, float, float, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # Alignment and initial state
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self._edit_enabled = True
        self._per_page_mode = False  # host decides whether to store per-page
        self._page_index = -1  # 0-based page index for signaling

        # Current percents (effective for drawing)
        self._top_pct, self._bottom_pct, self._left_pct, self._right_pct = DEFAULT_MARGINS

        # Visuals
        self._line_color = QColor(220, 20, 60)  # crimson
        self._shade_color = QColor(220, 20, 60, 70)  # translucent
        self._line_width = 2
        self._grab_margin_px = 8  # how close you need to be to grab a line
        self._min_gap_pct = 0.05  # at least 5% vertical content between lines
        self._min_gap_pct_h = 0.05  # at least 5% horizontal content between lines

        # Drag state
        self._dragging = None
        # Receive mouse move events even when no button is pressed
        self.setMouseTracking(True)
        # Default cursor
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # ----- Public API -----
    def set_edit_enabled(self, enabled: bool) -> None:
        self._edit_enabled = bool(enabled)
        # Cursor feedback: default to arrow; hover logic will set resize cursors when enabled
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def set_per_page_mode(self, enabled: bool) -> None:
        self._per_page_mode = bool(enabled)

    def set_page_index(self, index: int) -> None:
        self._page_index = int(index) if index is not None else -1

    def set_crop_percents(
        self, top_pct: float, bottom_pct: float, left_pct: float = 0.0, right_pct: float = 0.0
    ) -> None:
        top = max(0.0, min(0.95, float(top_pct)))
        bottom = max(0.0, min(0.95, float(bottom_pct)))
        left = max(0.0, min(0.95, float(left_pct)))
        right = max(0.0, min(0.95, float(right_pct)))
        if top + bottom > 1.0 - self._min_gap_pct:
            # Clamp to maintain minimal gap (vertical)
            total = 1.0 - self._min_gap_pct
            scale = total / max(1e-6, (top + bottom))
            top *= scale
            bottom *= scale
        if left + right > 1.0 - self._min_gap_pct_h:
            # Clamp to maintain minimal gap (horizontal)
            total = 1.0 - self._min_gap_pct_h
            scale = total / max(1e-6, (left + right))
            left *= scale
            right *= scale
        changed = (
            (abs(top - self._top_pct) > 1e-6)
            or (abs(bottom - self._bottom_pct) > 1e-6)
            or (abs(left - self._left_pct) > 1e-6)
            or (abs(right - self._right_pct) > 1e-6)
        )
        self._top_pct, self._bottom_pct = top, bottom
        self._left_pct, self._right_pct = left, right
        if changed:
            self.update()

    def get_crop_percents(self) -> tuple[float, float, float, float]:
        return self._top_pct, self._bottom_pct, self._left_pct, self._right_pct

    # ----- Painting -----
    def _pixmap_rect(self) -> QRect | None:
        """Return the QRect where the pixmap is drawn inside this label."""
        pm = self.pixmap()
        if not pm or pm.isNull():
            return None
        w, h = pm.width(), pm.height()
        x = max(0, (self.width() - w) // 2)  # HCenter
        y = 0  # AlignTop
        return QRect(x, y, w, h)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        rect = self._pixmap_rect()
        if rect is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Compute positions
        y_top = rect.top() + int(rect.height() * self._top_pct)
        y_bottom = rect.bottom() - int(rect.height() * self._bottom_pct)
        x_left = rect.left() + int(rect.width() * self._left_pct)
        x_right = rect.right() - int(rect.width() * self._right_pct)

        # Shaded regions (top, bottom, left, right)
        painter.fillRect(
            QRect(rect.left(), rect.top(), rect.width(), y_top - rect.top()), self._shade_color
        )
        painter.fillRect(
            QRect(rect.left(), y_bottom + 1, rect.width(), rect.bottom() - y_bottom),
            self._shade_color,
        )
        painter.fillRect(
            QRect(rect.left(), y_top, x_left - rect.left(), max(0, y_bottom - y_top + 1)),
            self._shade_color,
        )
        painter.fillRect(
            QRect(x_right + 1, y_top, rect.right() - x_right, max(0, y_bottom - y_top + 1)),
            self._shade_color,
        )

        # Guide lines
        pen = QPen(self._line_color)
        pen.setWidth(self._line_width)
        painter.setPen(pen)
        painter.drawLine(rect.left(), y_top, rect.right(), y_top)
        painter.drawLine(rect.left(), y_bottom, rect.right(), y_bottom)
        painter.drawLine(x_left, rect.top(), x_left, rect.bottom())
        painter.drawLine(x_right, rect.top(), x_right, rect.bottom())

    # ----- Mouse handling -----
    def _hit_test(self, pos: QPoint) -> str | None:
        rect = self._pixmap_rect()
        if rect is None:
            return None
        y_top = rect.top() + int(rect.height() * self._top_pct)
        y_bottom = rect.bottom() - int(rect.height() * self._bottom_pct)
        x_left = rect.left() + int(rect.width() * self._left_pct)
        x_right = rect.right() - int(rect.width() * self._right_pct)
        if abs(pos.y() - y_top) <= self._grab_margin_px and rect.left() <= pos.x() <= rect.right():
            return "top"
        if (
            abs(pos.y() - y_bottom) <= self._grab_margin_px
            and rect.left() <= pos.x() <= rect.right()
        ):
            return "bottom"
        if abs(pos.x() - x_left) <= self._grab_margin_px and rect.top() <= pos.y() <= rect.bottom():
            return "left"
        if (
            abs(pos.x() - x_right) <= self._grab_margin_px
            and rect.top() <= pos.y() <= rect.bottom()
        ):
            return "right"
        return None

    def mousePressEvent(self, event):
        if not self._edit_enabled or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        hit = self._hit_test(event.position().toPoint())
        if hit:
            self._dragging = hit
            # Set cursor to match drag direction
            if hit in ("top", "bottom"):
                self.setCursor(Qt.CursorShape.SizeVerCursor)
            else:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            event.accept()
            return
        return super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self._edit_enabled:
            return super().mouseMoveEvent(event)
        # If not dragging, update cursor based on hover target
        if self._dragging is None:
            hit = self._hit_test(event.position().toPoint())
            if hit == "top" or hit == "bottom":
                self.setCursor(Qt.CursorShape.SizeVerCursor)
            elif hit == "left" or hit == "right":
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return super().mouseMoveEvent(event)
        rect = self._pixmap_rect()
        if rect is None:
            return super().mouseMoveEvent(event)

        top, bot = self._top_pct, self._bottom_pct
        left, right = self._left_pct, self._right_pct
        if self._dragging in ("top", "bottom"):
            y = event.position().y()
            rel_y = (y - rect.top()) / max(1.0, float(rect.height()))
            rel_y = max(0.0, min(1.0, rel_y))
            if self._dragging == "top":
                top = rel_y
            else:
                bot = 1.0 - rel_y
            # Enforce vertical constraints
            top = max(0.0, min(0.95, top))
            bot = max(0.0, min(0.95, bot))
            if top + bot > 1.0 - self._min_gap_pct:
                total = 1.0 - self._min_gap_pct
                if self._dragging == "top":
                    top = max(0.0, min(total, total - bot))
                else:
                    bot = max(0.0, min(total, total - top))
        else:
            x = event.position().x()
            rel_x = (x - rect.left()) / max(1.0, float(rect.width()))
            rel_x = max(0.0, min(1.0, rel_x))
            if self._dragging == "left":
                left = rel_x
            elif self._dragging == "right":
                right = 1.0 - rel_x
            # Enforce horizontal constraints
            left = max(0.0, min(0.95, left))
            right = max(0.0, min(0.95, right))
            if left + right > 1.0 - self._min_gap_pct_h:
                total = 1.0 - self._min_gap_pct_h
                if self._dragging == "left":
                    left = max(0.0, min(total, total - right))
                else:
                    right = max(0.0, min(total, total - left))

        changed = (
            abs(top - self._top_pct) > 1e-6
            or abs(bot - self._bottom_pct) > 1e-6
            or abs(left - self._left_pct) > 1e-6
            or abs(right - self._right_pct) > 1e-6
        )
        if changed:
            self._top_pct, self._bottom_pct = top, bot
            self._left_pct, self._right_pct = left, right
            self.update()
            # Emit with page index to let host decide where to store
            self.cropChanged.emit(
                self._top_pct,
                self._bottom_pct,
                self._left_pct,
                self._right_pct,
                int(self._page_index),
            )
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging is not None and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = None
            # After release, set cursor based on current hover
            hit = self._hit_test(event.position().toPoint())
            if hit in ("top", "bottom"):
                self.setCursor(Qt.CursorShape.SizeVerCursor)
            elif hit in ("left", "right"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        return super().mouseReleaseEvent(event)

    def enterEvent(self, event):
        # When entering, default to arrow; next mouse move will refine shape
        if self._edit_enabled:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        return super().enterEvent(event)

    def leaveEvent(self, event):
        # Restore to arrow when leaving the widget
        self.setCursor(Qt.CursorShape.ArrowCursor)
        return super().leaveEvent(event)
