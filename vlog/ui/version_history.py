"""Version history dialog backed by the bundled CHANGELOG."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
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
        self.setMinimumSize(700, 500)
        self.resize(840, 620)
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
        hint = QLabel("每个版本的核心功能与更新明细。")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)

        self.list = QListWidget()
        self.list.setObjectName("versionList")
        self.list.setFixedWidth(250)
        self.list.setSpacing(3)
        self.list.currentRowChanged.connect(self._show_entry)
        for entry in self._entries:
            current = "  · 当前版本" if entry.version == self._current else ""
            item = QListWidgetItem(
                f"v{entry.version}{current}\n{entry.core_title}"
            )
            item.setData(Qt.UserRole, entry.version)
            item.setSizeHint(QSize(0, 56))
            item.setToolTip(f"{entry.core_title}\n{entry.date}")
            self.list.addItem(item)

        self.core_title = QLabel("")
        self.core_title.setObjectName("versionCoreTitle")
        self.core_title.setWordWrap(True)
        self.meta = QLabel("")
        self.meta.setObjectName("versionMeta")
        self.body = QTextBrowser()
        self.body.setObjectName("versionBody")
        self.body.setOpenExternalLinks(False)
        self.body.document().setDefaultStyleSheet(
            "p { margin: 0 0 8px 0; line-height: 1.5; }"
        )

        right = QVBoxLayout()
        right.setContentsMargins(4, 2, 4, 2)
        right.setSpacing(10)
        right.addWidget(self.core_title)
        right.addWidget(self.meta)
        right.addWidget(self.body, 1)

        center = QHBoxLayout()
        center.setSpacing(16)
        center.addWidget(self.list)
        center.addLayout(right, 1)

        author = QLabel("作者：L19h4Man")
        author.setObjectName("fieldHint")
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(author)
        bottom.addStretch(1)
        bottom.addWidget(close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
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
                f"<p>• {_escape_html(b)}</p>" for b in entry.bullets
            )
            self.body.setHtml(items)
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
