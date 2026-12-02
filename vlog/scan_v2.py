"""v0.2 full scan: line index + dynamic events."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .dyn_events import DynamicEventEngine
from .eventdefs import EventDef
from .lineindex import LineIndex
from .parser import PCDateTracker, parse_line
from .source import LogSource

CHUNK = 16 * 1024 * 1024


@dataclass
class ScanResult:
    index: LineIndex
    engine: DynamicEventEngine
    elapsed: float
    snapshot: dict


def _anchors(defs: list[EventDef]) -> list[str]:
    out: set[str] = set()
    for ed in defs:
        if not ed.enabled:
            continue
        if ed.mode == "keyword":
            for kw in ed.scan_anchors():
                if kw:
                    out.add(kw)
        elif ed.mode == "run_end":
            for kw in ed.start_keywords:
                if kw:
                    out.add(kw)
        elif ed.mode == "ping_gap":
            for kw in ed.keywords:
                if kw:
                    out.add(kw)
    return sorted(out, key=len, reverse=True)


def _find_anchor(
    mm,
    anchor: bytes,
    total: int,
    starts: set[int],
    cancel,
) -> bool:
    """Exact-case mmap.find first; lower-case chunk scan only if it misses."""
    found = False
    pos = 0
    while True:
        i = mm.find(anchor, pos)
        if i < 0:
            break
        found = True
        starts.add(mm.rfind(b"\n", 0, i) + 1)
        pos = i + 1
        if len(starts) > 600_000:
            return True
    if found:
        return True
    low_anchor = anchor.lower()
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
            i = data.find(low_anchor, idx)
            if i < 0:
                break
            starts.add(pos + data.rfind(b"\n", 0, i) + 1)
            idx = i + 1
            if len(starts) > 600_000:
                return True
        if cancel and cancel():
            return False
        pos = end
    return True


def scan_dynamic(
    source: LogSource,
    defs: list[EventDef],
    progress: Optional[Callable[[int, int, str], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> ScanResult:
    t0 = time.time()
    total = source.size
    if progress:
        progress(0, total, "构建行索引")
    index = LineIndex.build(
        source,
        progress=lambda done, tot: progress and progress(int(done * 0.4), tot, "构建行索引"),
        cancel=cancel,
    )
    if cancel and cancel():
        return ScanResult(index, DynamicEventEngine(defs, index.clock, source, index), 0, {})

    engine = DynamicEventEngine(defs, index.clock, source, index)
    anchors = _anchors(defs)
    if progress:
        progress(int(total * 0.4), total, "扫描事件")
    if anchors:
        starts: set[int] = set()
        with source.map() as mm:
            for i, a in enumerate(anchors):
                ok = _find_anchor(mm, a.encode("utf-8"), total, starts, cancel)
                if progress:
                    progress(
                        int(40 + 35 * (i + 1) / len(anchors)), total, "扫描事件"
                    )
                if not ok or (cancel and cancel()):
                    break
        ordered = sorted(starts)
    else:
        ordered = []

    tracker = PCDateTracker(source.start_date)
    for n, off in enumerate(ordered):
        try:
            row = index.row_for_offset(off)
            _o, raw = source.read_line_at(off)
            p = parse_line(raw, row + 1, off, tracker, index.pc(row) or 0)
            if index.pc(row):
                p.pc_ms = index.pc(row)
                p.has_pc = True
            engine.process_line(p, p.text)
        except Exception:
            pass
        if cancel and n % 1000 == 0 and cancel():
            break
        if progress and n % 500 == 0:
            progress(int(75 + 23 * n / max(1, len(ordered))), total, "扫描事件")

    last_off = index.offsets[-1] if index.count else 0
    engine.finalize(last_off, index.count, True)
    if progress:
        progress(total, total, "完成")
    return ScanResult(index, engine, time.time() - t0, engine.snapshot())
