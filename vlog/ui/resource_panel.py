"""Bottom resource panel and trend chart for CPU/memory samples."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..parser import fmt_dev, fmt_pc
from ..resource_metrics import ResourceSample, ResourceSeries, format_bytes
from .theme import colors

_CPU_LABELS = {
    "user": "USER",
    "sys": "SYS",
    "wait": "WAIT",
    "idle": "IDLE",
    "sirq": "SIRQ",
    "softirq": "SOFTIRQ",
    "irq": "IRQ",
    "nice": "NICE",
    "steal": "STEAL",
}


def _sample_time(sample: ResourceSample) -> str:
    if sample.pc_ms:
        return fmt_pc(sample.pc_ms)
    if sample.dev_sec:
        return fmt_dev(sample.dev_sec, True)
    return f"行 {sample.line_no}"


class ResourceChart(QWidget):
    zoom_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.series = ResourceSeries()
        self.dark = True
        self._view_start = 0.0
        self._view_end = 1.0
        self._drag_x = None
        self._drag_view = None
        self._hover_x = None
        self.setMinimumHeight(140)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_series(self, series: ResourceSeries):
        self.series = series or ResourceSeries()
        if not self._points("cpu_busy") and not self._points("mem_used_pct"):
            self._view_start, self._view_end = 0.0, 1.0
        self._clamp_view()
        self.update()

    def set_dark(self, dark: bool):
        self.dark = bool(dark)
        self.update()

    def reset_view(self):
        self._view_start, self._view_end = 0.0, 1.0
        self.zoom_changed.emit(100)
        self.update()

    def view_span(self) -> float:
        return max(0.0, self._view_end - self._view_start)

    def legend_labels(self):
        return ("CPU 使用率（忙时）", "内存使用率（应用占用）")

    def _points(self, attr: str):
        out = []
        for sample in self.series.samples:
            y = getattr(sample, attr)
            if y is None:
                continue
            x = sample.pc_ms or (
                sample.dev_sec * 1000 if sample.dev_sec else sample.line_no
            )
            out.append((x, float(y)))
        return out

    @staticmethod
    def _thin(points: list[tuple[float, float]], limit: int = 2500):
        if len(points) <= limit:
            return points
        step = max(1, len(points) // limit)
        out = points[::step]
        if out[-1] != points[-1]:
            out.append(points[-1])
        return out

    def _full_range(self):
        points = self._points("cpu_busy") + self._points("mem_used_pct")
        if not points:
            return None
        xs = [x for x, _ in points]
        lo, hi = min(xs), max(xs)
        if hi <= lo:
            hi = lo + 1
        return lo, hi

    def _visible_range(self):
        full = self._full_range()
        if full is None:
            return None
        lo, hi = full
        span = hi - lo
        return lo + span * self._view_start, lo + span * self._view_end

    def _clamp_view(self):
        self._view_start = max(0.0, min(1.0, self._view_start))
        self._view_end = max(0.0, min(1.0, self._view_end))
        if self._view_end - self._view_start < 0.01:
            self._view_start, self._view_end = 0.0, 1.0
        if self._view_end <= self._view_start:
            self._view_start, self._view_end = 0.0, 1.0

    def _plot_rect(self):
        rect = self.rect().adjusted(0, 0, -1, -1)
        left, top, right, bottom = 42, 38, self.width() - 12, self.height() - 24
        plot = rect.adjusted(
            left, top, -(self.width() - right), -(self.height() - bottom)
        )
        return plot

    def _apply_zoom(self, pivot_frac: float, factor: float):
        old_span = max(0.01, self.view_span())
        new_span = max(0.01, min(1.0, old_span * factor))
        if new_span >= 0.999:
            self.reset_view()
            return
        pivot = self._view_start + max(0.0, min(1.0, pivot_frac)) * old_span
        new_start = pivot - (pivot - self._view_start) * (new_span / old_span)
        new_start = max(0.0, min(1.0 - new_span, new_start))
        self._view_start = new_start
        self._view_end = new_start + new_span
        self.zoom_changed.emit(int(round(new_span * 100)))
        self.update()

    def wheelEvent(self, event):
        if not (event.modifiers() & Qt.ControlModifier):
            super().wheelEvent(event)
            return
        if not self._full_range():
            event.accept()
            return
        plot = self._plot_rect()
        if plot.width() <= 1:
            return
        px = max(plot.left(), min(plot.right(), event.position().x()))
        pivot_frac = (px - plot.left()) / max(1, plot.width())
        delta = event.angleDelta().y() or event.angleDelta().x()
        if not delta:
            event.accept()
            return
        self._apply_zoom(pivot_frac, 0.8 if delta > 0 else 1.25)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._full_range():
            self._drag_x = event.position().x()
            self._drag_view = (self._view_start, self._view_end)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_x is not None and self._drag_view is not None:
            plot = self._plot_rect()
            span = self._drag_view[1] - self._drag_view[0]
            dx = event.position().x() - self._drag_x
            delta = -dx / max(1, plot.width()) * span
            start = max(0.0, min(1.0 - span, self._drag_view[0] + delta))
            self._view_start, self._view_end = start, start + span
            self.zoom_changed.emit(int(round(span * 100)))
            self.update()
            event.accept()
            return
        self._hover_x = event.position().x()
        sample = self._nearest_sample(self._hover_x)
        if sample is not None:
            QToolTip.showText(
                event.globalPosition().toPoint(), self._tooltip_text(sample), self
            )
        else:
            QToolTip.hideText()
        self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_x is not None:
            self._drag_x = None
            self._drag_view = None
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_0 and event.modifiers() & Qt.ControlModifier:
            self.reset_view()
            event.accept()
            return
        super().keyPressEvent(event)

    def _nearest_sample(self, px: float):
        visible = self._visible_range()
        if visible is None:
            return None
        plot = self._plot_rect()
        if plot.width() <= 0:
            return None
        frac = max(0.0, min(1.0, (px - plot.left()) / plot.width()))
        x = visible[0] + frac * (visible[1] - visible[0])
        candidates = []
        for sample in self.series.samples:
            if sample.pc_ms:
                sx = sample.pc_ms
            elif sample.dev_sec:
                sx = sample.dev_sec * 1000
            else:
                sx = sample.line_no
            candidates.append((abs(sx - x), sample))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    @staticmethod
    def _tooltip_text(sample: ResourceSample) -> str:
        when = _sample_time(sample)
        lines = [when]
        if sample.cpu_busy is not None:
            lines.append(
                f"CPU 使用率：{sample.cpu_busy:.1f}%（剩余 {100 - sample.cpu_busy:.1f}%）"
            )
        if sample.mem_used_pct is not None:
            lines.append(
                f"内存应用占用：{sample.mem_used_pct:.1f}%（剩余 {100 - sample.mem_used_pct:.1f}%）"
            )
        total = sample.mem_bytes.get("total")
        if total:
            lines.append(f"内存总量：{format_bytes(total)}")
        return "\n".join(lines)

    def _format_x(self, value: float, span: float) -> str:
        if value > 1_000_000_000_000:
            return fmt_pc(int(value))[11:19] if span < 3_600_000 else fmt_pc(int(value))[5:16]
        return f"{value:.0f}"

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = colors(self.dark)
        rect = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(rect, QColor(c["panel"]))
        plot = self._plot_rect()
        if plot.width() < 20 or plot.height() < 20:
            return
        cpu = self._points("cpu_busy")
        mem = self._points("mem_used_pct")
        visible = self._visible_range()
        grid = QColor(c["border"])
        muted = QColor(c["muted"])
        text = QColor(c["text"])
        p.setFont(QFont("Microsoft YaHei UI", 8))
        plot_height = plot.height()
        if plot_height >= 180:
            tick_step = 10
        elif plot_height >= 100:
            tick_step = 25
        else:
            tick_step = 50
        tick_values = list(range(0, 101, tick_step))
        for value in tick_values:
            y = plot.bottom() - int(plot.height() * value / 100)
            p.setPen(QPen(grid, 1, Qt.DashLine))
            p.drawLine(plot.left(), y, plot.right(), y)
            p.setPen(muted)
            p.drawText(
                0,
                y - 8,
                plot.left() - 6,
                16,
                Qt.AlignRight | Qt.AlignVCenter,
                f"{value}%",
            )
        if visible is None:
            p.setPen(muted)
            p.drawText(plot, Qt.AlignCenter, "未识别到资源占用日志")
            return

        xmin, xmax = visible
        span = xmax - xmin
        if span <= 0:
            span = 1

        def map_xy(x, y):
            px = plot.left() + (x - xmin) / span * plot.width()
            py = plot.bottom() - y / 100.0 * plot.height()
            return px, py

        # Legend is laid out in two distinct positions (and wraps if narrow).
        fm = QFontMetrics(self.font())
        labels = list(self.legend_labels())
        if 16 + fm.horizontalAdvance(labels[0]) + 18 + 16 + fm.horizontalAdvance(labels[1]) > plot.width() - 8:
            labels = ["CPU 使用率", "内存使用率"]
        x = plot.left() + 4
        legend_y = 14
        for idx, (label, color) in enumerate(
            ((labels[0], c["accent"]), (labels[1], c["ok"]))
        ):
            needed = 16 + fm.horizontalAdvance(label)
            if idx == 1 and x + needed > plot.right() - 2:
                x = plot.left() + 4
                legend_y = 30
            p.setPen(QPen(QColor(color), 2))
            p.drawLine(x, legend_y - 3, x + 12, legend_y - 3)
            p.setPen(text)
            p.drawText(x + 16, legend_y + 1, label)
            x += needed + 18

        def visible_points(points):
            return [pt for pt in points if xmin <= pt[0] <= xmax]

        cpu_vis = self._thin(visible_points(cpu))
        mem_vis = self._thin(visible_points(mem))
        for points, color in ((cpu_vis, c["accent"]), (mem_vis, c["ok"])):
            if not points:
                continue
            p.setPen(QPen(QColor(color), 2))
            last = None
            for x, y in points:
                px, py = map_xy(x, y)
                if last is not None:
                    p.drawLine(int(last[0]), int(last[1]), int(px), int(py))
                last = (px, py)
            # Show individual samples when the visible set is small enough.
            if len(points) <= 160:
                p.setBrush(QColor(color))
                p.setPen(Qt.NoPen)
                for x, y in points:
                    px, py = map_xy(x, y)
                    p.drawEllipse(int(px) - 2, int(py) - 2, 4, 4)
                p.setBrush(Qt.NoBrush)

        p.setPen(muted)
        p.drawText(plot.left(), self.height() - 6, self._format_x(xmin, span))
        end_text = self._format_x(xmax, span)
        p.drawText(plot.right() - fm.horizontalAdvance(end_text), self.height() - 6, end_text)

        if self._hover_x is not None and plot.left() <= self._hover_x <= plot.right():
            p.setPen(QPen(QColor(c["accent"]), 1, Qt.DashLine))
            p.drawLine(int(self._hover_x), plot.top(), int(self._hover_x), plot.bottom())

class ResourceDetailsDialog(QDialog):
    sample_activated = Signal(object)

    def __init__(self, series: ResourceSeries = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("资源明细")
        self.setObjectName("resourceDetailsDialog")
        self.resize(820, 480)
        self.series = series or ResourceSeries()
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("resourceTable")
        self.table.setHorizontalHeaderLabels(
            ["时间", "行号", "CPU使用率%", "内存使用率%", "关键字段"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnWidth(0, 190)
        self.table.setColumnWidth(1, 65)
        self.table.setColumnWidth(2, 70)
        self.table.setColumnWidth(3, 70)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self._activate_row)
        self._rows: list[ResourceSample] = []
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.set_series(self.series)

    def set_series(self, series: ResourceSeries):
        self.series = series or ResourceSeries()
        rows = list(reversed(self.series.samples))[:300]
        self._rows = rows
        self.table.setRowCount(len(rows))
        for i, sample in enumerate(rows):
            values = [
                _sample_time(sample),
                str(sample.line_no),
                f"{sample.cpu_busy:.1f}" if sample.cpu_busy is not None else "-",
                f"{sample.mem_used_pct:.1f}" if sample.mem_used_pct is not None else "-",
                self._fields_text(sample),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, col, item)

    @staticmethod
    def _fields_text(sample: ResourceSample) -> str:
        parts = []
        for key, value in sample.cpu_fields.items():
            parts.append(f"{_CPU_LABELS.get(key, key)} {value:g}")
        for key, value in sample.mem_bytes.items():
            parts.append(f"{key.upper()} {format_bytes(value)}")
        return " / ".join(parts[:8])

    def _activate_row(self, row, _col):
        if 0 <= row < len(self._rows):
            self.sample_activated.emit(self._rows[row])


class ResourcePanel(QFrame):
    close_requested = Signal()
    sample_activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("resourcePanel")
        self.series = ResourceSeries()
        self.dark = True
        self._details: Optional[ResourceDetailsDialog] = None

        title = QLabel("资源占用")
        title.setObjectName("sectionTitle")
        self.scope = QLabel("全日志")
        self.scope.setObjectName("resourceScope")
        self.cpu_chip = QLabel("CPU --")
        self.cpu_chip.setObjectName("resourceChip")
        self.mem_chip = QLabel("内存 --")
        self.mem_chip.setObjectName("resourceChip")
        self.zoom_label = QLabel("范围 100%")
        self.zoom_label.setObjectName("resourceScope")
        self.reset_btn = QToolButton()
        self.reset_btn.setText("复位")
        self.reset_btn.setToolTip("恢复资源图表全量时间范围")
        self.details_btn = QToolButton()
        self.details_btn.setText("明细…")
        self.details_btn.clicked.connect(self._open_details)
        self.close_btn = QToolButton()
        self.close_btn.setText("收起")
        self.close_btn.clicked.connect(self.close_requested.emit)
        head = QHBoxLayout()
        head.setContentsMargins(10, 4, 10, 2)
        head.setSpacing(10)
        head.addWidget(title)
        head.addWidget(self.scope)
        head.addWidget(self.cpu_chip)
        head.addWidget(self.mem_chip)
        head.addWidget(self.zoom_label)
        head.addStretch(1)
        head.addWidget(self.details_btn)
        head.addWidget(self.reset_btn)
        head.addWidget(self.close_btn)

        self.chart = ResourceChart()
        self.chart.zoom_changed.connect(
            lambda pct: self.zoom_label.setText(f"范围 {pct}%")
        )
        self.reset_btn.clicked.connect(self.chart.reset_view)
        self.setMinimumHeight(170)
        self.summary = QLabel("")
        self.summary.setObjectName("resourceSummary")
        self.summary.setWordWrap(True)
        self.summary.setMinimumWidth(250)
        self.summary.setMaximumWidth(320)
        body = QHBoxLayout()
        body.setContentsMargins(10, 2, 10, 4)
        body.addWidget(self.chart, 1)
        body.addWidget(self.summary)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(head)
        lay.addLayout(body, 1)
        self.set_scanning(False)

    def set_dark(self, dark: bool):
        self.dark = bool(dark)
        self.chart.set_dark(dark)

    def set_scanning(self, scanning: bool):
        self.scope.setText("分析中" if scanning else "全日志")
        self.details_btn.setEnabled(bool(self.series.samples))
        if scanning:
            self.cpu_chip.setText("CPU 分析中")
            self.mem_chip.setText("内存 分析中")
            self.summary.setText("正在分析日志中的 CPU / 内存占用…")

    def set_series(self, series: ResourceSeries, scope: str = "全日志"):
        self.series = series or ResourceSeries()
        self.scope.setText(scope)
        self.chart.set_series(self.series)
        self.details_btn.setEnabled(bool(self.series.samples))
        if not self.series.has_cpu and not self.series.has_memory:
            self.cpu_chip.setText("CPU --")
            self.mem_chip.setText("内存 --")
            self.summary.setText("未识别到资源占用日志。")
            return

        latest_cpu = self.series.latest_cpu_sample
        latest_mem = self.series.latest_mem_sample
        self.cpu_chip.setText(
            f"CPU 使用率 {latest_cpu.cpu_busy:.1f}%"
            if latest_cpu and latest_cpu.cpu_busy is not None
            else "CPU --"
        )
        self.mem_chip.setText(
            f"内存使用率 {latest_mem.mem_used_pct:.1f}%"
            if latest_mem and latest_mem.mem_used_pct is not None
            else "内存 --"
        )
        lines = []
        if latest_cpu and latest_cpu.cpu_busy is not None:
            breakdown = " / ".join(
                f"{_CPU_LABELS.get(k, k)} {v:g}"
                for k, v in latest_cpu.cpu_fields.items()
            )
            lines.append(
                f"CPU 当前使用率 {latest_cpu.cpu_busy:.1f}%"
                f"（剩余 {100 - latest_cpu.cpu_busy:.1f}%）"
            )
            if breakdown:
                lines.append(breakdown)
            if self.series.cpu_peak is not None:
                lines.append(
                    f"CPU 峰值 {self.series.cpu_peak:.1f}%"
                    f" / 平均 {self.series.avg_cpu:.1f}%"
                )
        if latest_mem and (
            latest_mem.mem_bytes or latest_mem.mem_used_pct is not None
        ):
            if latest_mem.mem_used_pct is not None:
                lines.append(
                    f"内存应用占用 {latest_mem.mem_used_pct:.1f}%"
                    f"（剩余 {100 - latest_mem.mem_used_pct:.1f}%）"
                )
            for key in ("total", "free", "buffers", "cache"):
                if key in latest_mem.mem_bytes:
                    lines.append(f"{key.upper()} {format_bytes(latest_mem.mem_bytes[key])}")
            if self.series.mem_peak is not None:
                lines.append(
                    f"内存峰值 {self.series.mem_peak:.1f}%"
                    f" / 平均 {self.series.avg_mem:.1f}%"
                )
        if self.series.samples:
            lines.append(f"采样 {len(self.series.samples)} 条")
        self.summary.setText("\n".join(lines) if lines else "未识别到资源占用日志。")

    def _open_details(self):
        if self._details is None:
            self._details = ResourceDetailsDialog(self.series, self)
            self._details.sample_activated.connect(self.sample_activated.emit)
        else:
            self._details.set_series(self.series)
        self._details.show()
        self._details.raise_()
        self._details.activateWindow()
