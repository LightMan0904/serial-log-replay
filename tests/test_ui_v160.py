import time

from PySide6.QtWidgets import QApplication

from vlog.source import LogSource
from vlog.ui.main_window import MainWindow


def wait_until(app, cond, timeout=20.0):
    start = time.time()
    while time.time() - start < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def append_resource_lines(path, start=1, cpu=10):
    with open(path, "a", encoding="utf-8") as f:
        for i in range(start, start + 3):
            f.write(
                f"[10:00:{i:02d}:000]2026-12-02 10:00:{i:02d} INFO  "
                f":[1][{i}] cpu: USER={cpu + i}, SYS=5, WAIT=0, "
                f"IDLE={85 - i}, SIRQ=0\n"
            )
            f.write(
                f"[10:00:{i:02d}:100]2026-12-02 10:00:{i:02d} INFO  "
                f":[1][{i}] Temp RTOL(kb):100000 FREE(kb):50000 "
                f"BUFF(kb):100 CACHE(kb):1000\n"
            )


def make_live_window(monkeypatch, tmp_path):
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: {})
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    w = MainWindow()
    w.resize(1400, 860)
    w.show()
    path = tmp_path / "live_filter_resource.log"
    path.write_text(
        "[10:00:00:000]2026-12-02 10:00:00 INFO  :[1][0] seed -- F\n",
        encoding="utf-8",
    )
    w.source = LogSource(str(path))
    w._start_live()
    append_resource_lines(path)
    assert wait_until(
        app, lambda: len(w.resources.samples) >= 6 and w.index.count >= 6
    )
    return app, w, path


def test_clearing_live_keyword_filter_preserves_resources(monkeypatch, tmp_path):
    app, w, path = make_live_window(monkeypatch, tmp_path)
    try:
        before_resources = len(w.resources.samples)
        before_index = w.index.count
        before_range = w.resource_panel.chart._full_range()
        assert before_resources > 0 and before_index > 0

        w.search_edit.setText("NOMATCH")
        w.on_search()
        assert wait_until(app, lambda: w.view_mode == "hits")
        assert w.view_mode == "hits"

        w.search_edit.clear()
        w.on_search()
        app.processEvents()

        assert w.view_mode == "all"
        assert w.current_query is None
        assert w.table.model() is w.all_model
        assert len(w.resources.samples) == before_resources
        assert w.index.count == before_index
        assert w.resource_panel.chart._full_range() == before_range
        assert "资源统计保持连续" in w.status_label.text()

        # A second empty Enter is also only a view action now; it must not
        # start a new live session or erase the chart.
        w.on_search()
        app.processEvents()
        assert len(w.resources.samples) == before_resources
        assert w.index.count == before_index

        append_resource_lines(path, start=4, cpu=20)
        assert wait_until(app, lambda: len(w.resources.samples) > before_resources)
        assert w.index.count > before_index
    finally:
        w._stop_all()
        w.close()


def test_explicit_start_from_now_still_resets_live(monkeypatch, tmp_path):
    app, w, path = make_live_window(monkeypatch, tmp_path)
    try:
        assert w.live_reset_btn.isEnabled()
        w.live_reset_btn.click()
        app.processEvents()
        assert w.index.count == 0
        assert len(w.resources.samples) == 0
        assert "已从当前时刻重新开始" in w.status_label.text()

        append_resource_lines(path, start=10, cpu=30)
        assert wait_until(app, lambda: len(w.resources.samples) > 0)
        assert w.index.count > 0
    finally:
        w._stop_all()
        w.close()


def test_static_reset_button_is_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: {})
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.resize(1000, 700)
    w.show()
    path = tmp_path / "static_filter.log"
    path.write_text(
        "[10:00:00:000]2026-12-02 10:00:00 INFO  :[1][0] seed -- F\n",
        encoding="utf-8",
    )
    try:
        w.open_path(str(path))
        assert wait_until(app, lambda: w.index is not None and w.index.count > 0)
        assert not w.live_reset_btn.isEnabled()
    finally:
        w._stop_all()
        w.close()
