"""Keyword / regex search over a log file, with AND/OR/exclude and filters.

Search is anchor-driven: for an AND query we locate the longest literal first
with ``mmap.find`` (0.2-0.5 s over large), then check the remaining terms on
the candidate lines only.  This is much faster than iterating 7.8M lines.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from .parser import DEV_RE, PC_RE, PCDateTracker, ParsedLine, decode_bytes, parse_line
from .rules import RuleSet
from .scan import _assign_line_numbers
from .source import LogSource

CHUNK = 8 * 1024 * 1024
MAX_RESULTS = 100_000
MAX_CANDIDATES = 400_000
EVENT_GROUPS = {"lifecycle", "record", "alarm", "upload", "network", "storage", "gps", "platform"}


@dataclass
class Term:
    text: str
    value: bytes
    exclude: bool = False
    regex: Optional[re.Pattern] = None

    def hit(self, text: str, raw: bytes, case_sensitive: bool) -> bool:
        if self.regex is not None:
            return bool(self.regex.search(raw))
        if case_sensitive:
            return self.value in raw
        return self.value.lower() in raw.lower()


@dataclass
class Query:
    alternatives: list[list[Term]] = field(default_factory=list)
    levels: set[str] = field(default_factory=set)
    groups: set[str] = field(default_factory=set)
    case_sensitive: bool = False
    match_all: bool = False
    error: str = ""

    @property
    def empty(self) -> bool:
        return (
            not self.match_all
            and not any(any(not t.exclude for t in alt) for alt in self.alternatives)
            and not (self.levels or self.groups)
        )

    def matches_text(self, text: str, raw: Optional[bytes] = None, ruleset: Optional[RuleSet] = None) -> bool:
        if self.levels:
            if not any(lvl in text for lvl in self.levels):
                return False
        if self.groups and ruleset is not None:
            found = {r.group for r in ruleset.classify(text)}
            if not (found & self.groups):
                return False
        rb = raw if raw is not None else text.encode("utf-8", "replace")
        for alt in self.alternatives:
            positives = [t for t in alt if not t.exclude]
            if not positives:
                continue
            ok = True
            for t in positives:
                if not t.hit(text, rb, self.case_sensitive):
                    ok = False
                    break
            if not ok:
                continue
            if any(t.hit(text, rb, self.case_sensitive) for t in alt if t.exclude):
                continue
            return True
        # A field-only query (event:/level:) has no keyword alternatives.
        return not self.alternatives and bool(self.groups or self.levels)


def _split_or(text: str) -> list[str]:
    parts, buf, quote = [], [], None
    in_regex = False
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "/":
            stripped = "".join(buf).strip()
            if not in_regex and (not stripped or stripped.endswith("=")):
                in_regex = True
            elif in_regex:
                in_regex = False
            buf.append(ch)
            i += 1
            continue
        if ch == "|" and not in_regex:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _tokenize(text: str) -> list[str]:
    out, buf, quote = [], [], None
    in_regex = False
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            i += 1
            continue
        if ch == "/" and not in_regex and not "".join(buf).strip():
            in_regex = True
            buf.append(ch)
            i += 1
            continue
        if ch == "/" and in_regex:
            in_regex = False
            buf.append(ch)
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            continue
        if ch.isspace() and not in_regex:
            if buf:
                out.append("".join(buf))
                buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        out.append("".join(buf))
    return out


def parse_query(text: str, case_sensitive: bool = False) -> Query:
    q = Query(case_sensitive=case_sensitive)
    text = text.strip()
    if not text:
        return q
    for alt_text in _split_or(text):
        tokens = _tokenize(alt_text)
        alt: list[Term] = []
        for tok in tokens:
            if not tok:
                continue
            low = tok.lower()
            if low.startswith("level:"):
                q.levels.update(x.upper() for x in tok[6:].split(",") if x)
                continue
            if low.startswith("event:"):
                q.groups.update(x.strip().lower() for x in tok[6:].split(",") if x.strip())
                continue
            exclude = tok.startswith("-") and len(tok) > 1
            body = tok[1:] if exclude else tok
            if len(body) >= 2 and body.startswith("/") and body.endswith("/"):
                try:
                    rx = re.compile(body[1:-1].encode("utf-8"), 0 if case_sensitive else re.IGNORECASE)
                except re.error as e:
                    q.error = f"正则错误：{e}"
                    return q
                alt.append(Term(text=body, value=b"", exclude=exclude, regex=rx))
                continue
            alt.append(
                Term(
                    text=body,
                    value=body.encode("utf-8"),
                    exclude=exclude,
                )
            )
        if alt:
            q.alternatives.append(alt)
    if q.empty and not q.error:
        q.error = "请输入至少一个正向关键词（或 event:/level: 过滤）"
    return q


@dataclass
class Hit:
    offset: int
    line_no: int = 0
    pc_ms: int = 0
    dev_sec: Optional[int] = None
    dev_valid: bool = False
    dev_est: Optional[int] = None
    time_note: str = ""
    pc_raw: str = ""
    pc_kind: str = ""
    level: str = ""
    groups: tuple[str, ...] = ()
    snippet: str = ""

    @property
    def sort_key(self) -> int:
        return self.pc_ms or (self.dev_sec or 0) * 1000


@dataclass
class SearchResult:
    hits: list[Hit] = field(default_factory=list)
    truncated: bool = False
    elapsed: float = 0.0
    candidates: int = 0
    error: str = ""


def _term_bytes(t: Term, case_sensitive: bool) -> bytes:
    return t.value if case_sensitive else t.value.lower()


def _scan_exact(mm, needle: bytes, starts: set[int], cancel, cap: int) -> bool:
    pos = 0
    while True:
        i = mm.find(needle, pos)
        if i < 0:
            return True
        starts.add(mm.rfind(b"\n", 0, i) + 1)
        pos = i + 1
        if len(starts) >= cap:
            return True
        if cancel and len(starts) % 4096 == 0 and cancel():
            return False


def _find_literal(mm, needle: bytes, total: int, case_sensitive: bool,
                  starts: set[int], cancel, cap: int,
                  exact_needle: bytes | None = None) -> bool:
    """Collect line starts for one literal. Returns False if cancelled."""
    if case_sensitive:
        return _scan_exact(mm, needle, starts, cancel, cap)

    # Fast path: most log keywords are printed with a stable case.  Try the
    # exact-case scan first; only pay for a full lower() pass if it finds none.
    probe: set[int] = set()
    if exact_needle:
        if not _scan_exact(mm, exact_needle, probe, cancel, cap):
            return False
        if probe:
            starts.update(probe)
            return True

    pos = 0
    while pos < total:
        end = min(pos + CHUNK, total)
        if end < total:
            nl = mm.find(b"\n", end)
            if nl >= 0:
                end = nl + 1
        data = mm[pos:end].lower()
        idx = 0
        while True:
            i = data.find(needle, idx)
            if i < 0:
                break
            starts.add(pos + data.rfind(b"\n", 0, i) + 1)
            idx = i + 1
            if len(starts) >= cap:
                return True
        if cancel and cancel():
            return False
        pos = end
    return True


def _find_regex(mm, rx: re.Pattern, total: int, starts: set[int], cancel, cap: int) -> bool:
    pos = 0
    while pos < total:
        end = min(pos + CHUNK, total)
        if end < total:
            nl = mm.find(b"\n", end)
            if nl >= 0:
                end = nl + 1
        data = mm[pos:end]
        for m in rx.finditer(data):
            starts.add(pos + data.rfind(b"\n", 0, m.start()) + 1)
            if len(starts) >= cap:
                return True
        if cancel and cancel():
            return False
        pos = end
    return True


def _time_filter(p, start, end, clock, keep_unknown):
    """Return (ok, estimated_dev_sec, note)."""
    if start is None and end is None:
        return True, None, ""
    if p.pc_kind == "rtf" and p.pc_ms:
        # RTF-wrapped serial logs carry wall-clock PC time as the only
        # timestamp; their filter basis is PC time, not device time.
        ts = p.pc_ms // 1000
        ok = (start is None or ts >= start) and (end is None or ts <= end)
        return ok, None, ""
    if p.dev_valid and p.dev_sec:
        ok = (start is None or p.dev_sec >= start) and (end is None or p.dev_sec <= end)
        return ok, None, ""
    est = None
    conf = 0
    if clock is not None and p.pc_ms:
        est, conf = clock.estimate(p.pc_ms)
    if keep_unknown:
        # If a nearby clock sample gives a confident estimate, use it to keep
        # the time window meaningful; otherwise keep the line (never drop an
        # un-timeable line silently).
        if conf >= 2 and est is not None:
            ok = (start is None or est >= start) and (end is None or est <= end)
            return ok, est, ""
        return True, est, "无设备时间，已保留"
    ts = est if est is not None else (p.pc_ms // 1000 if p.pc_ms else None)
    if ts is None:
        return False, None, "无设备时间"
    ok = (start is None or ts >= start) and (end is None or ts <= end)
    return ok, est, ""


def search_source(
    source: LogSource,
    query: Query,
    ruleset: RuleSet,
    scope: str = "all",
    time_start: Optional[int] = None,
    time_end: Optional[int] = None,
    progress: Optional[Callable[[int, int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
    limit: int = MAX_RESULTS,
    line_index=None,
    clock_map=None,
    keep_unknown_time: bool = True,
) -> SearchResult:
    """Run the query against the current file contents."""
    t0 = time.time()
    res = SearchResult()
    if query.error:
        res.error = query.error
        return res
    total = source.size
    if total <= 0:
        return res

    tracker = PCDateTracker(base_date=source.start_date)
    last_pc = None

    if query.match_all:
        # Sequential read is much faster than random read_line_at() for 176k+
        # rows, and we only need line numbers for display here.
        rows = source.iter_lines()
        for n, (off, raw) in enumerate(rows):
            line_no = n + 1
            text = decode_bytes(raw)
            p = parse_line(raw, line_no, off, tracker, last_pc)
            last_pc = p.pc_ms
            if query.levels and p.level not in query.levels:
                continue
            if scope == "events" and not ruleset.classify(text):
                continue
            if query.groups:
                groups0 = {r.group for r in ruleset.classify(text)}
                if not (groups0 & query.groups):
                    continue
            ok, est, note = _time_filter(
                p, time_start, time_end, clock_map, keep_unknown_time
            )
            if not ok:
                continue
            groups = tuple(sorted({r.group for r in ruleset.classify(text)}))
            res.hits.append(
                Hit(
                    offset=off,
                    line_no=line_no,
                    pc_ms=p.pc_ms or 0,
                    dev_sec=p.dev_sec if p.dev_valid else None,
                    dev_valid=p.dev_valid,
                    dev_est=est,
                    time_note=note,
                    pc_raw=p.pc_raw,
                    pc_kind=p.pc_kind,
                    level=p.level,
                    groups=groups,
                    snippet=text.strip()[:400],
                )
            )
            res.candidates = n + 1
            if len(res.hits) >= limit:
                res.truncated = True
                break
            if progress and n % 2000 == 0:
                progress(min(total, off), total, len(res.hits))
            if cancel and n % 2000 == 0 and cancel():
                break
        res.elapsed = time.time() - t0
        return res

    with source.map() as mm:
        starts: set[int] = set()
        for alt in query.alternatives:
            positives = [t for t in alt if not t.exclude]
            if not positives:
                continue
            literal = [t for t in positives if t.regex is None]
            if literal:
                anchor = max(literal, key=lambda t: len(t.value))
                needle = _term_bytes(anchor, query.case_sensitive)
                ok = _find_literal(
                    mm,
                    needle,
                    total,
                    query.case_sensitive,
                    starts,
                    cancel,
                    MAX_CANDIDATES,
                    anchor.value if not query.case_sensitive else None,
                )
            else:
                ok = _find_regex(mm, positives[0].regex, total, starts, cancel, MAX_CANDIDATES)
            if not ok:
                return res
            if progress:
                progress(total, total, len(starts))
            if len(starts) >= MAX_CANDIDATES:
                res.truncated = True
                break

        res.candidates = len(starts)
        ordered = sorted(starts)[: max(limit * 4, 200_000)]
        line_nos, _ = _assign_line_numbers(mm, total, ordered)
        tracker = PCDateTracker(base_date=source.start_date)
        last_pc = None

        for off in ordered:
            e = mm.find(b"\n", off)
            if e < 0:
                e = total
            raw = mm[off:e]
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            text = decode_bytes(raw)
            if scope == "events" and not ruleset.classify(text):
                continue
            # Re-check all terms on the actual line (anchor may be one of many).
            ok = False
            for alt in query.alternatives:
                positives = [t for t in alt if not t.exclude]
                if not positives:
                    continue
                if all(t.hit(text, raw, query.case_sensitive) for t in positives) and not any(
                    t.hit(text, raw, query.case_sensitive) for t in alt if t.exclude
                ):
                    ok = True
                    break
            if not ok:
                continue
            p = parse_line(raw, line_nos.get(off, 0), off, tracker, last_pc)
            last_pc = p.pc_ms
            if query.levels and p.level not in query.levels:
                continue
            if query.groups:
                groups = {r.group for r in ruleset.classify(text)}
                if not (groups & query.groups):
                    continue
            ok_time, dev_est, time_note = _time_filter(
                p, time_start, time_end, clock_map, keep_unknown_time
            )
            if not ok_time:
                continue
            groups = tuple(sorted({r.group for r in ruleset.classify(text)}))
            res.hits.append(
                Hit(
                    offset=off,
                    line_no=p.line_no,
                    pc_ms=p.pc_ms or 0,
                    dev_sec=p.dev_sec if p.dev_valid else None,
                    dev_valid=p.dev_valid,
                    dev_est=dev_est,
                    time_note=time_note,
                    pc_raw=p.pc_raw,
                    pc_kind=p.pc_kind,
                    level=p.level,
                    groups=groups,
                    snippet=text.strip()[:400],
                )
            )
            if len(res.hits) >= limit:
                res.truncated = True
                break
            if progress and len(res.hits) % 500 == 0:
                progress(total, total, len(res.hits))
            if cancel and len(res.hits) % 256 == 0 and cancel():
                break

    res.elapsed = time.time() - t0
    return res
