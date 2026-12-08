import datetime as dt
import os
import tempfile

from PySide6.QtWidgets import QApplication

from vlog.lineindex import LineIndex
from vlog.parser import PCDateTracker, fmt_pc, parse_pc_filename_date, parse_pc_prefix
from vlog.resource_metrics import ResourceTracker, scan_resources
from vlog.source import LogSource
from vlog.ui.resource_panel import ResourceChart

BASE = dt.date(2026, 12, 8)
UTC = dt.timezone.utc


def expected_ms(y, mo, d, h, mi, s, ms=0):
    return int(dt.datetime(y, mo, d, h, mi, s, ms * 1000, tzinfo=UTC).timestamp() * 1000)


def test_securecrt_dash_time_prefix_and_compact_filename():
    assert parse_pc_filename_date(r"C:\x\session-20261208-10-20-02.log") == dt.date(2026, 12, 8)
    tracker = PCDateTracker(BASE)
    pc, raw, kind, _ = parse_pc_prefix(b"[10-20-02.934]foo -- F", tracker)
    assert pc == expected_ms(2026, 12, 8, 10, 20, 2, 934)
    assert kind == "time"
    assert raw == "[10-20-02.934]"


def test_securecrt_full_date_variants():
    variants = [
        (b"[2026-12-08 10:20:02]INFO", "datetime", 0),
        (b"[2026/12/08 10:20:02]INFO", "datetime", 0),
        (b"[2026-12-08_10:20:02]INFO", "datetime", 0),
        (b"[20261208_102002]INFO", "compact", 0),
        (b"[20261208-102002]INFO", "compact", 0),
    ]
    for raw, kind, ms in variants:
        tracker = PCDateTracker(BASE)
        pc, _raw, actual_kind, _ = parse_pc_prefix(raw, tracker)
        assert pc == expected_ms(2026, 12, 8, 10, 20, 2, ms)
        assert actual_kind == kind


def test_mobaxterm_timestamp_with_timezone():
    tracker = PCDateTracker(BASE)
    pc, _raw, kind, _ = parse_pc_prefix(
        b"[10/16/20 16:21:35:457 CEST]INFO", tracker
    )
    assert pc == expected_ms(2020, 10, 16, 16, 21, 35, 457)
    assert kind == "datetime"
    tracker2 = PCDateTracker(BASE)
    pc2, *_ = parse_pc_prefix(b"[10/16/20 16:21:35]INFO", tracker2)
    assert pc2 == expected_ms(2020, 10, 16, 16, 21, 35, 0)


def test_duplicate_dash_prefix_and_bom():
    tracker = PCDateTracker(BASE)
    pc, _raw, _kind, _ = parse_pc_prefix(
        b"\xef\xbb\xbf[10-20-02.934][10-20-02.934]INFO", tracker
    )
    assert pc == expected_ms(2026, 12, 8, 10, 20, 2, 934)


def test_resource_samples_use_pc_time_for_session_log():
    fd, path = tempfile.mkstemp(prefix="session-20261208-10-20-02", suffix=".log")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            for i in range(4):
                sec = 2 + i
                f.write(
                    f"[10-20-{sec:02d}.934]2026-12-08 08:52:{sec:02d} INFO  "
                    f":[1462][6800] cpu: USER={10+i}, SYS=5, WAIT=1, "
                    f"IDLE={84-i}, SIRQ=0.0 -- PrintfSystemInfo 506/194\n"
                )
                f.write(
                    f"[10-20-{sec:02d}.935]Temp -1 RTOL(kb):356872 "
                    f"FREE(kb):{120000+i*1000} BUFF(kb):23896 CACHE(kb):55528\n"
                )
        source = LogSource(path)
        index = LineIndex.build(source)
        series = scan_resources(source, index)
        source.close()
        assert series.samples
        assert all(sample.pc_ms for sample in series.samples)
        QApplication.instance() or QApplication([])
        chart = ResourceChart()
        chart.set_series(series)
        assert chart.time_basis() == "PC 时间"
        assert chart._full_range()[1] > chart._full_range()[0]
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_chart_uses_line_basis_when_time_is_mixed():
    QApplication.instance() or QApplication([])
    tracker = ResourceTracker()
    tracker.feed("cpu: USER=20, IDLE=80", pc_ms=1_000, line_no=1)
    tracker.feed("MemTotal: 1000 kB MemFree: 500 kB", line_no=2)
    chart = ResourceChart()
    chart.set_series(tracker.series)
    assert chart.time_basis() == "行号"
    assert chart._points("cpu_busy")[0][0] == 1
    assert chart._points("mem_used_pct")[0][0] == 2
