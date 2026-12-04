import time

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from vlog.eventdefs import EventDef
from vlog.ui.event_editor import EventEditorDialog
from vlog.ui.focus_wheel import FocusWheelComboBox, FocusWheelSpinBox


def wait_until(app, cond, timeout=2.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def make_events(n=4):
    return [EventDef(f"e{i}", f"事件{i}", [f"keyword{i}"]) for i in range(n)]


def wheel(app, widget, delta=-120):
    event = QWheelEvent(
        QPointF(5, 5),
        QPointF(5, 5),
        QPoint(0, 0),
        QPoint(0, delta),
        Qt.NoButton,
        Qt.NoModifier,
        Qt.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def make_dialog(monkeypatch=None):
    app = QApplication.instance() or QApplication([])
    dlg = EventEditorDialog(make_events(), "profile_a")
    dlg.show()
    app.processEvents()
    return app, dlg


def test_focus_wheel_only_changes_when_focused(monkeypatch):
    app, dlg = make_dialog()
    try:
        dlg.mode.clearFocus()
        dlg.setFocus()
        app.processEvents()
        before = dlg.mode.currentIndex()
        wheel(app, dlg.mode, -120)
        assert dlg.mode.currentIndex() == before

        dlg.mode.setFocus()
        app.processEvents()
        wheel(app, dlg.mode, -120)
        assert dlg.mode.currentIndex() != before

        spin = FocusWheelSpinBox()
        spin.setRange(0, 100)
        spin.setValue(10)
        spin.show()
        app.processEvents()
        spin.clearFocus()
        wheel(app, spin, -120)
        assert spin.value() == 10
        spin.setFocus()
        app.processEvents()
        wheel(app, spin, -120)
        assert spin.value() != 10
        spin.close()
    finally:
        dlg.close()


def test_delete_requires_confirmation_and_keeps_next_selection(monkeypatch):
    app, dlg = make_dialog()
    try:
        monkeypatch.setattr(
            "vlog.ui.event_editor.ConfirmDialog.ask",
            staticmethod(lambda *a, **k: False),
        )
        dlg.list.setCurrentRow(1)
        app.processEvents()
        original = list(dlg.events)
        dlg._delete()
        assert dlg.events == original
        assert dlg.list.currentRow() == 1

        monkeypatch.setattr(
            "vlog.ui.event_editor.ConfirmDialog.ask",
            staticmethod(lambda *a, **k: True),
        )
        dlg._delete()
        app.processEvents()
        assert len(dlg.events) == 3
        assert dlg.list.currentRow() == 1
        assert dlg._current().title == "事件2"

        dlg.list.setCurrentRow(len(dlg.events) - 1)
        app.processEvents()
        dlg._delete()
        assert dlg.list.currentRow() == len(dlg.events) - 1
        assert dlg._current().title == "事件2"
    finally:
        dlg.close()


def test_delete_last_remaining_event_clears_selection(monkeypatch):
    app = QApplication.instance() or QApplication([])
    dlg = EventEditorDialog([EventDef("only", "唯一事件", ["x"])], "profile_a")
    dlg.show()
    app.processEvents()
    try:
        monkeypatch.setattr(
            "vlog.ui.event_editor.ConfirmDialog.ask",
            staticmethod(lambda *a, **k: True),
        )
        assert dlg.list.currentRow() == 0
        dlg._delete()
        app.processEvents()
        assert dlg.events == []
        assert dlg.list.currentRow() == -1
        assert dlg.title.text() == ""
        assert dlg.save_btn.isEnabled() is False
        assert dlg.del_btn.isEnabled() is False
        assert dlg.right_scroll.isEnabled() is False
    finally:
        dlg.close()


def test_drag_reorder_updates_events_and_selection(monkeypatch):
    app, dlg = make_dialog()
    try:
        before = [e.title for e in dlg.events]
        selected_id = dlg.events[0].id
        assert dlg.list.move_event(0, 2)
        app.processEvents()
        assert [e.title for e in dlg.events] == [before[1], before[2], before[0], before[3]]
        assert dlg._current().id == selected_id
        assert dlg.list.pulse_row >= 0
        assert wait_until(app, lambda: dlg.list.pulse_row == -1, 1.0)
    finally:
        dlg.close()
