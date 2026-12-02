import os
import time

import pytest

from vlog.source import LogSource, detect_record_state, is_open_by_other, probe_file


def test_probe_empty_and_rtf(tmp_path):
    empty = tmp_path / "empty.log"
    empty.write_bytes(b"")
    assert probe_file(str(empty)).kind == "empty"

    rtf = tmp_path / "trace.rtf"
    rtf.write_text(r"{\rtf1\ansi hello}", encoding="ascii")
    assert probe_file(str(rtf)).kind == "rtf"


def test_probe_securecrt_and_state(tmp_path):
    p = tmp_path / "2026-01-01-090000_X.log"
    p.write_text(
        "[09:15:07:000]2026-10-19 09:15:07 INFO  :[1][2] hello -- F\n",
        encoding="utf-8",
    )
    old = time.time() - 3600
    os.utime(p, (old, old))
    probe = probe_file(str(p))
    assert probe.kind == "securecrt"
    state, _ = detect_record_state(probe, 0)
    assert state == "finished"


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing check")
def test_open_by_other(tmp_path):
    p = tmp_path / "held.log"
    p.write_text(
        "[09:15:07:000]2026-10-19 09:15:07 INFO  :[1][2] hello -- F\n", encoding="utf-8"
    )
    assert not is_open_by_other(str(p))
    f = open(p, "a", encoding="utf-8")
    try:
        assert is_open_by_other(str(p))
        probe = probe_file(str(p))
        state, reason = detect_record_state(probe, 0)
        assert state == "live"
        assert "打开" in reason
    finally:
        f.close()


def test_iter_context_and_tail(tmp_path):
    p = tmp_path / "ctx.log"
    p.write_text(
        "".join(f"[10:00:0{i}:000]2026-10-19 10:00:0{i} INFO  :[1][2] line{i} -- F\n" for i in range(5)),
        encoding="utf-8",
    )
    src = LogSource(str(p))
    lines = list(src.iter_lines())
    assert len(lines) == 5
    off = lines[2][0]
    ctx, idx = src.read_context(off, 1, 1)
    assert idx == 1
    assert b"line2" in ctx[1][1]
    assert b"line1" in ctx[0][1]

    src.reset_tail()
    with open(p, "a", encoding="utf-8") as f:
        f.write("[10:00:09:000]2026-10-19 10:00:09 INFO  :[1][2] line9 -- F\n")
    reset, new = src.read_new()
    assert not reset and len(new) == 1 and b"line9" in new[0][1]
    src.close()
