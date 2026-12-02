from PySide6.QtWidgets import QApplication

from vlog.eventdefs import default_events
from vlog.ui.event_editor import EventEditorDialog
from vlog.ui.labels import MODE_ITEMS, KIND_ITEMS


_APP = None


def app():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def make_dialog():
    app()  # QApplication must exist before QWidget construction.
    d = EventEditorDialog(default_events("profile_a"), "profile_a")
    d.show()
    app().processEvents()
    return d


def test_chinese_modes_and_hints():
    d = make_dialog()
    modes = [d.mode.itemText(i) for i in range(d.mode.count())]
    kinds = [d.kind.itemText(i) for i in range(d.kind.count())]
    assert modes == ["关键词匹配", "运行结束推断", "网络中断推断"]
    assert kinds == ["断开", "恢复"]
    assert "xParam" in d.keywords.placeholderText()
    d.close()


def test_list_spacing_and_scroll():
    d = make_dialog()
    d.events = d.events * 4
    d._reload()
    app().processEvents()
    assert d.list.spacing() >= 2
    assert d.list.item(0).sizeHint().height() >= 44
    assert d.list.verticalScrollBar().maximum() > 0
    d.close()


def test_safety_preview_and_validation():
    d = make_dialog()
    idx = next(i for i, e in enumerate(d.events) if e.id == "safety")
    d.list.setCurrentRow(idx)
    app().processEvents()
    assert "WARNING[dms]" in d.preview.text()
    d.params.clear()
    d._save()
    assert d.error_label.isVisible()
    assert "参数" in d.error_label.text()
    d.close()


def test_mode_controls_are_disabled_appropriately():
    d = make_dialog()
    idx = next(i for i, e in enumerate(d.events) if e.id == "sys_end")
    d.list.setCurrentRow(idx)
    app().processEvents()
    assert d.mode.currentData() == "run_end"
    assert d.start_keywords.isEnabled()
    assert not d.kind.isEnabled()
    d.mode.setCurrentText("网络中断推断")
    app().processEvents()
    assert d.kind.isEnabled()
    assert d.gap.isEnabled()
    d.close()
