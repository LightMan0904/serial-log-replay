"""Quick-notes panel for evidence collected while reading logs."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..parser import fmt_dev, fmt_pc
from ..quick_notes import QuickNoteStore
from .dialogs import ConfirmDialog


class QuickNotesPanel(QDialog):
    def __init__(self, store: QuickNoteStore, parent=None):
        super().__init__(parent)
        self.setWindowTitle("速记区")
        self.setObjectName("quickNotesPanel")
        self.setModal(False)
        self.resize(820, 420)
        self.store = store
        self.store.changed.connect(self.refresh)

        title = QLabel("速记区")
        title.setObjectName("sectionTitle")
        self.hint = QLabel("在主内容区或底部详情右键加入；仅当前会话保留。")
        self.hint.setObjectName("fieldHint")
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("quickNotesTable")
        self.table.setHorizontalHeaderLabels(["时间", "行号", "内容"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnWidth(0, 190)
        self.table.setColumnWidth(1, 70)
        self.table.horizontalHeader().setStretchLastSection(True)

        self.copy_sel_btn = QPushButton("复制选中")
        self.copy_all_btn = QPushButton("复制全部")
        self.delete_btn = QPushButton("删除选中")
        self.clear_btn = QPushButton("清空")
        self.close_btn = QPushButton("关闭")
        self.copy_sel_btn.clicked.connect(self._copy_selected)
        self.copy_all_btn.clicked.connect(self._copy_all)
        self.delete_btn.clicked.connect(self._delete_selected)
        self.clear_btn.clicked.connect(self._clear)
        self.close_btn.clicked.connect(self.hide)

        row = QHBoxLayout()
        row.addWidget(self.copy_sel_btn)
        row.addWidget(self.copy_all_btn)
        row.addWidget(self.delete_btn)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        lay.addWidget(title)
        lay.addWidget(self.hint)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        self.refresh()

    def show_panel(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh(self):
        notes = self.store.notes
        self.table.setRowCount(len(notes))
        for row, note in enumerate(notes):
            when = fmt_pc(note.pc_ms) if note.pc_ms else ""
            if not when and note.dev_sec:
                when = fmt_dev(note.dev_sec, True)
            time_item = QTableWidgetItem(when or "-")
            line_item = QTableWidgetItem(str(note.line_no))
            line_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            text_item = QTableWidgetItem(note.text)
            text_item.setToolTip(note.text)
            self.table.setItem(row, 0, time_item)
            self.table.setItem(row, 1, line_item)
            self.table.setItem(row, 2, text_item)
        self.copy_sel_btn.setEnabled(bool(notes))
        self.copy_all_btn.setEnabled(bool(notes))
        self.delete_btn.setEnabled(bool(notes))
        self.clear_btn.setEnabled(bool(notes))

    def _selected_notes(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        return [self.store.notes[r] for r in rows if 0 <= r < len(self.store.notes)]

    def _copy_selected(self):
        notes = self._selected_notes()
        if notes:
            QApplication.clipboard().setText("\n".join(n.text for n in notes))

    def _copy_all(self):
        if self.store.notes:
            QApplication.clipboard().setText(
                "\n".join(n.text for n in self.store.notes)
            )

    def _delete_selected(self):
        notes = self._selected_notes()
        if notes:
            self.store.remove_notes(notes)

    def _clear(self):
        if self.store.notes and ConfirmDialog.ask(
            self, "清空速记", "确认清空全部速记吗？", "清空"
        ):
            self.store.clear()
