import os
import time

from PySide6.QtWidgets import QApplication

from vlog.ui.main_window import MainWindow
from vlog.ui.resource_panel import ResourceDetailsDialog, ResourcePanel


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
    for i in range(8):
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


def test_resource_panel_status_and_layout(monkeypatch, tmp_path):
    app, w = make_window(monkeypatch)
    try:
        path = write_resource_log(tmp_path)
        w.open_path(path)
        assert wait_until(app, lambda: w.index is not None and w.index.count > 0)
        assert wait_until(
            app,
            lambda: w.resource_scan_worker is None and w.resources.samples,
        )
        assert "CPU" in w.resource_btn.text()
        assert "内存" in w.resource_btn.text()
        assert not w.resource_panel.isVisible()

        w._show_resource_panel()
        app.processEvents()
        assert w.resource_panel.isVisible()
        assert w.resource_panel.height() >= 150
        assert w.workspace_split is not None
        assert "使用率" in w.resource_panel.summary.text()
        assert "剩余" in w.resource_panel.summary.text()
        assert "CPU" in w.resource_panel.summary.text()
        assert len(w.resource_panel.chart.series.samples) > 0

        details = ResourceDetailsDialog(w.resources, w.resource_panel)
        details.show()
        app.processEvents()
        assert details.table.rowCount() > 0
        details.close()
        w._hide_resource_panel()
        assert not w.resource_panel.isVisible()
    finally:
        w._stop_all()
        w.close()


def test_resource_no_data_state(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        assert w.resource_btn.text() == "资源 --"
        assert not w.resource_btn.isEnabled()
        w._show_resource_panel()
        app.processEvents()
        assert w.resource_panel.isVisible()
        assert "未识别" in w.resource_panel.summary.text()
    finally:
        w._stop_all()
        w.close()


def test_resource_series_tracker_live_feed():
    from vlog.resource_metrics import ResourceTracker

    tracker = ResourceTracker()
    assert tracker.feed(
        "cpu: USER=10, SYS=20, IDLE=70", pc_ms=1000, line_no=1
    )
    assert tracker.series.cpu_peak == 30.0
    assert tracker.feed(
        "MemTotal: 1000 kB MemFree: 400 kB", pc_ms=2000, line_no=2
    )
    assert tracker.series.mem_peak == 60.0
