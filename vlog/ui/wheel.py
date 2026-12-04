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
    """Stop live auto-follow on a scrolling wheel event.

    Ctrl+wheel is reserved for zooming and must not pause live following.
    The event is deliberately not consumed: normal vertical or Shift+wheel
    handling still applies.
    """

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and not (
            event.modifiers() & Qt.ControlModifier
        ):
            self.callback()
        return False


class ZoomWheelFilter(QObject):
    """Consume Ctrl+wheel and report a zoom step (-1 / +1)."""

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Wheel:
            return False
        if not (event.modifiers() & Qt.ControlModifier):
            return False
        delta = event.angleDelta().y() or event.angleDelta().x()
        if not delta:
            pixel = event.pixelDelta()
            delta = pixel.y() or pixel.x()
        if not delta:
            return True
        self.callback(1 if delta > 0 else -1)
        event.accept()
        return True


