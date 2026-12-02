"""导出进度、结果提示和确认弹窗。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ConfirmDialog(QDialog):
    def __init__(self, title: str, message: str, ok_text: str = "确定", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(360)
        icon = QLabel("?")
        icon.setObjectName("dialogIcon")
        text = QLabel(message)
        text.setWordWrap(True)
        ok = QPushButton(ok_text)
        cancel = QPushButton("取消")
        ok.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        body = QHBoxLayout()
        body.addWidget(icon)
        body.addWidget(text, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        lay.addLayout(body)
        lay.addLayout(buttons)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)

    @staticmethod
    def ask(parent, title: str, message: str, ok_text: str = "确定") -> bool:
        return ConfirmDialog(title, message, ok_text, parent).exec() == QDialog.Accepted


class ExportProgressDialog(QDialog):
    """模态导出进度；导出期间不允许关闭/重复操作。"""

    def __init__(self, title: str, parent=None, busy: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowModality(Qt.ApplicationModal)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.setMinimumWidth(380)
        self._dots = 0
        self.label = QLabel("正在导出")
        self.detail = QLabel("请稍候…")
        self.detail.setObjectName("mutedText")
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setFixedHeight(18)
        if busy:
            self.set_busy()
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        lay.addWidget(self.label)
        lay.addWidget(self.detail)
        lay.addWidget(self.bar)
        self._timer = QTimer(self)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._animate)
        self._timer.start()

    def _animate(self):
        self._dots = (self._dots + 1) % 4
        self.label.setText("正在导出" + "." * self._dots)

    def set_detail(self, text: str):
        self.detail.setText(text)

    def set_progress(self, value: int, maximum: int = 100):
        self.bar.setRange(0, max(1, maximum))
        self.bar.setValue(min(maximum, max(0, value)))
        self.bar.setFormat(f"{int(value * 100 / max(1, maximum))}%")

    def set_busy(self):
        self.bar.setRange(0, 0)
        self.bar.setFormat("正在处理…")

    def finish(self):
        self._timer.stop()
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)


class NoticeDialog(QDialog):
    """非模态结果提示，点空白区域、关闭按钮或 Esc 均可关闭。"""

    def __init__(self, title: str, message: str, success: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMinimumWidth(420)
        self.setMaximumWidth(620)
        self.setObjectName("noticeDialog")
        icon = QLabel("✔" if success else "!")
        icon.setObjectName("dialogSuccess" if success else "dialogError")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(34, 34)
        title_label = QLabel(title)
        title_label.setObjectName("noticeTitle")
        text = QLabel(message)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        head = QHBoxLayout()
        head.addWidget(icon)
        head.addWidget(title_label, 1)
        close = QPushButton("关闭")
        close.clicked.connect(self.close)
        body = QHBoxLayout()
        body.addSpacing(8)
        body.addWidget(text, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addLayout(body)
        lay.addLayout(buttons)
        self._app = QApplication.instance()
        if self._app:
            self._app.installEventFilter(self)

    def showEvent(self, event):
        super().showEvent(event)
        self.raise_()
        self.activateWindow()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and self.isVisible():
            w = obj if isinstance(obj, QWidget) else None
            if w is not None and w is not self and not self.isAncestorOf(w):
                self.close()
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        if self._app:
            try:
                self._app.removeEventFilter(self)
            except Exception:
                pass
        super().closeEvent(event)
