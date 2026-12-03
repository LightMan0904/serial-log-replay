"""Shift + mouse wheel support for horizontal scrolling."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractScrollArea


def apply_shift_wheel(area: QAbstractScrollArea, event) -> bool:
    """Scroll *area* horizontally for a Shift+wheel event.

    Returns True when the event was consumed.  Vertical wheel and areas
    without a horizontal range are left to the default handler.
    """
    if event.modifiers() & Qt.ControlModifier:
        return False
    if not (event.modifiers() & Qt.ShiftModifier):
        return False
    bar = area.horizontalScrollBar()
    if bar.maximum() <= bar.minimum():
        return False
    pixel = event.pixelDelta()
    delta = pixel.y() or pixel.x()
    if not delta:
        delta = (event.angleDelta().y() or event.angleDelta().x()) // 3
    if not delta:
        return False
    bar.setValue(bar.value() - int(delta))
    event.accept()
    return True


class ShiftWheelFilter(QObject):
    """Event filter installed on the viewport of a scroll area."""

    def __init__(self, area: QAbstractScrollArea, parent=None):
        super().__init__(parent or area)
        self.area = area

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and apply_shift_wheel(self.area, event):
            return True
        return False


class AutoScrollWheelFilter(QObject):
    """Stop live auto-follow on any wheel event in the main log viewport.

    The event is deliberately not consumed: after stopping auto-scroll the
    normal vertical wheel handling (or ShiftWheelFilter horizontal handling)
    should still scroll the table.
    """

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel:
            self.callback()
        return False

