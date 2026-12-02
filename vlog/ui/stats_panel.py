"""Right-hand fixed statistics cards."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..parser import fmt_dev, fmt_pc


def _short_time(pc_ms: Optional[int]) -> str:
    if not pc_ms:
        return "-"
    s = fmt_pc(pc_ms)
    return s[5:19] if len(s) >= 19 else s


def _stat_time(pc_ms: Optional[int], dev_sec: Optional[int] = None) -> str:
    """Device time when known (the user's evidence clock), else ~PC estimate."""
    if dev_sec:
        s = fmt_dev(dev_sec, True)
        return s[5:19] if len(s) >= 19 else s
    if pc_ms:
        return "~" + _short_time(pc_ms)
    return "-"


def _dur(ms: Optional[int]) -> str:
    if ms is None:
        return "-"
    s = ms / 1000.0
    if s < 90:
        return f"{s:.1f}s"
    if s < 3600:
        return f"{s/60:.1f}m"
    return f"{s/3600:.1f}h"


class Card(QFrame):
    link = Signal(str)
    session = Signal(object)

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._title = QLabel(title)
        self._title.setObjectName("cardTitle")
        self._count = QLabel("0")
        self._count.setObjectName("cardCount")
        self._sub = QLabel("")
        self._sub.setObjectName("cardSub")
        self._sub.setWordWrap(True)
        self._list = QListWidget()
        self._list.setMaximumHeight(128)
        self._list.setUniformItemSizes(False)
        self._list.setWordWrap(True)
        self._list.setTextElideMode(Qt.ElideRight)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setSelectionMode(QListWidget.NoSelection)
        self._list.setFocusPolicy(Qt.NoFocus)
        self._list.itemClicked.connect(self._on_item)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self._title)
        top.addStretch(1)
        top.addWidget(self._count)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(2)
        lay.addLayout(top)
        lay.addWidget(self._sub)
        lay.addWidget(self._list)

    def set_data(self, count, sub: str, lines: list[tuple[str, object]]):
        self._count.setText(str(count))
        self._sub.setText(sub)
        self._list.clear()
        for text, payload in lines:
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, payload)
            item.setToolTip(text)
            self._list.addItem(item)
        self._list.setVisible(bool(lines))

    def _on_item(self, item: QListWidgetItem):
        payload = item.data(Qt.UserRole)
        if isinstance(payload, str) and payload:
            self.link.emit(payload)
        elif payload is not None:
            self.session.emit(payload)


