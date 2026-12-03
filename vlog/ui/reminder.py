"""Bottom-right event reminder toasts."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
)

from ..resources import resource_path

APP_TITLE = "串口日志回放统计"
MAX_TOASTS = 5


class ReminderToast(QFrame):
    activated = Signal(str)
    closed = Signal(object)

    def __init__(
        self,
        parent,
        event_id: str,
        title: str,
        message: str,
        count: int,
        when: str,
        persistent: bool,
        duration_s: int,
    ):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setObjectName("reminderToast")
        self.setFixedWidth(360)
        self._event_id = event_id
        self._persistent = bool(persistent)
        self._closed_emitted = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)

        self._icon_label = QLabel()
        icon_path = resource_path("assets/app_icon.png")
        if os.path.exists(icon_path):
            self._icon_label.setPixmap(QIcon(icon_path).pixmap(28, 28))
        self._icon_label.setFixedSize(28, 28)

        self._title = QLabel()
        self._title.setObjectName("reminderTitle")
        self._title.setWordWrap(True)
        self._body = QLabel()
        self._body.setObjectName("reminderBody")
        self._body.setWordWrap(True)
        self._body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._meta = QLabel()
        self._meta.setObjectName("reminderMeta")
        self._meta.setWordWrap(True)
        self._close = QToolButton()
        self._close.setObjectName("reminderClose")
        self._close.setText("×")
        self._close.setToolTip("关闭提醒")
        self._close.clicked.connect(self.close)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(self._icon_label)
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(self._title)
        title_col.addWidget(self._body)
        head.addLayout(title_col, 1)
        head.addWidget(self._close, 0, Qt.AlignTop)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(6)
        lay.addLayout(head)
        lay.addWidget(self._meta)
        self._update_content(title, message, count, when, persistent, duration_s)

    def _update_content(
        self,
        title: str,
        message: str,
        count: int,
        when: str,
        persistent: bool,
        duration_s: int,
    ):
        self._title.setText(title or "事件提醒")
        self._body.setText(message or "事件已触发")
        self._meta.setText(
            f"{APP_TITLE} · 第 {count} 次" + (f" · {when}" if when else "")
        )
        self._persistent = bool(persistent)
        self._timer.stop()
        if not self._persistent:
            self._timer.start(max(1, int(duration_s)) * 1000)
        self.adjustSize()

    def update_content(self, title, message, count, when, persistent, duration_s):
        self._update_content(title, message, count, when, persistent, duration_s)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit(self._event_id)
            event.accept()
            return
        super().mousePressEvent(event)

    def closeEvent(self, event):
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closed.emit(self)
        super().closeEvent(event)


class ReminderManager(QObject):
    """Owns active reminder windows for one main window."""

    activated = Signal(str)

    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self._dark = True
        self._toasts: dict[str, ReminderToast] = {}

    def set_dark(self, dark: bool):
        self._dark = bool(dark)
        for toast in self._toasts.values():
            toast.style().unpolish(toast)
            toast.style().polish(toast)

    def notify(
        self,
        event_id: str,
        title: str,
        message: str,
        count: int,
        when: str,
        persistent: bool,
        duration_s: int,
    ):
        existing = self._toasts.get(event_id)
        if existing is not None:
            existing.update_content(
                title, message, count, when, persistent, duration_s
            )
            self._position_all()
            return
        toast = ReminderToast(
            self.main_window,
            event_id,
            title,
            message,
            count,
            when,
            persistent,
            duration_s,
        )
        toast.activated.connect(self.activated)
        toast.closed.connect(self._on_closed)
        self._toasts[event_id] = toast
        toast.show()
        while len(self._toasts) > MAX_TOASTS:
            oldest = next(iter(self._toasts.values()))
            self._toasts.pop(oldest._event_id, None)
            oldest.close()
        self._position_all()

    def _on_closed(self, toast):
        self._toasts.pop(toast._event_id, None)
        self._position_all()

    def _position_all(self):
        screen = self.main_window.screen() if self.main_window else None
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        y = avail.bottom() - 16
        for toast in reversed(list(self._toasts.values())):
            toast.adjustSize()
            x = avail.right() - toast.width() - 16
            y -= toast.height()
            toast.move(max(avail.left(), x), max(avail.top(), y))
            y -= 8

    def close_all(self):
        for toast in list(self._toasts.values()):
            toast.close()
        self._toasts.clear()
