import os
import time

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from vlog.ui.main_window import MainWindow

DEMO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs",
    "2026-01-01-090000_demo.log",
)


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
    w.resize(1400, 860)
    w.show()
    return app, w


def open_demo(app, w):
    w.open_path(DEMO)
    assert wait_until(app, lambda: w.index is not None and w.index.count > 0)


def ctrl_wheel(app, widget, delta=-120):
    event = QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPoint(0, 0),
        QPoint(0, delta),
        Qt.NoButton,
        Qt.ControlModifier,
        Qt.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)
    app.processEvents()


def test_zoom_main_and_detail(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        assert w.main_zoom_btn.text() == "主区 100%"
        assert w.detail_zoom_btn.text() == "缩放 100%"
        ctrl_wheel(app, w.table.viewport(), 120)
        assert w.main_zoom_btn.text() == "主区 110%"
        assert w.table.font().pointSizeF() > 9
        ctrl_wheel(app, w.detail_box.viewport(), 120)
        assert w.detail_zoom_btn.text() == "缩放 110%"
        assert w.detail_box.font().pointSizeF() > 9
        for _ in range(30):
            ctrl_wheel(app, w.table.viewport(), 120)
            ctrl_wheel(app, w.detail_box.viewport(), 120)
        assert "200%" in w.main_zoom_btn.text()
        assert "200%" in w.detail_zoom_btn.text()
        w._reset_main_zoom()
        w._reset_detail_zoom()
        assert w.main_zoom_btn.text() == "主区 100%"
        assert w.detail_zoom_btn.text() == "缩放 100%"
    finally:
        w._stop_all()
        w.close()


def test_quick_notes_from_main_table(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        open_demo(app, w)
        w._add_table_rows_to_quick_notes([0, 1, 1])
        assert w.quick_notes.count() == 2
        assert w.quick_note_btn.text() == "速记 2"
        assert w.quick_panel.isVisible()
        assert w.quick_panel.table.rowCount() == 2
        w._add_table_rows_to_quick_notes([0])
        assert w.quick_notes.count() == 2
        w.quick_notes.clear()
        assert w.quick_notes.count() == 0
    finally:
        w._stop_all()
        w.close()


def test_quick_notes_from_detail(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        open_demo(app, w)
        w.show_detail_at(w.index.offsets[10], 11, w.index.pc(10), None)
        app.processEvents()
        assert len(w._context_raw) > 2
        w._add_detail_notes_to_quick_notes([0, 1])
        assert w.quick_notes.count() == 2
        assert w.quick_notes.notes[0].line_no == max(1, 11 - w._context_index)
        w.quick_notes.clear()
    finally:
        w._stop_all()
        w.close()


def test_new_file_clears_quick_notes(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        open_demo(app, w)
        w._add_table_rows_to_quick_notes([0])
        assert w.quick_notes.count() == 1
        w.open_path(DEMO)
        assert w.quick_notes.count() == 0
    finally:
        w._stop_all()
        w.close()
