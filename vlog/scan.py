"""Line-number helper used by search candidates."""
from __future__ import annotations

CHUNK_MB = 32


def _assign_line_numbers(mm, total: int, starts: list[int], chunk_mb: int = CHUNK_MB):
    out: dict[int, int] = {}
    if not starts:
        line_base = 0
        pos = 0
        while pos < total:
            end = min(pos + chunk_mb * 1024 * 1024, total)
            line_base += mm[pos:end].count(b"\n")
            pos = end
        return out, line_base + (0 if mm[-1:] == b"\n" else 1)

    chunk = chunk_mb * 1024 * 1024
    idx = 0
    line_base = 0
    pos = 0
    while pos < total:
        end = min(pos + chunk, total)
        if end < total:
            nl = mm.find(b"\n", end)
            if nl >= 0:
                end = nl + 1
        data = mm[pos:end]
        prev_rel = 0
        ln = line_base + 1
        while idx < len(starts) and starts[idx] < end:
            rel = starts[idx] - pos
            if rel < 0:
                idx += 1
                continue
            ln += data.count(b"\n", prev_rel, rel)
            out[starts[idx]] = ln
            prev_rel = rel
            idx += 1
        line_base += data.count(b"\n")
        pos = end
    return out, line_base + (0 if mm[-1:] == b"\n" else 1)
