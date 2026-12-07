import os
import tempfile
import time
from datetime import date

from PySide6.QtCore import QDate, QPoint, QTime, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog
from shiboken6 import isValid

import vlog.ui.main_window as mw
from vlog.ui.datetime_field import DateTimeField, DateTimePickerDialog
from vlog.ui.dialogs import NoticeDialog
from vlog.ui.event_panel import EventPanel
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


def test_datetime_picker_returns_formatted_value():
    app = QApplication.instance() or QApplication([])
    field = DateTimeField("start")
    assert field.arrow.text()
    assert field.text() == ""
    dlg = DateTimePickerDialog(
        "选择开始时间", "2026-12-02 10:50:00", date(2026, 12, 2), QTime(0, 0)
    )
    dlg.calendar.setSelectedDate(QDate(2026, 12, 3))
    dlg.time_edit.setTime(QTime(11, 22, 33))
    dlg._accept()
    assert dlg.value_text == "2026-12-03 11:22:33"
    field.setText(dlg.value_text)
    assert field.text() == "2026-12-03 11:22:33"
    field.clear()
    assert field.text() == ""


def test_clear_time_confirmation(monkeypatch):
    app, w = make_window(monkeypatch)
    monkeypatch.setattr(
        "vlog.ui.main_window.ConfirmDialog.ask", staticmethod(lambda *a, **k: True)
    )
    w.time_start.setText("2026-01-01 09:00:00")
    w.time_end.setText("2026-01-01 09:10:00")
    assert w.clear_time_btn.isEnabled()
    w.clear_time_filters()
    app.processEvents()
    assert w.time_start.text() == ""
    assert w.time_end.text() == ""
    assert not w.clear_time_btn.isEnabled()
    w.close()


def test_exports_show_notice_and_write_file(monkeypatch):
    app, w = make_window(monkeypatch)
    open_demo(app, w)
    csv_path = os.path.join(tempfile.gettempdir(), "vlog_v030_export.csv")
    md_path = os.path.join(tempfile.gettempdir(), "vlog_v030_export.md")
    try:
        os.remove(csv_path)
        os.remove(md_path)
    except OSError:
        pass
    monkeypatch.setattr(
        "vlog.ui.main_window.QFileDialog.getSaveFileName",
        staticmethod(lambda *a, **k: (csv_path, "")),
    )
    w.export_csv()
    app.processEvents()
    assert os.path.exists(csv_path) and os.path.getsize(csv_path) > 0
    assert w._notice_dialog.windowTitle() == "导出成功"
    w._notice_dialog.close()
    monkeypatch.setattr(
        "vlog.ui.main_window.QFileDialog.getSaveFileName",
        staticmethod(lambda *a, **k: (md_path, "")),
    )
    w.export_markdown()
    app.processEvents()
    assert os.path.exists(md_path)
    assert w._notice_dialog.windowTitle() == "导出成功"
    w._notice_dialog.close()
    w._stop_all()
    w.close()


def test_notice_closes_on_outside_click(monkeypatch):
    app, w = make_window(monkeypatch)
    notice = NoticeDialog("提示", "测试内容", True, w)
    notice.show()
    app.processEvents()
    assert notice.isVisible()
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=QPoint(10, 10))
    app.processEvents()
    assert not isValid(notice) or not notice.isVisible()
    w.close()


def test_single_column_panel_and_marquee(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = EventPanel()
    panel.resize(300, 500)
    panel.update_snapshot(
        {
            "events": [
                {"id": "long", "title": "这是一个非常非常长的事件标题用于验证滚动显示", "count": 3},
                {"id": "short", "title": "短标题", "count": 1},
            ]
        }
    )
    panel.show()
    app.processEvents()
    assert panel.width() == 300
    assert panel.grid.itemAtPosition(1, 0) is not None
    long_tile = panel._tiles["long"]
    assert long_tile.height() <= 50
    assert long_tile._title._needs_scroll()
    long_tile._title.resize(80, 20)
    long_tile._title._update_timer()
    assert long_tile._title._timer.isActive()
    panel.close()


def test_detail_collapse_and_double_click_restore(monkeypatch):
    app, w = make_window(monkeypatch)
    open_demo(app, w)
    w._table_clicked(w.all_model.index(100, 5))
    app.processEvents()
    assert w.detail.isVisible()
    old_height = w.left_split.sizes()[1]
    w._collapse_detail()
    app.processEvents()
    assert not w.detail.isVisible()
    assert w.detail_restore.isVisible()
    QTest.mouseDClick(w.detail_restore, Qt.LeftButton, pos=QPoint(10, 10))
    app.processEvents()
    assert w.detail.isVisible()
    assert not w.detail_restore.isVisible()
    assert w.left_split.sizes()[1] >= min(120, old_height)
    w._stop_all()
    w.close()


def test_title_icon_and_cancel_replacement(monkeypatch):
    app, w = make_window(monkeypatch)
    assert "串口日志回放统计" in w.windowTitle()
    assert "1.1.0" in w.windowTitle()
    assert not w.windowIcon().isNull()
    assert not hasattr(w, "cancel_btn")
    assert not w.stop_btn.isVisible()
    w.close()
