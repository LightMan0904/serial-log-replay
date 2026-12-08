import os
import tempfile

from vlog.lineindex import LineIndex
from vlog.resource_metrics import (
    ResourceConfig,
    ResourceSeries,
    ResourceTracker,
    format_bytes,
    load_resource_config,
    save_resource_config,
    parse_resource_line,
    scan_resources,
)
from vlog.source import LogSource

CPU_LINE = (
    "[16:33:17:950]1970-01-01 10:00:05 INFO  :[1462][6800] "
    "cpu: USER=3.4, SYS=7.1, WAIT=42.9, IDLE=46.6, SIRQ=0.0 -- "
    "PrintfSystemInfo 506/194"
)
MEM_LINE = (
    "[16:33:17:951]Temp -1 epoll fd 11 thcnt 12 snap 0 ins 73 "
    "RTOL(kb):356872 FREE(kb):192980 BUFF(kb):23896 CACHE(kb):55528"
)


def test_parse_provided_cpu_sample():
    cpu, busy, mem, used, pct, units = parse_resource_line(CPU_LINE)
    assert cpu == {"user": 3.4, "sys": 7.1, "wait": 42.9, "idle": 46.6, "sirq": 0.0}
    assert busy == 53.4
    assert mem == {}
    assert used is None
    assert pct is None


def test_parse_provided_memory_sample():
    cpu, busy, mem, used, pct, units = parse_resource_line(MEM_LINE)
    assert cpu == {}
    assert busy is None
    assert units is True
    assert mem["total"] == 356872 * 1024
    assert mem["free"] == 192980 * 1024
    assert mem["buffers"] == 23896 * 1024
    assert mem["cache"] == 55528 * 1024
    assert used == 84468 * 1024
    assert abs(pct - 23.6689905624) < 0.001


def test_common_generic_forms():
    cpu, busy, *_ = parse_resource_line("[10:00:00] CPU usage: 45.2%")
    assert cpu == {}
    assert busy == 45.2

    _, _, mem, used, pct, units = parse_resource_line(
        "[10:00:01] MemTotal: 16384000 kB MemFree: 8192000 kB "
        "Buffers: 1000 kB Cached: 2000 kB"
    )
    assert units is True
    assert mem["total"] == 16384000 * 1024
    assert used == (16384000 - 8192000 - 1000 - 2000) * 1024
    assert 49.0 < pct < 51.0

    cpu, busy, *_ = parse_resource_line(
        "[10:00:02] %Cpu(s): 3.4 us, 7.1 sy, 89.5 id"
    )
    assert cpu["user"] == 3.4
    assert cpu["idle"] == 89.5
    assert busy == 10.5


def test_false_positive_and_invalid_values_are_ignored():
    result = parse_resource_line("ordinary line free space 12")
    assert not any(result[:5])
    bad = parse_resource_line("cpu: USER=101, SYS=-2")
    assert bad[1] is None


def test_tracker_and_series_stats():
    tracker = ResourceTracker()
    tracker.feed(CPU_LINE, pc_ms=1, line_no=1)
    tracker.feed(MEM_LINE, pc_ms=2, line_no=2)
    tracker.feed(MEM_LINE, pc_ms=2, line_no=2)
    assert len(tracker.series.samples) == 2
    assert tracker.series.cpu_peak == 53.4
    assert tracker.series.mem_peak is not None
    assert tracker.series.avg_cpu == 53.4
    assert format_bytes(356872 * 1024) == "348.5 MB"


def test_scan_resources_with_temp_log():
    fd, path = tempfile.mkstemp(prefix="2026-12-07-163317_", suffix=".log")
    os.close(fd)
    try:
        lines = [CPU_LINE, MEM_LINE] + ["[16:33:18:000] normal line"] * 3
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        source = LogSource(path)
        index = LineIndex.build(source)
        series = scan_resources(source, index)
        source.close()
        assert len(series.samples) == 2
        assert series.cpu_peak == 53.4
        assert series.mem_peak is not None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_custom_alias_config(tmp_path):
    path = tmp_path / "aliases.json"
    path.write_text(
        '{"memory_aliases": {"total": ["RAMTOTAL"], "free": ["RAMFREE"]}}',
        encoding="utf-8",
    )
    cfg = load_resource_config(str(path))
    tracker = ResourceTracker(cfg)
    assert tracker.feed(
        "[10:00:00] RAMTOTAL(kb):1000 RAMFREE(kb):400", line_no=1
    )
    sample = tracker.series.samples[0]
    assert sample.mem_used_pct == 60.0


def test_save_and_load_custom_direct_aliases(tmp_path):
    path = tmp_path / "custom_aliases.json"
    cfg = ResourceConfig()
    cfg.cpu_direct_aliases = ["CPULOADX"]
    cfg.memory_direct_aliases = ["MEMUSEX"]
    cfg.cpu_aliases["user"] = ["USRX"]
    save_resource_config(cfg, str(path))
    loaded = load_resource_config(str(path))
    assert loaded.cpu_direct_aliases == ["CPULOADX"]
    assert loaded.memory_direct_aliases == ["MEMUSEX"]
    assert loaded.cpu_aliases["user"] == ["USRX"]
    tracker = ResourceTracker(loaded)
    assert tracker.feed("cpu: CPULOADX=32% USRX=2", line_no=1)
    assert tracker.feed("mem: MEMUSEX=61%", line_no=2)
    assert tracker.series.cpu_peak == 32.0
    assert tracker.series.mem_peak == 61.0
