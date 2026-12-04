"""Session-only quick notes collected from the log and detail views."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QObject, Signal


@dataclass
class QuickNote:
    source_path: str
    line_no: int
    offset: int
    text: str
    pc_ms: Optional[int] = None
    dev_sec: Optional[int] = None
    area: str = "main"
    created_at: str = ""

    @property
    def key(self) -> tuple[str, int]:
        return self.source_path, self.line_no


class QuickNoteStore(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.notes: list[QuickNote] = []

    def add_many(self, notes: list[QuickNote]) -> int:
        existing = {n.key for n in self.notes}
        added = 0
        for note in notes:
            if note.key in existing:
                continue
            if not note.created_at:
                note.created_at = datetime.now().isoformat(timespec="seconds")
            self.notes.append(note)
            existing.add(note.key)
            added += 1
        if added:
            self.changed.emit()
        return added

    def remove_notes(self, notes: list[QuickNote]) -> None:
        keys = {n.key for n in notes}
        before = len(self.notes)
        self.notes = [n for n in self.notes if n.key not in keys]
        if len(self.notes) != before:
            self.changed.emit()

    def clear(self) -> None:
        if self.notes:
            self.notes = []
            self.changed.emit()

    def count(self) -> int:
        return len(self.notes)
