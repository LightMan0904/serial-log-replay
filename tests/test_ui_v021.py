import os
import time

from PySide6.QtCore import QAbstractAnimation, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from vlog.ui.main_window import MainWindow
from vlog.ui.theme import qss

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
    w.open_path(DEMO)
    assert wait_until(app, lambda: w.index is not None and w.index.count > 0)
    return app, w


def wheel(shift=True):
    mods = Qt.ShiftModifier if shift else Qt.NoModifier
    return QWheelEvent(
        QPointF(100, 100),
        QPointF(100, 100),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.NoButton,
        mods,
        Qt.NoScrollPhase,
        False,
    )


def test_shift_wheel_scrolls_horizontally(monkeypatch):
    app, w = make_window(monkeypatch)
    bar = w.table.horizontalScrollBar()
    assert bar.maximum() > 0
    before = bar.value()
    QApplication.sendEvent(w.table.viewport(), wheel(True))
    app.processEvents()
    assert bar.value() != before
    value = bar.value()
    QApplication.sendEvent(w.table.viewport(), wheel(False))
    app.processEvents()
    assert bar.value() == value
    w._stop_all()
    w.close()


def test_event_drawer_four_columns_width_and_splitter(monkeypatch):
    app, w = make_window(monkeypatch)
    tile = w.event_panel._tiles["safety"]
    assert tile.height() <= 50
    QTest.mouseDClick(tile, Qt.LeftButton, pos=QPoint(10, 10))
    app.processEvents()
    assert w.drawer.isVisible()
    assert w.drawer.table.columnCount() == 4
    headers = [
        w.drawer.table.horizontalHeaderItem(i).text()
        for i in range(w.drawer.table.columnCount())
    ]
    assert headers == ["第几次", "设备时间", "关键词", "参数"]
    assert "备注" not in headers
    assert w.drawer.preferred_width() >= 650
    assert w.drawer.width() <= int(w.width() * 2 / 3) + 2
    assert all(w.drawer.table.columnWidth(i) > 0 for i in range(4))

    handle = w.split.handle(1)
    QTest.mousePress(handle, Qt.LeftButton, pos=QPoint(3, 10))
    QTest.mouseRelease(handle, Qt.LeftButton, pos=QPoint(3, 10))
    app.processEvents()
    assert w.drawer.isVisible()

    before = w.drawer.width()
    w.split.moveSplitter(w.split.sizes()[0] + 60, 1)
    app.processEvents()
    assert w.drawer.isVisible()
    assert w.drawer.width() < before
    w._stop_all()
    w.close()


def test_detail_highlight_and_pulse(monkeypatch):
    app, w = make_window(monkeypatch)
    w.table.setModel(w.all_model)
    w._apply_columns()
    w._table_clicked(w.table.model().index(100, 5))
    app.processEvents()
    assert w.detail.isVisible()
    assert len(w.detail_box.extraSelections()) == 1
    assert w._pulse_anim.state() == QAbstractAnimation.Running
    assert "第 101 行" in w.detail_label.text()
    w._stop_all()
    w.close()


def test_chinese_ui_and_button_borders(monkeypatch):
    app, w = make_window(monkeypatch)
    assert "0.6.0" in w.windowTitle()
    assert "串口日志回放统计" in w.windowTitle()
    assert [w.level_combo.itemText(i) for i in range(w.level_combo.count())] == [
        "全部级别",
        "错误",
        "警告",
        "信息",
    ]
    headers = [
        w.table.model().headerData(i, Qt.Horizontal)
        for i in range(w.table.model().columnCount())
    ]
    assert headers == ["行号", "设备时间", "电脑时间", "级别", "事件", "内容"]
    css = qss(True)
    assert "QPushButton" in css and "QToolButton" in css and "border: 1px solid" in css
    assert "QTableView" in css and "gridline-color" in css
    assert w.event_panel.width() <= 300
    fixed = [
        w.windowTitle(),
        w.open_btn.text(),
        w.scroll_btn.text(),
        w.columns_btn.text(),
        w.export_btn.text(),
        w.theme_btn.text(),
        w.aa_btn.text(),
        w.search_btn.text(),
        w.stop_btn.text(),
        w.clear_time_btn.text(),
        w.copy_btn.text(),
        w.copy_ctx_btn.text(),
    ]
    fixed += [w.level_combo.itemText(i) for i in range(w.level_combo.count())]
    for text in fixed:
        for banned in (
            "keyword",
            "run_end",
            "ping_gap",
            "drop",
            "resume",
            "PC时间",
            "CSV",
            "Markdown",
            "SecureCRT",
            "Aa",
            "TBox",
        ):
            assert banned not in text
    w._stop_all()
    w.close()
