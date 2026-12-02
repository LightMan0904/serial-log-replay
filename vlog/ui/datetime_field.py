"""设备时间过滤输入框：可手输，也可用下拉箭头选择日期时间。"""
from __future__ import annotations

from datetime import date, datetime, time

from PySide6.QtCore import QDate, QDateTime, QTime, Qt, Signal
from PySide6.QtWidgets import (
    QCalendarWidget,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%m-%d %H:%M:%S",
    "%m-%d %H:%M",
    "%H:%M:%S",
    "%H:%M",
)


def parse_datetime_text(text: str, base_date: date) -> datetime | None:
    text = text.strip()
    if not text:
        return None
    for fmt in _FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt.startswith("%H"):
            dt = dt.replace(year=base_date.year, month=base_date.month, day=base_date.day)
        elif fmt.startswith("%m"):
            dt = dt.replace(year=base_date.year)
        return dt
    return None


class DateTimePickerDialog(QDialog):
    """日期 + 时间选择弹窗。"""

    def __init__(self, title: str, text: str, base_date: date, default_time: QTime, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(460)
        self.value_text: str | None = None

        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setSelectedDate(
            QDate(base_date.year, base_date.month, base_date.day)
        )
        self.calendar.setDateRange(QDate(2000, 1, 1), QDate(2100, 12, 31))

        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setTime(default_time)

        parsed = parse_datetime_text(text, base_date)
        if parsed:
            self.calendar.setSelectedDate(QDate(parsed.year, parsed.month, parsed.day))
            self.time_edit.setTime(QTime(parsed.hour, parsed.minute, parsed.second))

        form = QHBoxLayout()
        form.addWidget(QLabel("时间"))
        form.addWidget(self.time_edit)
        form.addStretch(1)

        ok_btn = QPushButton("确定")
        clear_btn = QPushButton("清空")
        cancel_btn = QPushButton("取消")
        ok_btn.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(clear_btn)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(ok_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(self.calendar)
        lay.addLayout(form)
        lay.addLayout(buttons)

        ok_btn.clicked.connect(self._accept)
        clear_btn.clicked.connect(self._clear)
        cancel_btn.clicked.connect(self.reject)

    def _accept(self):
        d = self.calendar.selectedDate()
        t = self.time_edit.time()
        self.value_text = (
            f"{d.year():04d}-{d.month():02d}-{d.day():02d} "
            f"{t.hour():02d}:{t.minute():02d}:{t.second():02d}"
        )
        self.accept()

    def _clear(self):
        self.value_text = ""
        self.accept()


class DateTimeField(QWidget):
    """输入框 + 下拉箭头，保持原有文本输入能力。"""

    textChanged = Signal(str)

    def __init__(self, role: str = "start", parent=None):
        super().__init__(parent)
        self.role = role
        self._base_date = date.today()
        self._default_time = QTime(0, 0, 0) if role == "start" else QTime(23, 59, 59)
        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText(
            "2026-12-02 10:50:00" if role == "start" else "2026-12-02 10:53:00"
        )
        self.arrow = QToolButton()
        self.arrow.setText("▼")
        self.arrow.setObjectName("dateArrow")
        self.arrow.setToolTip("选择日期和时间")
        self.arrow.setCursor(Qt.PointingHandCursor)
        self.arrow.clicked.connect(self.open_picker)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.line_edit, 1)
        lay.addWidget(self.arrow, 0)
        self.line_edit.textChanged.connect(self.textChanged.emit)

    def text(self) -> str:
        return self.line_edit.text()

    def setText(self, text: str):
        self.line_edit.setText(text)

    def clear(self):
        self.line_edit.clear()

    def setPlaceholderText(self, text: str):
        self.line_edit.setPlaceholderText(text)

    def setMinimumWidth(self, width: int):
        super().setMinimumWidth(width)

    def setMaximumWidth(self, width: int):
        super().setMaximumWidth(width)

    def setStyleSheet(self, style: str):
        self.line_edit.setStyleSheet(style)

    def setBaseDate(self, base: date):
        self._base_date = base

    def open_picker(self):
        title = "选择开始时间" if self.role == "start" else "选择结束时间"
        dlg = DateTimePickerDialog(
            title, self.text(), self._base_date, self._default_time, self
        )
        if dlg.exec():
            self.setText(dlg.value_text or "")
            self.line_edit.setFocus()
