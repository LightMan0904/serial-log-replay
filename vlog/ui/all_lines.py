"""Virtual all-lines table model backed by LineIndex."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from ..clock import ClockMap
from ..lineindex import LineIndex
from ..parser import (
    PCDateTracker,
    decode_bytes,
    fmt_dev,
    fmt_pc,
    parse_line,
    parse_pc_prefix,
)
from ..source import LogSource
from .labels import level_label
from .models import COLUMNS


class AllLinesModel(QAbstractTableModel):
    def __init__(self, source: LogSource, index: LineIndex, clock: ClockMap, dark=True, parent=None):
        super().__init__(parent)
        self.source = source
        self.line_index = index
        self.clock = clock
        self.dark = dark
        self._cache: dict[int, tuple[str, str, str, str, str, str, str]] = {}
        self._tracker = PCDateTracker(source.start_date)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.line_index.count

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return COLUMNS[section]
        return str(section + 1)

    def _meta(self, row):
        if row in self._cache:
            return self._cache[row]
        off = self.line_index.offsets[row]
        _o, raw = self.source.read_line_at(off)
        text = decode_bytes(raw)
        p = parse_line(raw, row + 1, off, self._tracker, self.line_index.pc(row))
        if self.line_index.pc(row):
            p.pc_ms = self.line_index.pc(row)
            p.has_pc = True
        pc_raw = ""
        try:
            _pc, pc_raw, _kind, _plen = parse_pc_prefix(
                raw, PCDateTracker(self.source.start_date)
            )
        except Exception:
            pc_raw = ""
        dev = fmt_dev(p.dev_sec, True) if p.dev_valid and p.dev_sec else ""
        if not dev and p.pc_ms:
            est, conf = self.clock.estimate(p.pc_ms)
            if est and conf >= 2:
                dev = "~" + fmt_dev(est, True)
        pc = fmt_pc(p.pc_ms) if p.pc_ms else ""
        meta = (str(row + 1), dev, pc, p.level, "", text, pc_raw)
        if len(self._cache) > 5000:
            self._cache.clear()
        self._cache[row] = meta
        return meta

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        meta = self._meta(row)
        if role == Qt.DisplayRole:
            if col == 0:
                return meta[0]
            if col == 1:
                return meta[1] or "-"
            if col == 2:
                return meta[2][5:23] if meta[2] else "-"
            if col == 3:
                return level_label(meta[3])
            if col == 4:
                return ""
            return meta[5]
        if role == Qt.ToolTipRole:
            pc = meta[2] or "未知"
            dev = meta[1] or "无设备时间（可按电脑时间估算）"
            extra = f"\n原始录制时间戳：{meta[6]}" if meta[6] else ""
            return f"电脑时间：{pc}\n设备时间：{dev}{extra}\n{meta[5][:500]}"
        if role == Qt.TextAlignmentRole and col == 0:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            lv = meta[3]
            if lv == "ERROR":
                return QColor("#e05a5a")
            if lv == "WARN":
                return QColor("#d8a13a" if self.dark else "#a86a00")
            if lv == "EVENT":
                return QColor("#4c9aff")
        return None

    def append_rows(self) -> None:
        n = self.line_index.count
        if n == 0:
            return
        self.beginResetModel()
        self.endResetModel()

    def append_from(self, old_count: int) -> None:
        n = self.line_index.count
        if n <= old_count:
            return
        self.beginInsertRows(QModelIndex(), old_count, n - 1)
        self.endInsertRows()

    def set_dark(self, dark: bool) -> None:
        self.dark = dark
        if self.line_index.count:
            self.dataChanged.emit(
                self.index(0, 3),
                self.index(self.line_index.count - 1, 3),
                [Qt.ForegroundRole],
            )
