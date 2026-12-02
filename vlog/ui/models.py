"""Qt table model for search/event hits."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from ..parser import fmt_dev, fmt_pc
from ..search import Hit
from .labels import level_label

GROUP_LABEL = {
    "lifecycle": "设备",
    "record": "录像",
    "alarm": "告警",
    "upload": "上传",
    "network": "网络",
    "storage": "存储",
    "gps": "定位",
    "platform": "平台",
}

COLUMNS = ["行号", "设备时间", "电脑时间", "级别", "事件", "内容"]


class HitModel(QAbstractTableModel):
    def __init__(self, dark: bool = True, parent=None):
        super().__init__(parent)
        self.hits: list[Hit] = []
        self.dark = dark

    # -- Qt API ---------------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.hits)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return COLUMNS[section]
        return str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        h = self.hits[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return str(h.line_no)
            if col == 1:
                if h.dev_valid and h.dev_sec:
                    return fmt_dev(h.dev_sec, True)
                if h.dev_est:
                    return "~" + fmt_dev(h.dev_est, True)[5:19]
                if h.pc_ms:
                    return "~" + fmt_pc(h.pc_ms)[5:19]
                return "-"
            if col == 2:
                return fmt_pc(h.pc_ms)[5:23] if h.pc_ms else "-"
            if col == 3:
                return level_label(h.level)
            if col == 4:
                return " ".join(GROUP_LABEL.get(g, g) for g in h.groups)
            return h.snippet
        if role == Qt.ToolTipRole:
            if h.dev_valid and h.dev_sec:
                dev = fmt_dev(h.dev_sec, True)
            elif h.dev_est:
                dev = "~" + fmt_dev(h.dev_est, True) + "（按电脑时间估算）"
            elif h.pc_ms:
                dev = "无设备时间（电脑时间估算 " + fmt_pc(h.pc_ms) + "）"
            else:
                dev = "无设备时间"
            pc = fmt_pc(h.pc_ms) if h.pc_ms else "-"
            extra = ""
            if h.pc_raw and h.pc_kind and h.pc_kind != "time":
                extra = f"\n原始录制时间戳：{h.pc_raw}"
            if h.time_note:
                extra += f"\n{h.time_note}"
            return f"电脑时间：{pc}\n设备时间：{dev}{extra}\n{h.snippet}"
        if role == Qt.TextAlignmentRole:
            if col in (0,):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if h.level == "ERROR":
                return QColor("#e05a5a")
            if h.level == "WARN":
                return QColor("#d8a13a" if self.dark else "#a86a00")
            if h.level == "EVENT":
                return QColor("#4c9aff")
        return None

    # -- model helpers ---------------------------------------------------
    def hit_at(self, row: int) -> Hit | None:
        if 0 <= row < len(self.hits):
            return self.hits[row]
        return None

    def set_hits(self, hits: list[Hit]) -> None:
        self.beginResetModel()
        self.hits = list(hits)
        self.endResetModel()

    def clear(self) -> None:
        self.set_hits([])

    def append_hits(self, hits: list[Hit]) -> None:
        if not hits:
            return
        start = len(self.hits)
        self.beginInsertRows(QModelIndex(), start, start + len(hits) - 1)
        self.hits.extend(hits)
        self.endInsertRows()

    def set_dark(self, dark: bool) -> None:
        self.dark = dark
        if self.hits:
            self.dataChanged.emit(
                self.index(0, 3), self.index(len(self.hits) - 1, 3), [Qt.ForegroundRole]
            )
