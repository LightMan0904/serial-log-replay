"""Drag-sortable event configuration list with a small drop pulse."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QStyledItemDelegate


class EventListDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        owner = self.parent()
        if not isinstance(owner, EventListWidget):
            return
        if index.row() != owner.pulse_row or owner.pulse_value >= 1.0:
            return
        color = QColor("#4c9aff")
        color.setAlpha(int(85 * (1.0 - owner.pulse_value)))
        painter.save()
        painter.fillRect(option.rect.adjusted(1, 1, -1, -1), color)
        painter.restore()


class EventListWidget(QListWidget):
    order_changed = Signal()
    drag_started = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("eventConfigList")
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropOverwriteMode(False)
        self.setCursor(Qt.OpenHandCursor)
        self.pulse_row = -1
        self.pulse_value = 1.0
        self._pulse = QVariantAnimation(self)
        self._pulse.setStartValue(0.0)
        self._pulse.setEndValue(1.0)
        self._pulse.setDuration(280)
        self._pulse.setEasingCurve(QEasingCurve.OutCubic)
        self._pulse.valueChanged.connect(self._on_pulse)
        self._pulse.finished.connect(self._on_pulse_done)
        self.setItemDelegate(EventListDelegate(self))

    def startDrag(self, supported_actions):
        self.drag_started.emit()
        super().startDrag(supported_actions)

    def dropEvent(self, event):
        super().dropEvent(event)
        self.order_changed.emit()
        row = self.currentRow()
        if row >= 0:
            self.pulse_item(row)

    def move_event(self, source_row: int, target_row: int) -> bool:
        """Move one row; used by drop handling and tests."""
        if source_row < 0 or source_row >= self.count():
            return False
        target_row = max(0, min(int(target_row), self.count() - 1))
        if source_row == target_row:
            return False
        item = self.takeItem(source_row)
        if item is None:
            return False
        self.insertItem(target_row, item)
        self.setCurrentItem(item)
        self.order_changed.emit()
        self.pulse_item(target_row)
        return True

    def pulse_item(self, row: int):
        if row < 0 or row >= self.count():
            return
        self._pulse.stop()
        self.pulse_row = row
        self.pulse_value = 0.0
        self.viewport().update()
        self._pulse.start()

    def _on_pulse(self, value):
        self.pulse_value = float(value)
        self.viewport().update()

    def _on_pulse_done(self):
        self.pulse_row = -1
        self.pulse_value = 1.0
        self.viewport().update()
