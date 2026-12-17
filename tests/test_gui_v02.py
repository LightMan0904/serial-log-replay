import os
import time

from PySide6.QtWidgets import QApplication

from vlog.ui.main_window import MainWindow


def wait_until(app, cond, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def make_window(monkeypatch):
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: {})
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.show()
    return app, w


def make_log(tmp_path):
    p = tmp_path / "2026-12-02-100000_demo.log"
    lines = [
        "[10:00:00:000]## Starting application at 0x1E000000 ...",
        "[10:00:01:000]2026-12-02 10:00:01 INFO  :[1][1] CMD START RECORD -- F",
        "[10:00:02:000]2026-12-02 10:00:02 INFO  :[1][1] WARNING[dms] test -- F",
        "[10:00:03:000]2026-12-02 10:00:03 INFO  :[1][1] ACC OFF -- F",
        "[10:00:04:000]2026-12-02 10:00:04 INFO  :[1][1] Js: Conn: Start (Ctx=1,IP=1.2.3.4) -- F",
        "[10:01:30:000]eth0 DEVICE_LINKED",
    ]
    for i in range(6, 300):
        lines.append(
            f"[10:02:{i % 60:02d}:000]2026-12-02 10:02:{i % 60:02d} INFO  :[1][1] filler {i} -- F"
        )
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    old = time.time() - 7200
    os.utime(p, (old, old))
    return p


def test_v02_gui_open_columns_detail_and_events(tmp_path, monkeypatch):
    p = make_log(tmp_path)
    app, w = make_window(monkeypatch)
    w.open_path(str(p))
    assert wait_until(app, lambda: w.index is not None and w.index.count > 0)
    assert w.index.count == 300
    assert w.table.model().rowCount() == 300
    assert [w.table.isColumnHidden(i) for i in range(6)] == [True, True, True, False, True, False]
    assert w.table.horizontalScrollBar().maximum() > 0

    # Empty Enter -> all lines
    w.search_edit.clear()
    w.on_search()
    assert w.table.model().rowCount() == 300

    # Search
    w.search_edit.setText("WARNING[")
    w.on_search()
    assert wait_until(app, lambda: w.table.model().rowCount() == 1)
    assert "WARNING" in w.hit_model.hits[0].snippet

    # Time filter keeps a raw line with no device time.
    w.search_edit.clear()
    w.time_start.setText("2026-12-02 10:00:00")
    w.time_end.setText("2026-12-02 10:02:00")
    w.on_search()
    assert wait_until(app, lambda: len(w.hit_model.hits) > 0, timeout=10)
    assert any("10:01:30:000" in h.snippet for h in w.hit_model.hits)

    # Detail 201 lines
    w.table.setModel(w.all_model)
    w._apply_columns()
    idx = w.table.model().index(150, 5)
    w._table_clicked(idx)
    assert w.detail.isVisible()
    assert len(w.detail_box.toPlainText().splitlines()) == 201

    # Dynamic tile opens drawer; clicking a row does not change the search box.
    w.search_edit.setText("WARNING[")
    w.on_search()
    assert wait_until(app, lambda: w.table.model().rowCount() == 1)
    w.on_event_selected("safety")
    assert w.drawer.isVisible()
    assert w.drawer.table.rowCount() == 1
    w.drawer._activated(0)
    assert w.detail.isVisible()
    assert w.search_edit.text() == "WARNING["
    assert w.table.model().rowCount() == 1
    w.close_drawer()
    assert not w.drawer.isVisible()

    w._stop_all()
    w.close()


def test_v02_live_all_lines(tmp_path, monkeypatch):
    p = tmp_path / "live.log"
    p.write_text(
        "[10:00:00:000]2026-12-02 10:00:00 INFO  :[1][1] seed -- F\n",
        encoding="utf-8",
    )
    holder = open(p, "a", encoding="utf-8")
    try:
        app, w = make_window(monkeypatch)
        w.open_path(str(p))
        assert wait_until(app, lambda: w.state_label.text() == "录制中")
        w.search_edit.clear()
        w.on_search()  # empty Enter shows all live lines without resetting
        holder.write("[10:00:01:000]2026-12-02 10:00:01 INFO  :[1][1] alpha -- F\n")
        holder.flush()
        assert wait_until(app, lambda: w.index.count >= 1)
        assert w.table.model().rowCount() >= 1
        w._stop_all()
        w.close()
    finally:
        holder.close()
