import time

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from vlog.resource_metrics import ResourceSample, ResourceSeries
from vlog.ui.resource_panel import ResourceChart


def make_series(n=5100):
    series = ResourceSeries()
    base = 1_796_725_200_000
    for i in range(n):
        cpu = 20.0 + (i % 60)
        mem = 40.0 + (i % 30)
        series.add(
            ResourceSample(
                line_no=i + 1,
                offset=(i + 1) * 10,
                pc_ms=base + i * 3_000,
                dev_sec=1_796_719_000 + i * 3,
                text="",
                cpu_fields={"user": cpu, "idle": 100 - cpu},
                cpu_busy=cpu,
                mem_bytes={"total": 1_000_000, "used": 500_000},
                mem_used=500_000,
                mem_used_pct=mem,
                mem_units_known=True,
            )
        )
    return series


def test_large_chart_build_and_paint_are_cached():
    app = QApplication.instance() or QApplication([])
    series = make_series()
    chart = ResourceChart()
    chart.resize(900, 240)
    chart.show()
    app.processEvents()

    started = time.perf_counter()
    chart.set_series(series)
    app.processEvents()
    first_build = time.perf_counter() - started

    started = time.perf_counter()
    chart.set_series(series)
    second_build = time.perf_counter() - started

    started = time.perf_counter()
    chart.grab()
    paint_s = time.perf_counter() - started

    assert chart.time_basis() == "PC 时间"
    assert chart._full_range()[1] > chart._full_range()[0]
    assert first_build < 1.0
    assert second_build < 0.05
    assert paint_s < 0.5
    chart.close()


def test_large_chart_mouse_move_does_not_sort_or_rebuild():
    app = QApplication.instance() or QApplication([])
    series = make_series(3200)
    chart = ResourceChart()
    chart.resize(900, 240)
    chart.show()
    chart.set_series(series)
    app.processEvents()
    revision = chart._cache_revision

    started = time.perf_counter()
    for i in range(100):
        x = 80 + (i % 700)
        event = QMouseEvent(
            QEvent.MouseMove,
            QPointF(x, 100),
            QPointF(x, 100),
            Qt.NoButton,
            Qt.NoButton,
            Qt.NoModifier,
        )
        QApplication.sendEvent(chart, event)
    app.processEvents()
    elapsed = time.perf_counter() - started

    assert chart._cache_revision == revision
    assert elapsed < 1.0
    chart.close()
