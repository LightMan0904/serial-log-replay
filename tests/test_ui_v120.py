import csv
import os
import time

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from vlog.resource_metrics import ResourceTracker
from vlog.ui.main_window import MainWindow
from vlog.ui.resource_panel import ResourceChart, ResourcePanel


def wait_until(app, cond, timeout=20.0):
    start = time.time()
    while time.time() - start < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def make_window(monkeypatch):
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: {})
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    w = MainWindow()
    w.resize(1400, 860)
    w.show()
    return app, w


def write_resource_log(tmp_path):
    path = tmp_path / "2026-12-07-163317_resource_demo.log"
    lines = []
    for i in range(12):
        lines.append(
            f"[16:33:{17 + i:02d}:950]2026-12-07 10:00:{5 + i:02d} INFO  "
            f":[1462][6800] cpu: USER={3.4 + i}, SYS=7.1, WAIT={42.9 - i}, "
            f"IDLE=46.6, SIRQ=0.0 -- PrintfSystemInfo 506/194"
        )
        lines.append(
            f"[16:33:{17 + i:02d}:951]Temp -1 epoll fd 11 thcnt 12 snap 0 "
            f"ins 73 RTOL(kb):356872 FREE(kb):{192980 + i * 1000} "
            f"BUFF(kb):23896 CACHE(kb):55528"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def open_resource(app, w, path):
    w.open_path(path)
    assert wait_until(app, lambda: w.index is not None and w.index.count > 0)
    assert wait_until(
        app, lambda: w.resource_scan_worker is None and w.resources.samples
    )


def test_chart_zoom_labels_and_reset(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        tracker = ResourceTracker()
        for i in range(30):
            line = i * 2 + 1
            tracker.feed(
                "cpu: USER=10, SYS=5, IDLE=80",
                pc_ms=100000 + i * 1000,
                line_no=line,
            )
            tracker.feed(
                "MemTotal: 100000 kB MemFree: 50000 kB",
                pc_ms=100000 + i * 1000,
                line_no=line + 1,
            )
        panel = ResourcePanel()
        panel.resize(1000, 320)
        panel.show()
        app.processEvents()
        panel.set_series(tracker.series)
        app.processEvents()
        chart = panel.chart
        assert chart.legend_labels() == (
            "CPU 使用率（忙时）",
            "内存使用率（应用占用）",
        )
        assert chart.view_span() == 1.0
        event = QWheelEvent(
            QPointF(500, 120),
            QPointF(500, 120),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.NoButton,
            Qt.ControlModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(chart, event)
        app.processEvents()
        assert chart.view_span() < 1.0
        chart.reset_view()
        assert chart.view_span() == 1.0
        panel.close()
    finally:
        w._stop_all()
        w.close()


def test_resource_panel_splitter_and_export(monkeypatch, tmp_path):
    app, w = make_window(monkeypatch)
    try:
        open_resource(app, w, write_resource_log(tmp_path))
        w._show_resource_panel()
        app.processEvents()
        assert w.resource_panel.height() >= 150
        w.workspace_split.setSizes([500, 300])
        app.processEvents()
        assert w.resource_panel.height() > 200
        w._hide_resource_panel()
        w._show_resource_panel()
        app.processEvents()
        assert w.resource_panel.isVisible()

        csv_path = tmp_path / "resources.csv"
        md_path = tmp_path / "report.md"
        png_path = tmp_path / "trend.png"

        def fake_dialog(parent, title, *args, **kwargs):
            if "资源占用" in title:
                return str(csv_path), ""
            if "趋势图" in title:
                return str(png_path), ""
            return str(md_path), ""

        monkeypatch.setattr(
            "vlog.ui.main_window.QFileDialog.getSaveFileName",
            staticmethod(fake_dialog),
        )
        w.export_resources_csv()
        app.processEvents()
        assert csv_path.exists() and csv_path.stat().st_size > 0
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        assert "CPU使用率(%)" in rows[0]
        assert "应用占用(%)" in rows[0]
        assert len(rows) > 1
        w._notice_dialog.close()

        w.export_markdown()
        app.processEvents()
        text = md_path.read_text(encoding="utf-8")
        assert "## 资源占用" in text
        assert "当前使用率" in text
        w._notice_dialog.close()

        w.export_resource_chart_png()
        app.processEvents()
        assert png_path.exists() and png_path.stat().st_size > 0
        w._notice_dialog.close()
    finally:
        w._stop_all()
        w.close()
