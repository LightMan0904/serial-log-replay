"""Dynamic event engine: keyword events + run-end / ping-gap inference."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .clock import ClockMap
from .eventdefs import EventDef
from .parser import DEV_COMPACT_RE, DEV_RE, ParsedLine

_PING_RE = re.compile(r"64 bytes from ([0-9.]+):")


@dataclass
class EventHit:
    event_id: str
    title: str
    offset: int = 0
    line_no: int = 0
    pc_ms: int = 0
    dev_sec: Optional[int] = None
    dev_est: Optional[int] = None
    time_note: str = ""
    matched: str = ""
    param: str = ""
    occurrence: int = 0
    note: str = ""
    text: str = ""

    @property
    def device_text(self) -> str:
        if self.dev_sec:
            return f"{self.dev_sec}"
        return ""


class DynamicEventEngine:
    def __init__(
        self,
        defs: list[EventDef],
        clock: Optional[ClockMap] = None,
        source=None,
        index=None,
    ):
        self.defs = [d for d in defs if d.enabled]
        self.clock = clock or ClockMap()
        self.source = source
        self.index = index
        self.counts: dict[str, int] = {d.id: 0 for d in self.defs}
        self.hits: dict[str, list[EventHit]] = {d.id: [] for d in self.defs}
        self._occurrence: dict[str, int] = {d.id: 0 for d in self.defs}
        self._last_hit_pc: dict[str, int] = {}
        self.last_nonempty: Optional[tuple[int, int, int, Optional[int], str]] = None
        # (offset, line_no, pc_ms, dev_sec, text)
        self.run_start_pc: Optional[int] = None
        self.run_open = False
        self.last_run_start_pc = 0
        self.last_ping: dict[str, tuple[int, int, int, Optional[int]]] = {}
        self.last_ping_target = ""
        self.event_lines = 0

    # ------------------------------------------------------------------
    def _estimate_dev(self, pc_ms: int) -> tuple[Optional[int], int]:
        return self.clock.estimate(pc_ms) if self.clock else (None, 0)

    def _add_hit(
        self,
        ed: EventDef,
        offset: int,
        line_no: int,
        pc_ms: int,
        dev_sec: Optional[int],
        matched: str = "",
        param: str = "",
        note: str = "",
        text: str = "",
    ) -> None:
        if pc_ms:
            last = self._last_hit_pc.get(ed.id, 0)
            if ed.dedupe_seconds and last and pc_ms - last < ed.dedupe_seconds * 1000:
                return
            self._last_hit_pc[ed.id] = pc_ms
        dev_est = None
        if not dev_sec and pc_ms:
            dev_est, _ = self._estimate_dev(pc_ms)
        self._occurrence[ed.id] = self._occurrence.get(ed.id, 0) + 1
        hit = EventHit(
            event_id=ed.id,
            title=ed.title,
            offset=offset,
            line_no=line_no,
            pc_ms=pc_ms,
            dev_sec=dev_sec,
            dev_est=dev_est,
            matched=matched,
            param=param,
            occurrence=self._occurrence[ed.id],
            note=note,
            text=text[:600],
        )
        self.counts[ed.id] = self.counts.get(ed.id, 0) + 1
        lst = self.hits.setdefault(ed.id, [])
        if len(lst) < 20000:
            lst.append(hit)
        self.event_lines += 1

    # ------------------------------------------------------------------
    def process_line(self, p: ParsedLine, text: str) -> None:
        """Feed every line (live mode) or candidate lines (full scan)."""
        lower = text.lower()
        was_nonempty = bool(text.strip())

        # keyword events
        for ed in self.defs:
            if ed.mode != "keyword":
                continue
            m = ed.matches_keyword(text, lower)
            if m:
                self._add_hit(
                    ed,
                    p.offset,
                    p.line_no,
                    p.pc_ms or 0,
                    p.dev_sec if p.dev_valid else None,
                    matched=m[0],
                    param=m[1],
                    text=text,
                )

        # run-end: close previous run when a start anchor appears
        for ed in self.defs:
            if ed.mode != "run_end":
                continue
            if any(k.lower() in lower for k in ed.start_keywords):
                pc = p.pc_ms or 0
                if self.run_open and pc and self.last_run_start_pc and pc - self.last_run_start_pc < 60000:
                    # Multiple boot-stage prints of the same startup.
                    self.last_nonempty = (p.offset, p.line_no, pc, p.dev_sec if p.dev_valid else None, text)
                    return
                if self.run_open:
                    self._close_run(ed, p, text)
                self.run_open = True
                self.run_start_pc = pc
                self.last_run_start_pc = pc
                if was_nonempty:
                    self.last_nonempty = (p.offset, p.line_no, pc, p.dev_sec if p.dev_valid else None, text)
                return

        # ping gap inference
        if _PING_RE.search(text):
            self._process_ping(p, text)

        if was_nonempty:
            self.last_nonempty = (
                p.offset,
                p.line_no,
                p.pc_ms or 0,
                p.dev_sec if p.dev_valid else None,
                text,
            )

    # ------------------------------------------------------------------
    def _prev_nonempty_from_index(self, before_offset: int, start_pc: int = 0):
        if not self.source or not self.index:
            return None
        row = self.index.row_for_offset(before_offset - 1)
        for r in range(row, max(-1, row - 2000), -1):
            off = self.index.offsets[r]
            if off >= before_offset:
                continue
            pc = self.index.pc(r) or 0
            # Skip the bootloader prelude immediately before a startup anchor.
            if start_pc and pc and pc >= start_pc - 5000:
                continue
            _o, raw = self.source.read_line_at(off)
            text = raw.decode("utf-8", "replace")
            if not text.strip():
                continue
            dev = None
            dm = DEV_RE.search(raw[:400]) or DEV_COMPACT_RE.search(raw[:400])
            if dm:
                try:
                    import datetime as _dt

                    y, mo, d, h, mi, s = (int(x) for x in dm.groups())
                    if 2000 <= y <= 2100:
                        dev = int(
                            _dt.datetime(y, mo, d, h, mi, s, tzinfo=_dt.timezone.utc).timestamp()
                        )
                except ValueError:
                    pass
            return off, r + 1, pc, dev, text
        return None

    def _close_run(self, ed: EventDef, start_line: ParsedLine, start_text: str) -> None:
        prev = self.last_nonempty
        if self.index and self.source:
            found = self._prev_nonempty_from_index(
                start_line.offset, start_line.pc_ms or 0
            )
            if found:
                prev = found
        if not prev:
            return
        off, line_no, pc, dev, text = prev
        note = f"下一条启动：{_fmt_pc(start_line.pc_ms)}"
        self._add_hit(ed, off, line_no, pc, dev, matched="推断：启动前最后一条", note=note, text=text)

    def finalize(self, last_offset: int = 0, last_line_no: int = 0, file_end: bool = True) -> None:
        if not file_end:
            return
        for ed in self.defs:
            if ed.mode != "run_end":
                continue
            prev = self.last_nonempty
            if self.index and self.source and last_offset:
                found = self._prev_nonempty_from_index(last_offset + 1)
                if found:
                    prev = found
            if prev:
                off, line_no, pc, dev, text = prev
                self._add_hit(
                    ed,
                    off,
                    line_no,
                    pc,
                    dev,
                    matched="推断：文件最后一条",
                    note="文件结束（未确认）",
                    text=text,
                )

    # ------------------------------------------------------------------
    def _process_ping(self, p: ParsedLine, text: str) -> None:
        m = _PING_RE.search(text)
        if not m:
            return
        target = m.group(1)
        pc = p.pc_ms or 0
        dev = p.dev_sec if p.dev_valid else None
        if self.last_ping_target and target != self.last_ping_target:
            # A different ping target starts a new measurement session; the
            # switch itself is not a physical link outage.
            self.last_ping.clear()
        self.last_ping_target = target
        prev = self.last_ping.get(target)
        if prev and pc and prev[0] and pc - prev[0] >= 0:
            gap = pc - prev[0]
            for ed in self.defs:
                if ed.mode != "ping_gap":
                    continue
                if gap >= ed.gap_seconds * 1000 and gap > 0:
                    if ed.kind == "drop":
                        self._add_hit(
                            ed,
                            prev[1],
                            prev[2],
                            prev[0],
                            prev[3],
                            matched="64 bytes from",
                            note=f"中断 {gap/1000:.1f}s，目标 {target}",
                            text="",
                        )
                    elif ed.kind == "resume":
                        self._add_hit(
                            ed,
                            p.offset,
                            p.line_no,
                            pc,
                            dev,
                            matched="64 bytes from",
                            note=f"恢复，目标 {target}，中断 {gap/1000:.1f}s",
                            text=text,
                        )
        self.last_ping[target] = (pc, p.offset, p.line_no, dev)

    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        events = []
        for ed in self.defs:
            hits = self.hits.get(ed.id, [])
            events.append(
                {
                    "id": ed.id,
                    "title": ed.title,
                    "count": self.counts.get(ed.id, 0),
                    "hits": hits,
                    "enabled": ed.enabled,
                    "mode": ed.mode,
                    "color": ed.color,
                }
            )
        off = self.clock.global_offset_s if self.clock else 0
        return {"events": events, "offset_median_s": off, "event_lines": self.event_lines}


def _fmt_pc(pc_ms: Optional[int]) -> str:
    if not pc_ms:
        return "-"
    import datetime as _dt

    return _dt.datetime.fromtimestamp(pc_ms / 1000, _dt.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S.%f"
    )[:-3]
