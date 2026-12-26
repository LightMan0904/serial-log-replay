import os
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from vlog.parser import PCDateTracker, parse_line
from vlog.rtf import convert_rtf, discard_document
from vlog.ui.main_window import MainWindow


def wait_until(app, cond, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


def make_rtf(path):
    # RTF presentation wrapper + two timestamped serial lines.  Unicode
    # escapes are used for the channel name, matching common RTF exports.
    body = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0\fmodern\fcharset134 System;}}"
        r"{\colortbl ;\red0\green0\blue0;}"
        r"\f0\fs24 "
        r"\cf1\u20018?4 12:00:00 Hand  \u21629?\u20196?F1  \u38271?0  <\u25320?\u21495?>  \u26657?5A\line "
        r"\cf2\u20018?4 12:00:01 Text  value=1\line "
    )
    path.write_text(body, encoding="utf-8")


def test_rtf_converter_reads_serial_lines(tmp_path):
    p = tmp_path / "rtf_20261016091558.rtf"
    make_rtf(p)
    doc = convert_rtf(str(p))
    try:
        assert doc.line_count == 2
        assert doc.timestamp_count == 2
        assert doc.start_date.isoformat() == "2026-10-16"
        text = open(doc.text_path, encoding="utf-8").read()
        assert text.startswith("串4 12:00:00")
        assert "Text  value=1" in text
    finally:
        discard_document(doc)


def test_rtf_prefix_is_pc_time():
    tracker = PCDateTracker(base_date=__import__("datetime").date(2026, 10, 16))
    p = parse_line("串4 12:00:00 Hand  text".encode("utf-8"), 1, 0, tracker)
    assert p.has_pc
    assert p.pc_kind == "rtf"
    assert p.pc_ms is not None


def test_gui_opens_rtf_and_uses_pc_time_basis(tmp_path, monkeypatch):
    p = tmp_path / "rtf_20261016091558.rtf"
    make_rtf(p)
    monkeypatch.setattr("vlog.ui.main_window.load_settings", lambda: {})
    monkeypatch.setattr("vlog.ui.main_window.save_settings", lambda data: None)
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.resize(1400, 860)
    w.show()
    try:
        w.open_path(str(p))
        assert wait_until(
            app,
            lambda: w.source is not None
            and w.state_label.text() == "已结束"
            and w.index is not None,
        )
        assert w.source.source_format == "rtf"
        assert w.source.display_path == str(p)
        assert "RTF 日志" in w.file_label.text()
        assert w.time_label.text() == "时间（电脑时间）"
        assert w.index.count == 2
        assert w.table.model().rowCount() == 2
        # The filter must use PC wall-clock time, not device time.
        w.time_start.setText("2026-10-16 12:00:00")
        w.time_end.setText("2026-10-16 12:00:00")
        w.on_search()
        assert wait_until(
            app, lambda: w.status_label.text().startswith("搜索完成")
        )
        assert w.hit_model.rowCount() == 1
    finally:
        w._stop_all()
        w.close()


def test_invalid_rtf_is_rejected(tmp_path):
    p = tmp_path / "plain.rtf"
    p.write_text(
        r"{\rtf1\ansi\deff0{\fonttbl{\f0 System;}}plain text\line}",
        encoding="utf-8",
    )
    try:
        convert_rtf(str(p))
    except ValueError as exc:
        assert "时间前缀" in str(exc)
    else:
        raise AssertionError("non-serial RTF should be rejected")


def test_rtf_uses_app_cache_when_system_temp_fails(tmp_path, monkeypatch):
    import tempfile

    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(
        tempfile,
        "gettempdir",
        lambda: (_ for _ in ()).throw(FileNotFoundError("no usable tempdir")),
    )
    p = tmp_path / "rtf_20261016091558.rtf"
    make_rtf(p)
    doc = convert_rtf(str(p))
    try:
        assert Path(doc.text_path).parent == local / "VehicleLogLens" / "rtf-cache"
        assert Path(doc.text_path).exists()
    finally:
        discard_document(doc)


def test_rtf_falls_back_to_next_writable_cache(tmp_path, monkeypatch):
    local = tmp_path / "local-is-a-file"
    local.write_text("x", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    p = tmp_path / "rtf_20261016091558.rtf"
    make_rtf(p)
    doc = convert_rtf(str(p))
    try:
        assert Path(doc.text_path).parent == tmp_path / "roaming" / "VehicleLogLens" / "rtf-cache"
    finally:
        discard_document(doc)


def test_rtf_falls_back_to_portable_cache_next_to_app(tmp_path, monkeypatch):
    import vlog.rtf as rtf_mod

    bad = tmp_path / "blocked"
    bad.write_text("x", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(bad / "local"))
    monkeypatch.setenv("APPDATA", str(bad / "roaming"))
    app_dir = tmp_path / "app"
    monkeypatch.setattr(rtf_mod, "__file__", str(app_dir / "vlog" / "rtf.py"))
    p = tmp_path / "rtf_20261016091558.rtf"
    make_rtf(p)
    doc = convert_rtf(str(p))
    try:
        assert Path(doc.text_path).parent == app_dir / ".rtf-cache"
        assert Path(doc.text_path).exists()
    finally:
        discard_document(doc)
