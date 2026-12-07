from PySide6.QtWidgets import QApplication

from vlog.eventdefs import EventDef
from vlog.ui.event_editor import EventEditorDialog
from vlog.ui.event_panel import EventPanel
from vlog.ui.version_history import VersionHistoryDialog
from vlog.version_history import current_version, parse_changelog


def test_parse_changelog_core_titles_and_bullets():
    text = """# Changelog

## 1.0.0 — 2026-12-05

版本历史与事件配置联动：

- 新增版本入口。
- 事件编辑自动定位。

## 0.9.0 — 2026-12-04

缩放与速记：

- 主区缩放。
- 速记区。
"""
    entries = parse_changelog(text)
    assert [e.version for e in entries] == ["1.0.0", "0.9.0"]
    assert entries[0].core_title == "版本历史与事件配置联动"
    assert entries[0].bullets == ["新增版本入口。", "事件编辑自动定位。"]
    assert entries[1].date == "2026-12-04"


def test_version_dialog_uses_core_features():
    app = QApplication.instance() or QApplication([])
    dlg = VersionHistoryDialog()
    try:
        assert dlg.list.count() > 0
        assert dlg.core_title.text() not in ("", "优化并新增功能")
        assert current_version() == "1.1.0"
        assert dlg.select_version("1.0.0")
        assert "版本历史与事件配置联动" in dlg.core_title.text()
        dlg.select_version("0.9.0")
        assert "缩放" in dlg.core_title.text()
        assert dlg.list.item(0).sizeHint().height() >= 44
        assert dlg.width() >= 700
        assert "当前版本" in dlg.list.item(0).text()
    finally:
        dlg.close()


def test_event_panel_edit_carries_selected_id():
    app = QApplication.instance() or QApplication([])
    panel = EventPanel()
    panel.update_snapshot(
        {"events": [{"id": "e1", "title": "事件1", "count": 1, "enabled": True, "mode": "keyword"}]}
    )
    got = []
    panel.edit_requested.connect(got.append)
    panel._select_tile("e1")
    panel.edit_btn.click()
    assert got == ["e1"]
    panel.close()


def test_event_editor_opens_on_requested_event():
    app = QApplication.instance() or QApplication([])
    events = [
        EventDef("e0", "事件0", ["zero"]),
        EventDef("e1", "事件1", ["one"]),
        EventDef("e2", "事件2", ["two"]),
    ]
    dlg = EventEditorDialog(events, "profile_a", initial_event_id="e2")
    try:
        assert dlg.list.currentRow() == 2
        assert dlg.title.text() == "事件2"
        assert dlg._current().id == "e2"
    finally:
        dlg.close()
