"""Text + dropdown-arrow buttons with predictable arrow placement."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolButton

ARROW = "▾"


class TextMenuButton(QToolButton):
    """A menu button whose arrow is part of the visible text.

    Qt's native QToolButton menu indicator can overlap the text on some
    styles.  Hiding it and appending an explicit arrow guarantees the arrow is
    after the last character and never wraps under the label.
    """

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("textMenuButton")
        self._label = text
        self.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.setPopupMode(QToolButton.InstantPopup)
        self.setText(f"{text}  {ARROW}")
        self.setToolTip(text)
