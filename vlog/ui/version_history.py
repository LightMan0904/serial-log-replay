"""Version history dialog backed by the bundled CHANGELOG."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from ..version_history import VersionEntry, current_version, load_version_history


class VersionHistoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("版本历史")
        self.setObjectName("versionHistoryDialog")
        self.resize(760, 560)
        self.setMinimumSize(620, 440)
        self._entries, self._path = load_version_history()
        self._current = current_version()
        if not self._entries:
            self._entries = [
                VersionEntry(
                    self._current,
                    "",
                    "版本信息暂不可用",
                    ["未找到版本历史文件。"],
                )
            ]

        title = QLabel("版本历史")
        title.setObjectName("sectionTitle")
        hint = QLabel("主标题为每个版本的核心功能，右侧为更新明细。")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)

        self.list = QListWidget()
        self.list.setObjectName("versionList")
        self.list.setFixedWidth(220)
        self.list.currentRowChanged.connect(self._show_entry)
        for entry in self._entries:
            suffix = "  当前" if entry.version == self._current else ""
            item = QListWidgetItem(f"v{entry.version}{suffix}")
            item.setData(Qt.UserRole, entry.version)
            item.setToolTip(entry.core_title)
            self.list.addItem(item)

        self.core_title = QLabel("")
        self.core_title.setObjectName("versionCoreTitle")
        self.core_title.setWordWrap(True)
        self.meta = QLabel("")
        self.meta.setObjectName("versionMeta")
        self.body = QTextBrowser()
        self.body.setObjectName("versionBody")
        self.body.setOpenExternalLinks(False)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self.core_title)
        right.addWidget(self.meta)
        right.addWidget(self.body, 1)

        center = QHBoxLayout()
        center.setSpacing(12)
        center.addWidget(self.list)
        center.addLayout(right, 1)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(hint)
        lay.addLayout(center, 1)
        lay.addLayout(bottom)

        current_index = 0
        for i, entry in enumerate(self._entries):
            if entry.version == self._current:
                current_index = i
                break
        self.list.setCurrentRow(current_index)
        self._show_entry(current_index)

    def _show_entry(self, row: int):
        if not (0 <= row < len(self._entries)):
            return
        entry = self._entries[row]
        # The main title is deliberately the version's core feature, not the
        # generic release boilerplate.
        self.core_title.setText(entry.core_title)
        meta = f"v{entry.version}"
        if entry.date:
            meta += f" · {entry.date}"
        if entry.version == self._current:
            meta += " · 当前版本"
        self.meta.setText(meta)
        if entry.bullets:
            items = "".join(
                f"<li>{_escape_html(b)}</li>" for b in entry.bullets
            )
            self.body.setHtml(f"<ul>{items}</ul>")
        else:
            self.body.setPlainText("暂无详细更新条目。")

    def select_version(self, version: str) -> bool:
        for i, entry in enumerate(self._entries):
            if entry.version == version.lstrip("v"):
                self.list.setCurrentRow(i)
                return True
        return False


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
