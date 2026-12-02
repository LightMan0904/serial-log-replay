"""Full-line offset index + PC time array, used by the all-lines view."""
from __future__ import annotations

import bisect
from array import array
from typing import Callable, Optional

from .clock import ClockMap
from .parser import (
    DEV_COMPACT_RE,
    DEV_RE,
    PCDateTracker,
    parse_pc_prefix,
)
from .source import LogSource


class LineIndex:
    def __init__(self, source: Optional[LogSource] = None):
        self.source = source
        self.offsets: array = array("Q")
        self.pc_ms: array = array("q")  # -1 = unknown (full mode only)
        self.clock = ClockMap()
        self._built = False
        self.lazy = False
        self.anchor_rows: list[int] = []
        self.anchor_pcs: list[int] = []
        self._pc_cache: dict[int, int] = {}

    @property
    def count(self) -> int:
        return len(self.offsets)

    def append(self, offset: int, pc_ms: Optional[int]) -> None:
        self.offsets.append(offset)
        if not self.lazy:
            self.pc_ms.append(int(pc_ms) if pc_ms else -1)

    def row_for_offset(self, offset: int) -> int:
        return max(0, bisect.bisect_right(self.offsets, offset) - 1)

    def pc(self, row: int) -> Optional[int]:
        if 0 <= row < len(self.pc_ms):
            v = self.pc_ms[row]
            return v if v > 0 else None
        if not self.lazy or not self.source or not (0 <= row < self.count):
            return None
        cached = self._pc_cache.get(row)
        if cached is not None:
            return cached if cached > 0 else None
        rows = self.anchor_rows
        if not rows:
            return None
        i = bisect.bisect_right(rows, row) - 1
        if i < 0:
            return None
        base_row = rows[i]
        base_pc = self.anchor_pcs[i]
        off = self.offsets[row]
        _o, raw = self.source.read_line_at(off)
        import datetime as _dt

        base_dt = _dt.datetime.fromtimestamp(base_pc / 1000, _dt.timezone.utc)
        tracker = PCDateTracker(base_dt.date())
        pc, _rawp, kind, _plen = parse_pc_prefix(raw, tracker)
        if pc and kind == "time":
            # Anchor carries the date; if the sampled row is later we may have
            # crossed midnight.
            tod = pc % 86_400_000
            base_tod = base_pc % 86_400_000
            if tod + 12 * 3600_000 < base_tod:
                pc += 86_400_000
        if pc:
            self._pc_cache[row] = pc
            if len(self._pc_cache) > 5000:
                self._pc_cache.clear()
            return pc
        return None

    @classmethod
    def build(
        cls,
        source: LogSource,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> "LineIndex":
        idx = cls(source)
        total = source.size
        lazy = total > 100 * 1024 * 1024
        idx.lazy = lazy
        tracker = PCDateTracker(source.start_date)
        if lazy:
            # Large files: offsets only; PC time is resolved lazily from a
            # coarse anchor every 1000 lines.  This keeps opening a large log
            # practical (the full per-line regex/index was ~40 s).
            with source.map() as mm:
                pos = 0
                line_start = 0
                n = 0
                while line_start < total:
                    nl = mm.find(b"\n", pos)
                    idx.offsets.append(line_start)
                    if n % 1000 == 0:
                        raw = mm[line_start : min(total, line_start + 160)]
                        pc = parse_pc_prefix(raw, tracker)[0]
                        idx.anchor_rows.append(n)
                        idx.anchor_pcs.append(pc or 0)
                    if n % 500 == 0:
                        raw = mm[line_start : (total if nl < 0 else nl)]
                        dm = DEV_RE.search(raw[:400]) or DEV_COMPACT_RE.search(raw[:400])
                        if dm:
                            y, mo, d, h, mi, s = (int(x) for x in dm.groups())
                            if 2000 <= y <= 2100:
                                try:
                                    import datetime as _dt

                                    sec = int(
                                        _dt.datetime(
                                            y, mo, d, h, mi, s, tzinfo=_dt.timezone.utc
                                        ).timestamp()
                                    )
                                    pc0 = idx.anchor_pcs[-1] if idx.anchor_pcs else 0
                                    if pc0:
                                        idx.clock.add(pc0, sec)
                                except ValueError:
                                    pass
                    n += 1
                    if progress and n % 50000 == 0:
                        progress(line_start, total)
                    if cancel and n % 50000 == 0 and cancel():
                        break
                    if nl < 0:
                        break
                    pos = nl + 1
                    line_start = pos
            idx.clock.build()
            if progress:
                progress(total, total)
            return idx

        def fast_tod(mm, s: int) -> Optional[int]:
            try:
                if mm[s] != 91 or mm[s + 13] != 93:
                    return None
                if (
                    mm[s + 3] != 58
                    or mm[s + 6] != 58
                    or mm[s + 9] not in (58, 46)
                ):
                    return None
                h = (mm[s + 1] - 48) * 10 + (mm[s + 2] - 48)
                mi = (mm[s + 4] - 48) * 10 + (mm[s + 5] - 48)
                se = (mm[s + 7] - 48) * 10 + (mm[s + 8] - 48)
                ms = (
                    (mm[s + 10] - 48) * 100
                    + (mm[s + 11] - 48) * 10
                    + (mm[s + 12] - 48)
                )
                if not (0 <= h < 24 and 0 <= mi < 60 and 0 <= se < 60):
                    return None
                return tracker.track(h * 3_600_000 + mi * 60_000 + se * 1_000 + ms)
            except (IndexError, TypeError):
                return None

        with source.map() as mm:
            pos = 0
            line_start = 0
            n = 0
            while line_start < total:
                nl = mm.find(b"\n", pos)
                end = total if nl < 0 else nl
                pc = fast_tod(mm, line_start)
                if pc is None:
                    raw = mm[line_start : min(total, line_start + 160)]
                    pc = parse_pc_prefix(raw, tracker)[0]
                idx.append(line_start, pc)
                if n % 20 == 0:
                    raw = mm[line_start:end]
                    dm = DEV_RE.search(raw[:400]) or DEV_COMPACT_RE.search(raw[:400])
                    if dm:
                        y, mo, d, h, mi, s = (int(x) for x in dm.groups())
                        if 2000 <= y <= 2100 and pc:
                            try:
                                import datetime as _dt

                                sec = int(
                                    _dt.datetime(
                                        y, mo, d, h, mi, s, tzinfo=_dt.timezone.utc
                                    ).timestamp()
                                )
                                idx.clock.add(pc, sec)
                            except ValueError:
                                pass
                n += 1
                if progress and n % 50000 == 0:
                    progress(line_start, total)
                if cancel and n % 50000 == 0 and cancel():
                    break
                if nl < 0:
                    break
                pos = nl + 1
                line_start = pos
        idx.clock.build()
        if progress:
            progress(total, total)
        return idx
