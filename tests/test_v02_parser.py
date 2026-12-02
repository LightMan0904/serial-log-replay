from datetime import date

from vlog.parser import PCDateTracker, parse_line, parse_pc_prefix

BASE = date(2026, 12, 2)


def test_datetime_prefix():
    tr = PCDateTracker(BASE)
    p = parse_line(b"[2026-12-02 10:52:22.992] INFO  :[1][1] x -- F", 1, 0, tr)
    assert p.has_pc and p.pc_ms
    assert p.pc_kind == "datetime"
    assert p.pc_raw.startswith("[2026-12-02")
    assert p.level == "INFO"


def test_compact_prefix():
    tr = PCDateTracker(BASE)
    p = parse_line(b"[20261202_10:31:53.674] INFO  :[1][1] x -- F", 1, 0, tr)
    assert p.pc_kind == "compact"
    assert p.has_pc


def test_epoch_prefixes():
    tr = PCDateTracker(BASE)
    p = parse_line(b"[1796189542] INFO  :[1][1] x -- F", 1, 0, tr)
    assert p.pc_kind == "epoch" and p.has_pc
    p2 = parse_line(b"[1796189542992] INFO  :[1][1] x -- F", 2, 0, tr)
    assert p2.pc_kind == "epoch" and p2.has_pc


def test_content_compact_device_time():
    tr = PCDateTracker(BASE)
    p = parse_line(
        b"[10:31:53:674][20261202_10:31:53.674 ]", 1, 0, tr
    )
    assert p.has_pc and p.dev_valid
    assert p.dev_raw.startswith("20261202")


def test_full_datetime_prefix_not_device():
    tr = PCDateTracker(BASE)
    p = parse_line(b"[2026-12-02 10:52:22.992] INFO  :[1][1] x -- F", 1, 0, tr)
    # The prefix is the PC timestamp, not a device timestamp.
    assert not p.dev_valid