class StatsPanel(QScrollArea):
    filter_requested = Signal(str)
    session_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumWidth(330)
        inner = QWidget()
        self.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        self.boot = self._add(lay, "设备运行")
        self.record = self._add(lay, "录像")
        self.alarm = self._add(lay, "主动安全告警")
        self.upload = self._add(lay, "附件上传")
        self.net = self._add(lay, "网络")
        self.storage = self._add(lay, "存储")
        self.gps = self._add(lay, "定位")
        self.platform = self._add(lay, "平台媒体（实验）")
        lay.addStretch(1)

    def _add(self, lay: QVBoxLayout, title: str) -> Card:
        card = Card(title)
        card.link.connect(self.filter_requested.emit)
        card.session.connect(self.session_requested.emit)
        lay.addWidget(card)
        return card

    # ------------------------------------------------------------------
    def update_snapshot(self, s: dict) -> None:
        boots = s.get("boots") or []
        boot_lines = []
        for b in boots[:3]:
            state = "正常关机" if b.graceful else ("进行中" if not b.end_pc else "无关机标记")
            boot_lines.append(
                (
                    f"{_stat_time(b.start_pc, b.start_dev)} → {_stat_time(b.end_pc, b.end_dev)} "
                    f"{_dur(b.uptime_ms)} {state}",
                    "event:lifecycle",
                )
            )
        self.boot.set_data(
            s.get("boot_count", 0),
            f"{s.get('boot_attempts', 0)} 次引导 / 正常关机 {s.get('graceful_count', 0)}",
            boot_lines,
        )

        rec_lines = []
        for r in (s.get("records") or [])[:3]:
            rec_lines.append(
                (
                    f"{_stat_time(r.start_pc, r.start_dev)} → {_stat_time(r.end_pc, r.end_dev)} "
                    f"{_dur(r.duration_ms)} {r.end_reason or '进行中'}",
                    "event:record",
                )
            )
        self.record.set_data(
            s.get("record_state", "未知"),
            f"启动命令 {s.get('record_start_count',0)} / 确认 {s.get('record_confirm_count',0)} / "
            f"停止命令 {s.get('record_stop_count',0)}",
            rec_lines,
        )

        types = s.get("alarm_types") or {}
        type_names = s.get("alarm_type_names") or {}
        alarm_lines = []
        for tid, cnt in sorted(types.items(), key=lambda kv: -kv[1])[:5]:
            name = type_names.get(tid, "") or tid
            alarm_lines.append((f"{name} ×{cnt}", f"event:alarm {name}" if name != tid else "event:alarm"))
        self.alarm.set_data(
            s.get("alarm_count", 0),
            f"原始触发行 {s.get('alarm_raw_count',0)}；类型按 'Evt=' 去重",
            alarm_lines,
        )

        up_lines = [
            (f"列表 {s.get('upload_list_sends',0)} 发 / {s.get('upload_list_rsps',0)} 应答", "event:upload"),
            (f"信息 {s.get('upload_info_sends',0)} 发 / {s.get('upload_info_rsps',0)} 应答", "event:upload"),
            (
                f"数据完成 {s.get('upload_data_end',0)} / 平台确认 {s.get('upload_over_ok',0)}"
                f" / 重传 {s.get('upload_retrans',0)}",
                "event:upload",
            ),
            (
                f"阻塞 {s.get('upload_net_busy',0)} / EAGAIN {s.get('upload_eagain',0)}",
                "event:upload",
            ),
            (
                f"大小不一致 {s.get('upload_size_mismatch',0)} / 文件记录 {s.get('upload_files_unique',0)}",
                "event:upload",
            ),
        ]
        for sess in (s.get("uploads") or [])[:3]:
            up_lines.append(
                (
                    f"{_stat_time(sess.start_pc, sess.start_dev)} → "
                    f"{_stat_time(sess.end_pc, sess.end_dev)} {_dur(sess.duration_ms)} "
                    f"{len(sess.files)}文件/确认{sess.over_ok} "
                    f"{sess.status}"
                    + (f" 阻塞{sess.net_busy}" if sess.net_busy else ""),
                    sess,
                )
            )
        self.upload.set_data(
            s.get("upload_count", 0),
            f"完成 {s.get('upload_complete',0)} / 未完成 {s.get('upload_incomplete',0)}",
            up_lines,
        )

        net_lines = []
        for n in (s.get("nets") or [])[:3]:
            net_lines.append(
                (
                    f"{_stat_time(n.up_pc, n.up_dev)} {n.ip or '-'} {_dur(n.up_ms)}",
                    "event:network",
                )
            )
        self.net.set_data(
            s.get("net_state", "未知"),
            f"上线 {s.get('net_up',0)} / 断线 {s.get('net_down',0)}"
            f" / 累计断网 {_dur(s.get('net_down_total_ms'))}",
            net_lines,
        )

        sd = s.get("sd_state") or {}
        sd_text = " ".join(f"{k}:{v}" for k, v in sd.items()) or "SD 未记录"
        st_lines = []
        for e in (s.get("storage") or [])[:3]:
            st_lines.append(
                (f"{_stat_time(e.pc_ms, e.dev_sec)} {e.kind} {e.detail[:40]}", "event:storage")
            )
        self.storage.set_data(
            f"{s.get('sd_mounts',0)} 挂载",
            f"{sd_text}；U盘 {'已挂载' if s.get('udisk_mounted') else '未挂载'}"
            f"（{s.get('udisk_mounts',0)} 次）",
            st_lines,
        )

        gps_lines = []
        for g in (s.get("gps") or [])[:3]:
            gps_lines.append(
                (
                    f"{_stat_time(g.lost_pc, g.lost_dev)} 丢失 {g.dur_s}s"
                    f"{'' if g.restored else '（未恢复）'}",
                    "event:gps",
                )
            )
        self.gps.set_data(
            s.get("gps_state", "未知"),
            f"丢失 {s.get('gps_lost',0)} / 恢复 {s.get('gps_back',0)}"
            f" / 累计 {s.get('gps_lost_total_s',0)}s",
            gps_lines,
        )

        plat_lines = [
            (f"媒体检索 {s.get('dxr_count',0)} 次 {s.get('dxr_out_types',{})}", "event:platform"),
            (f"5B 查询 {s.get('query_count',0)} / {s.get('query_lines',0)} 行", "event:platform"),
            (f"取流 {s.get('fetch_start',0)} 开始 / {s.get('fetch_end',0)} 完成", "event:platform"),
        ]
        self.platform.set_data(
            s.get("dxr_count", 0),
            "语义待开发确认，仅作线索",
            plat_lines,
        )
