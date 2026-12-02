import os
from datetime import date, datetime, timezone

from vlog.parser import PCDateTracker
from vlog.rules import load_rules
from vlog.search import parse_query, search_source
from vlog.source import LogSource

RULES = load_rules()


def make_log(tmp_path):
    lines = [
        "[10:00:00:000]2026-10-19 10:00:00 INFO  :[1][1] alpha beta -- F",
        "[10:00:01:000]2026-10-19 10:00:01 ERROR :[1][1] alpha gamma -- F",
        "[10:00:02:000]2026-10-19 10:00:02 INFO  :[1][1] beta delta -- F",
        "[10:00:03:000]2026-10-19 10:00:03 WARN  :[1][1] WARNING[dms] demo -- F",
        "[10:00:04:000]2026-10-19 10:00:04 INFO  :[1][1] local ip = 1.2.3.4 -- F",
    ]
    p = tmp_path / "sample.log"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def run(tmp_path, text, case=False, scope="all", start=None, end=None):
    p = make_log(tmp_path)
    src = LogSource(str(p))
    q = parse_query(text, case)
    res = search_source(src, q, RULES, scope=scope, time_start=start, time_end=end)
    src.close()
    return res


def test_and_or_and_case(tmp_path):
    assert len(run(tmp_path, "alpha beta").hits) == 1
    assert len(run(tmp_path, "alpha|delta").hits) == 3
    assert len(run(tmp_path, "ALPHA").hits) == 2
    assert len(run(tmp_path, "ALPHA", case=True).hits) == 0


def test_regex_and_exclude(tmp_path):
    assert len(run(tmp_path, r"/alpha\s+gamma/").hits) == 1
    # '|' inside /regex/ must not be treated as query OR.
    assert len(run(tmp_path, r"/alpha|gamma/").hits) == 2
    assert len(run(tmp_path, "alpha -gamma").hits) == 1


def test_time_range(tmp_path):
    start = int(datetime(2026, 10, 19, 10, 0, 1, tzinfo=timezone.utc).timestamp())
    end = int(datetime(2026, 10, 19, 10, 0, 2, tzinfo=timezone.utc).timestamp())
    assert len(run(tmp_path, "beta", start=start, end=end).hits) == 1


