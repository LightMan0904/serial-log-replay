"""Detail text view with a quick-note context action."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QPlainTextEdit


class DetailTextEdit(QPlainTextEdit):
    add_notes_requested = Signal(list)

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        action = menu.addAction("加入速记")
        action.triggered.connect(self._emit_blocks)
        menu.exec(event.globalPos())

    def _emit_blocks(self):
        cursor = self.textCursor()
        if cursor.hasSelection():
            first = self.document().findBlock(cursor.selectionStart()).blockNumber()
            last = self.document().findBlock(cursor.selectionEnd()).blockNumber()
            blocks = list(range(first, last + 1))
        else:
            blocks = [cursor.blockNumber()]
        if blocks:
            self.add_notes_requested.emit(blocks)
