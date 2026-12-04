"""动态事件方块、事件详情抽屉。"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..dyn_events import EventHit
from ..parser import fmt_dev, fmt_pc


class MarqueeLabel(QWidget):
    """单行标题：文字过长时从左向右循环滚动。"""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._full = text
        self._offset = 0
        self._pause = 0
        self.setMinimumWidth(20)
        self.setMinimumHeight(18)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setFont(QFont("Microsoft YaHei UI", 12))
        self.setToolTip(text)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def setText(self, text: str):
        self._full = text
        self.setToolTip(text)
        self._offset = 0
        self._pause = 0
        self._update_timer()
        self.update()

    def text(self) -> str:
        return self._full

    def _text_width(self) -> int:
        return self.fontMetrics().horizontalAdvance(self._full)

    def _needs_scroll(self) -> bool:
        return self._text_width() > max(20, self.width())

    def _update_timer(self):
        if self.isVisible() and self._needs_scroll():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._offset = 0

    def _tick(self):
        width = self._text_width()
        if width <= self.width():
            self._timer.stop()
            self._offset = 0
            self.update()
            return
        if self._pause > 0:
            self._pause -= 1
            return
        self._offset += 1
        if self._offset > width + 34:
            self._offset = 0
            self._pause = 20
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(QPalette.WindowText))
        y = (self.height() + self.fontMetrics().height()) // 2 - 2
        if not self._needs_scroll():
            painter.drawText(0, y, self._full)
        else:
            painter.drawText(-self._offset, y, self._full)
            painter.drawText(-self._offset + self._text_width() + 34, y, self._full)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_timer()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def enterEvent(self, event):
        self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._update_timer()
        super().leaveEvent(event)


class EventTile(QFrame):
    clicked = Signal(str)
    double_clicked = Signal(str)

    def __init__(self, event_id: str, title: str, parent=None):
        super().__init__(parent)
        self.event_id = event_id
        self.title_text = title
        self._count_value = 0
        self.setObjectName("eventTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(44)
        self.setMaximumHeight(50)
        self._title = MarqueeLabel(title)
        self._title.setObjectName("tileTitle")
        self._count = QLabel("0")
        self._count.setObjectName("tileCount")
        self._count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(8)
        lay.addWidget(self._title, 1)
        lay.addWidget(self._count, 0)
        self._update_tooltip()

    def set_count(self, n: int):
        self._count_value = int(n)
        self._count.setText(str(n))
        self._update_tooltip()

    def set_selected(self, selected: bool):
        self.setProperty("selected", bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)

    def _update_tooltip(self):
        self.setToolTip(f"{self.title_text}：{self._count_value} 次；双击查看详情")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.event_id)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit(self.event_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class EventPanel(QFrame):
    event_selected = Signal(str)
    edit_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("eventPanel")
        self.setFixedWidth(300)
        self._tiles: dict[str, EventTile] = {}
        self._events: dict[str, dict] = {}
        self._selected = ""

        head = QHBoxLayout()
        head.setContentsMargins(8, 5, 8, 5)
        title = QLabel("事件统计")
        title.setObjectName("sectionTitle")
        self.edit_btn = QToolButton()
        self.edit_btn.setText("编辑")
        self.edit_btn.setToolTip("编辑事件配置")
        self.edit_btn.clicked.connect(
            lambda: self.edit_requested.emit(self._selected)
        )
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.edit_btn)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("eventScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setSpacing(5)
        self.grid.setColumnStretch(0, 1)
        self.scroll.setWidget(self.body)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.scroll, 1)

    def update_snapshot(self, snapshot: dict):
        events = snapshot.get("events") or []
        self._events = {e["id"]: e for e in events}
        for eid in list(self._tiles):
            if eid not in self._events:
                w = self._tiles.pop(eid)
                w.setParent(None)
        for i, e in enumerate(events):
            tile = self._tiles.get(e["id"])
            if tile is None:
                tile = EventTile(e["id"], e["title"])
                tile.clicked.connect(self._select_tile)
                tile.double_clicked.connect(self.event_selected.emit)
                self._tiles[e["id"]] = tile
            tile.set_count(int(e.get("count", 0)))
            tile.set_selected(e["id"] == self._selected)
            self.grid.addWidget(tile, i, 0)

    def _select_tile(self, event_id: str):
        self._selected = event_id
        for eid, tile in self._tiles.items():
            tile.set_selected(eid == event_id)

    def get_event(self, event_id: str) -> Optional[dict]:
        return self._events.get(event_id)


class EventDrawer(QFrame):
    close_requested = Signal()
    row_activated = Signal(object)

    COLUMNS = ["第几次", "设备时间", "关键词", "参数"]
    COLUMN_WIDTHS = [70, 190, 280, 160]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("eventDrawer")
        self.setMinimumWidth(420)
        self.setMaximumWidth(16_777_215)
        head = QHBoxLayout()
        head.setContentsMargins(6, 4, 6, 4)
        self.title = QLabel("事件详情")
        self.title.setObjectName("sectionTitle")
        self.summary = QLabel("")
        self.summary.setObjectName("mutedText")
        self.close_btn = QToolButton()
        self.close_btn.setText("关闭")
        self.close_btn.clicked.connect(self.close_requested.emit)
        head.addWidget(self.title)
        head.addWidget(self.summary)
        head.addStretch(1)
        head.addWidget(self.close_btn)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        for c, width in enumerate(self.COLUMN_WIDTHS):
            self.table.setColumnWidth(c, width)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.table.cellClicked.connect(self._activated)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.table, 1)

    def preferred_width(self) -> int:
        """Width that shows all four columns without horizontal scrolling."""
        table_width = sum(self.COLUMN_WIDTHS)
        return table_width + 2 * self.frameWidth() + 26 + 18

    def set_event(self, ev: dict):
        hits = ev.get("hits") or []
        self.title.setText(ev.get("title", "事件详情"))
        self.summary.setText(f"共 {ev.get('count', 0)} 次")
        self.table.setRowCount(0)
        for h in hits[:20000]:
            r = self.table.rowCount()
            self.table.insertRow(r)
            vals = [
                str(h.occurrence),
                self._time_text(h),
                h.matched or "",
                h.param or "",
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c in (2, 3):
                    item.setToolTip(h.text or v)
                self.table.setItem(r, c, item)
            self.table.item(r, 0).setData(Qt.UserRole, h)

    def _time_text(self, h: EventHit) -> str:
        if h.dev_sec:
            return fmt_dev(h.dev_sec, True)
        if h.dev_est:
            return "~" + fmt_dev(h.dev_est, True)[5:19]
        if h.pc_ms:
            return "~" + fmt_pc(h.pc_ms)[5:19]
        return "-"

    def _activated(self, row, _col=0):
        item = self.table.item(row, 0)
        if item is not None:
            hit = item.data(Qt.UserRole)
            if hit is not None:
                self.row_activated.emit(hit)
