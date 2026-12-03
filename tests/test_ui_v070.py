import time

from PySide6.QtWidgets import QApplication

import vlog.filter_snippets as snippets
from vlog.eventdefs import EventDef
from vlog.ui.event_editor import EventEditorDialog
from vlog.ui.main_window import MainWindow
from vlog.ui.regex_builder import RegexBuilderDialog, generate_pattern
from vlog.ui.reminder import ReminderManager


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


def test_event_notification_schema_roundtrip():
    e = EventDef(
        "alarm",
        "测试提醒",
        ["ALERT"],
        notify_enabled=True,
        notify_message="发生 {次数} 次",
        notify_duration_s=12,
        notify_persistent=True,
    )
    data = e.to_dict()
    assert data["notify_enabled"] is True
    again = EventDef.from_dict(data)
    assert again.notify_enabled is True
    assert again.notify_message == "发生 {次数} 次"
    assert again.notify_duration_s == 12
    assert again.notify_persistent is True
    old = EventDef.from_dict({"id": "old", "title": "旧配置", "keywords": ["x"]})
    assert old.notify_enabled is False
    assert old.notify_duration_s == 8


def test_event_editor_saves_notification_fields(monkeypatch):
    app, w = make_window(monkeypatch)
    dlg = EventEditorDialog(
        [EventDef("alarm", "测试提醒", ["ALERT"])], "profile_a", w
    )
    try:
        dlg.notify.setChecked(True)
        dlg.notify_message.setText("提醒 {事件}")
        dlg.notify_duration.setValue(15)
        dlg.notify_persistent.setChecked(True)
        app.processEvents()
        assert not dlg.notify_duration.isEnabled()
        dlg._apply_current()
        out = dlg.result_events()[0]
        assert out.notify_enabled is True
        assert out.notify_message == "提醒 {事件}"
        assert out.notify_duration_s == 15
        assert out.notify_persistent is True
    finally:
        dlg.close()
        w._stop_all()
        w.close()


def test_snippets_store_normalizes_and_persists(tmp_path, monkeypatch):
    monkeypatch.setattr(snippets, "config_dir", lambda: str(tmp_path))
    assert snippets.load_snippets() == []
    snippets.add_snippet("  WARNING  ")
    snippets.add_snippet("WARNING")
    snippets.add_snippet("/ERROR/")
    assert snippets.load_snippets() == ["/ERROR/", "WARNING"]
    assert snippets.add_snippet("WARNING") == ["WARNING", "/ERROR/"]
    assert snippets.remove_snippet("WARNING") == ["/ERROR/"]
    assert (tmp_path / "filter_snippets.json").exists()


def test_snippet_insertion_behavior(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        w.search_edit.setText("alpha")
        w._insert_snippet("beta", False)
        assert w.search_edit.text() == "alpha beta"
        w._insert_snippet("gamma", True)
        assert w.search_edit.text() == "gamma"
        w._insert_snippet("delta", False)
        assert w.search_edit.text() == "gamma delta"
    finally:
        w._stop_all()
        w.close()


def test_regex_builder_patterns_and_insertion(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        assert generate_pattern("contains", "ERROR") == "ERROR"
        assert generate_pattern("starts", "ERROR") == "^ERROR"
        assert generate_pattern("ends", "ERROR") == "ERROR$"
        assert generate_pattern("any", "ERROR|WARN") == "(?:ERROR|WARN)"
        assert generate_pattern("exclude", "ERROR").startswith("^(?!.*ERROR)")
        assert "25[0-5]" in generate_pattern("ip")
        assert "\\d{2}" in generate_pattern("time")
        assert generate_pattern("keyvalue", "level", "ERROR") == "level\\s*=\\s*ERROR"
        assert "ERROR" in generate_pattern("level")

        dlg = RegexBuilderDialog(w)
        dlg.mode.setCurrentIndex(dlg.mode.findData("contains"))
        dlg.value1.setText("ERROR")
        app.processEvents()
        assert dlg.pattern.toPlainText() == "ERROR"
        assert dlg.insert_btn.isEnabled()
        dlg.pattern.setPlainText("(")
        app.processEvents()
        assert not dlg.insert_btn.isEnabled()
        dlg.pattern.setPlainText(r"\bERROR\b")
        app.processEvents()
        assert dlg.insert_btn.isEnabled()
        got = []
        dlg.insert_requested.connect(got.append)
        dlg._insert()
        assert got == [r"\bERROR\b"]
        w._insert_regex(r"\bERROR\b")
        assert w.search_edit.text() == r"/\bERROR\b/"
        dlg.close()
    finally:
        w._stop_all()
        w.close()


def test_reminder_manager_theme_and_reuse(monkeypatch):
    app, w = make_window(monkeypatch)
    try:
        manager = ReminderManager(w)
        manager.notify("e1", "测试事件", "内容", 1, "22:40:01", False, 30)
        app.processEvents()
        assert len(manager._toasts) == 1
        toast = manager._toasts["e1"]
        assert toast.width() > 0
        manager.notify("e1", "测试事件", "新内容", 2, "22:40:02", False, 30)
        app.processEvents()
        assert len(manager._toasts) == 1
        assert "新内容" in toast._body.text()
        manager.set_dark(False)
        manager.set_dark(True)
        manager.close_all()
    finally:
        w._stop_all()
        w.close()


def test_live_event_triggers_reminder(tmp_path, monkeypatch):
    p = tmp_path / "live.log"
    p.write_text(
        "[10:00:00:000]2026-12-02 10:00:00 INFO  :[1][1] seed -- F\n",
        encoding="utf-8",
    )
    holder = open(p, "a", encoding="utf-8")
    app, w = make_window(monkeypatch)
    try:
        w.open_path(str(p))
        assert wait_until(app, lambda: w.state_label.text() == "录制中")
        w.defs = [
            EventDef(
                "alarm",
                "测试提醒",
                ["ALERT"],
                notify_enabled=True,
                notify_message="触发 {次数} 次",
                notify_duration_s=2,
            )
        ]
        w._start_live()
        holder.write(
            "[10:00:01:000]2026-12-02 10:00:01 INFO  :[1][2] ALERT -- F\n"
        )
        holder.flush()
        assert wait_until(app, lambda: w.dyn and w.dyn.counts.get("alarm", 0) >= 1)
        assert wait_until(app, lambda: bool(w.reminder_manager._toasts))
        toast = w.reminder_manager._toasts["alarm"]
        assert "触发 1 次" in toast._body.text()
        w.reminder_manager.close_all()
    finally:
        holder.close()
        w._stop_all()
        w.close()
