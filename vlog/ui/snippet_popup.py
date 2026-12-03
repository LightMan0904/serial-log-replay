"""Popup for inserting and curating frequently used filter phrases."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ..filter_snippets import load_snippets, normalize, save_snippets


class SnippetPopover(QDialog):
    insert_requested = Signal(str, bool)  # text, replace

    def __init__(self, current_text: str = "", parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("snippetPopup")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMinimumWidth(380)
        self._items: list[str] = load_snippets()

        title = QLabel("常用过滤词")
        title.setObjectName("snippetTitle")
        hint = QLabel("保存常用关键词；双击条目或点“插入”写入过滤框。")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选暂存词…")
        self.filter_edit.textChanged.connect(self._refresh)

        self.list = QListWidget()
        self.list.setObjectName("snippetList")
        self.list.setMinimumHeight(160)
        self.list.itemDoubleClicked.connect(lambda _item: self._insert(False))
        self.list.currentItemChanged.connect(self._selection_changed)

        self.entry = QLineEdit()
        self.entry.setPlaceholderText("输入新的过滤词，或编辑选中项")
        self.entry.setText(normalize(current_text))
        self.entry.returnPressed.connect(self._save_entry)

        row1 = QHBoxLayout()
        self.save_btn = QPushButton("保存到暂存")
        self.delete_btn = QPushButton("删除")
        row1.addWidget(self.save_btn)
        row1.addWidget(self.delete_btn)
        row1.addStretch(1)

        row2 = QHBoxLayout()
        row2.addStretch(1)
        self.insert_btn = QPushButton("插入")
        self.replace_btn = QPushButton("替换")
        self.close_btn = QPushButton("关闭")
        row2.addWidget(self.insert_btn)
        row2.addWidget(self.replace_btn)
        row2.addWidget(self.close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)
        lay.addWidget(title)
        lay.addWidget(hint)
        lay.addWidget(self.filter_edit)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.entry)
        lay.addLayout(row1)
        lay.addLayout(row2)

        self.save_btn.clicked.connect(self._save_entry)
        self.delete_btn.clicked.connect(self._delete)
        self.insert_btn.clicked.connect(lambda: self._insert(False))
        self.replace_btn.clicked.connect(lambda: self._insert(True))
        self.close_btn.clicked.connect(self.close)
        self._refresh()

    # ------------------------------------------------------------------
    def show_at(self, anchor):
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            width = self.width()
            height = self.height()
            x = min(max(pos.x(), avail.left()), avail.right() - width + 1)
            y = min(max(pos.y(), avail.top()), avail.bottom() - height + 1)
            self.move(x, y)
        self.show()
        self.raise_()
        self.filter_edit.setFocus()

    def _refresh(self):
        wanted = self.filter_edit.text().strip().lower()
        selected = self._selected_text()
        self.list.clear()
        for text in self._items:
            if wanted and wanted not in text.lower():
                continue
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, text)
            item.setToolTip(text)
            self.list.addItem(item)
            if selected and text == selected:
                self.list.setCurrentItem(item)

    def _selected_text(self) -> str:
        item = self.list.currentItem() if hasattr(self, "list") else None
        return str(item.data(Qt.UserRole)) if item is not None else ""

    def _selection_changed(self, current, _previous):
        if current is not None:
            self.entry.setText(str(current.data(Qt.UserRole)))

    def _save_entry(self):
        text = normalize(self.entry.text())
        if not text:
            return
        old = self._selected_text()
        if old and old in self._items:
            idx = self._items.index(old)
            self._items[idx] = text
        else:
            self._items.insert(0, text)
        self._items = save_snippets(self._items)
        self.filter_edit.clear()
        self._refresh()

    def _delete(self):
        text = self._selected_text()
        if not text:
            return
        self._items = [x for x in self._items if x != text]
        self._items = save_snippets(self._items)
        self.entry.clear()
        self._refresh()

    def _insert(self, replace: bool):
        text = self._selected_text() or normalize(self.entry.text())
        if not text:
            return
        self.insert_requested.emit(text, bool(replace))
        self.close()
