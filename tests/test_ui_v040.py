import os
import time

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from vlog.ui.main_window import MainWindow
from vlog.ui.theme import qss


def wait_until(app, cond, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def make_window(monkeypatch, settings=None):
    state = {} if settings is None else settings
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: state)
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.resize(1400, 860)
    w.show()
    return app, w, state


def test_menu_buttons_put_arrow_after_text(monkeypatch):
    app, w, _ = make_window(monkeypatch)
    try:
        assert w.columns_btn.text().endswith("▾")
        assert w.export_btn.text().endswith("▾")
        assert w.columns_btn.menu() is not None
        assert w.export_btn.menu() is not None
        assert "image: none" in qss(True)
        assert "width: 0px" in qss(True)
    finally:
        w._stop_all()
        w.close()


def test_window_is_not_restored_maximized_and_size_is_saved(monkeypatch):
    old = {"geometry_v2": [10, 20, 700, 500], "ui_version": 2}
    app, w, settings = make_window(monkeypatch, old)
    try:
        app.processEvents()
        QTest.qWait(80)
        assert not w.isMaximized()
        w.resize(1200, 700)
        app.processEvents()
        expected = [w.width(), w.height()]
        w._save_settings()
        assert settings.get("window_size") == expected
        assert settings.get("ui_version") == 3
    finally:
        w._stop_all()
        w.close()


def test_live_auto_scroll_toggle_wheel_and_file_size(tmp_path, monkeypatch):
    p = tmp_path / "live.log"
    p.write_text(
        "[10:00:00:000]2026-12-02 10:00:00 INFO  :[1][1] seed -- F\n",
        encoding="utf-8",
    )
    holder = open(p, "a", encoding="utf-8")
    app, w, _ = make_window(monkeypatch)
    try:
        w.open_path(str(p))
        assert wait_until(app, lambda: w.state_label.text() == "录制中", 5)
        assert w.scroll_btn.isEnabled()
        assert w.scroll_btn.isChecked()
        assert w._auto_scroll

        for i in range(120):
            holder.write(
                f"[10:00:{i % 60:02d}:000]2026-12-02 10:00:{i % 60:02d} "
                f"INFO  :[1][{i}][1] line-{i} -- F\n"
            )
        holder.flush()
        assert wait_until(app, lambda: w.index.count >= 100)
        assert wait_until(app, lambda: w.table.verticalScrollBar().maximum() > 0)
        bar = w.table.verticalScrollBar()
        assert wait_until(app, lambda: bar.value() == bar.maximum())
        assert "兆字节" in w.file_label.text()
        current = f"{p.stat().st_size / 1024 / 1024:.2f} 兆字节"
        assert current in w.file_label.text()

        # Turn following off: new rows must not move the view.
        w.scroll_btn.click()
        assert not w.scroll_btn.isChecked()
        assert not w._auto_scroll
        bar.setValue(0)
        for i in range(120, 150):
            holder.write(
                f"[10:01:{i % 60:02d}:000]2026-12-02 10:01:{i % 60:02d} "
                f"INFO  :[1][{i}][1] line-{i} -- F\n"
            )
        holder.flush()
        assert wait_until(app, lambda: w.index.count >= 145)
        app.processEvents()
        assert bar.value() < bar.maximum()

        # Turning it back on scrolls to the newest row immediately.
        w.scroll_btn.click()
        assert w._auto_scroll
        app.processEvents()
        assert bar.value() == bar.maximum()

        # A wheel over the main viewport stops following but still scrolls.
        ev = QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(w.table.viewport(), ev)
        app.processEvents()
        assert not w._auto_scroll
        assert not w.scroll_btn.isChecked()
    finally:
        holder.close()
        w._stop_all()
        w.close()
