"""PC <-> device clock mapping.

The logs contain many lines without a device timestamp (kernel/netdev/ICMP).
Use nearby lines that have both clocks to estimate the device time of those
lines.  Never invent a mapping when no sample is close enough.
"""
from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ClockMap:
    samples: list[tuple[int, int]] = field(default_factory=list)  # (pc_ms, dev_sec)
    max_gap_ms: int = 10 * 60 * 1000
    _pcs: list[int] = field(default_factory=list)

    def add(self, pc_ms: int, dev_sec: int) -> None:
        if pc_ms and dev_sec:
            self.samples.append((int(pc_ms), int(dev_sec)))

    def build(self) -> None:
        self.samples.sort()
        if len(self.samples) > 20000:
            step = max(1, len(self.samples) // 20000)
            self.samples = self.samples[::step]
        self._pcs = [x[0] for x in self.samples]

    @property
    def global_offset_s(self) -> int:
        """Median (device - PC) in seconds."""
        if not self.samples:
            return 0
        vals = [dev - pc // 1000 for pc, dev in self.samples]
        return int(statistics.median(vals))

    def estimate(self, pc_ms: Optional[int]) -> tuple[Optional[int], int]:
        """Return (estimated_dev_sec, confidence 0..2).

        confidence: 2 = nearest sample within max_gap, 1 = global median,
        0 = no samples (unknown).
        """
        if not self.samples:
            return None, 0
        if not pc_ms:
            return None, 1
        pcs = self._pcs or [x[0] for x in self.samples]
        i = bisect.bisect_left(pcs, pc_ms)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.samples):
                dist = abs(self.samples[j][0] - pc_ms)
                if best is None or dist < best[0]:
                    best = (dist, self.samples[j])
        if best and best[0] <= self.max_gap_ms:
            pc0, dev0 = best[1]
            return int(dev0 + (pc_ms - pc0) / 1000.0), 2
        return int(pc_ms // 1000 + self.global_offset_s), 1
