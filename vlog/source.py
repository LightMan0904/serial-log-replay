"""File probing, chunked reads, mmap scans and live tail support."""
from __future__ import annotations

import mmap
import os
import re
import time
from dataclasses import dataclass
from typing import Iterator, Optional

from .parser import decode_bytes, parse_pc_filename_date

CHUNK = 4 * 1024 * 1024
TAIL_CHUNK = 2 * 1024 * 1024


@dataclass
class Probe:
    path: str
    size: int
    mtime: float
    start_date: object
    kind: str  # securecrt | rtf | empty | unknown
    has_bom: bool
    first_line: str = ""
    last_line: str = ""

    @property
    def age_s(self) -> float:
        return max(0.0, time.time() - self.mtime)


def probe_file(path: str) -> Probe:
    st = os.stat(path)
    size = st.st_size
    head = b""
    tail = b""
    with open(path, "rb") as f:
        head = f.read(min(size, 64 * 1024))
        if size > 64 * 1024:
            f.seek(max(0, size - 128 * 1024))
            tail = f.read()
    has_bom = head.startswith(b"\xef\xbb\xbf")
    if size == 0 or (has_bom and len(head) <= 3):
        kind = "empty"
    elif head.lstrip().startswith(b"{\\rtf"):
        kind = "rtf"
    elif re.match(rb"^\xef\xbb\xbf?\[\d{1,2}:\d{2}:\d{2}", head):
        kind = "securecrt"
    elif b"2026-" in head or b"2025-" in head or b"2027-" in head:
        kind = "securecrt"
    else:
        kind = "unknown"

    def _last_text(blob: bytes) -> str:
        lines = [x for x in blob.splitlines() if x.strip()]
        return decode_bytes(lines[-1])[:300] if lines else ""

    return Probe(
        path=path,
        size=size,
        mtime=st.st_mtime,
        start_date=parse_pc_filename_date(path),
        kind=kind,
        has_bom=has_bom,
        first_line=decode_bytes(head.splitlines()[0])[:300] if head else "",
        last_line=_last_text(tail),
    )


def is_open_by_other(path: str) -> bool:
    """Windows: is another process holding the file open?

    SecureCRT keeps the recording log open; a closed log can be opened with
    share mode 0.  This distinguishes "still recording but momentarily idle"
    from "recording finished 10 seconds ago" better than mtime alone.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        generic_read = 0x80000000
        open_existing = 3
        file_attribute_normal = 0x80
        invalid = wt.HANDLE(-1).value
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateFileW
        create.argtypes = [
            wt.LPCWSTR,
            wt.DWORD,
            wt.DWORD,
            wt.LPVOID,
            wt.DWORD,
            wt.DWORD,
            wt.HANDLE,
        ]
        create.restype = wt.HANDLE
        close = kernel32.CloseHandle
        close.argtypes = [wt.HANDLE]
        close.restype = wt.BOOL
        h = create(
            str(path), generic_read, 0, None, open_existing, file_attribute_normal, None
        )
        if h == invalid:
            err = ctypes.get_last_error()
            return err in (32, 33)  # ERROR_SHARING_VIOLATION / ERROR_LOCK_VIOLATION
        close(h)
        return False
    except Exception:
        return False


def detect_record_state(probe: Probe, wait_s: float = 1.2) -> tuple[str, str]:
    """Heuristic: live / likely / finished.  Never claims more than it knows."""
    if probe.kind in ("rtf", "empty", "unknown"):
        return "finished", "文件不是可分析的串口文本日志"
    if is_open_by_other(probe.path):
        return "live", "文件被其他进程打开（疑似正在录制）"
    try:
        s1 = os.stat(probe.path).st_size
        if wait_s > 0:
            time.sleep(wait_s)
        s2 = os.stat(probe.path).st_size
    except OSError:
        return "finished", "文件已不可访问"
    if s2 > s1:
        return "live", "检测到文件在增长"
    if probe.last_line and (
        "reboot: Restarting system" in probe.last_line
        or "Sent SIGTERM to all processes" in probe.last_line
    ):
        return "finished", "末行是关机/重启标记"
    if probe.age_s < 15:
        return "likely", f"最后写入 {probe.age_s:.0f} 秒前，可能仍在录制"
    return "finished", f"最后写入 {probe.age_s/60:.1f} 分钟前"


class LogSource:
    """Read-only view of one log file.

    A single file handle is used for random reads; scans use a short-lived
    mmap so a growing file never leaves a stale mapping behind.
    """

    def __init__(
        self,
        path: str,
        *,
        display_path: Optional[str] = None,
        display_size: Optional[int] = None,
        start_date=None,
        cleanup_path: Optional[str] = None,
        source_format: str = "text",
    ):
        self.path = path
        self.display_path = display_path or path
        self.source_format = source_format
        self.probe = probe_file(path)
        self.start_date = start_date or self.probe.start_date
        self.display_size = (
            int(display_size) if display_size is not None else self.probe.size
        )
        self._cleanup_path = cleanup_path
        self._fh = None
        self._size = self.probe.size
        self._tail_pos = 0
        self._tail_partial = b""

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None
        if self._cleanup_path:
            try:
                os.remove(self._cleanup_path)
            except OSError:
                pass
            self._cleanup_path = None

    @property
    def size(self) -> int:
        try:
            return os.stat(self.path).st_size
        except OSError:
            return self._size

    def _handle(self):
        if self._fh is None or self._fh.closed:
            self._fh = open(self.path, "rb")
        return self._fh

    def refresh(self) -> int:
        self._size = self.size
        return self._size

    # -- scanning ----------------------------------------------------------
    def map(self):
        """Context manager yielding a read-only mmap of the current size."""
        source = self

        class _Map:
            def __enter__(self_inner):
                source._fh = source._handle()
                size = source.refresh()
                if size <= 0:
                    raise ValueError("empty file")
                self_inner.mm = mmap.mmap(
                    source._fh.fileno(), 0, access=mmap.ACCESS_READ
                )
                self_inner.size = size
                return self_inner.mm

            def __exit__(self_inner, *exc):
                try:
                    self_inner.mm.close()
                except Exception:
                    pass
                return False

        return _Map()

    def iter_lines(
        self, start: int = 0, end: Optional[int] = None, chunk: int = CHUNK
    ) -> Iterator[tuple[int, bytes]]:
        fh = self._handle()
        end = self.size if end is None else min(end, self.size)
        pos = start
        partial = b""
        while pos < end:
            fh.seek(pos)
            data = fh.read(min(chunk, end - pos))
            if not data:
                break
            base = pos - len(partial)
            blob = partial + data
            idx = 0
            while True:
                nl = blob.find(b"\n", idx)
                if nl < 0:
                    break
                raw = blob[idx:nl]
                if raw.endswith(b"\r"):
                    raw = raw[:-1]
                yield base + idx, raw
                idx = nl + 1
            partial = blob[idx:]
            pos += len(data)
        if partial:
            raw = partial[:-1] if partial.endswith(b"\r") else partial
            yield end - len(partial), raw

    def read_line_at(self, offset: int, max_len: int = 1_000_000) -> tuple[int, bytes]:
        fh = self._handle()
        size = self.size
        offset = max(0, min(offset, size))
        fh.seek(offset)
        # Most serial lines are < 4 KB; read in small chunks so random access is
        # cheap for the all-lines view and event scan.
        chunk = 4096 if max_len > 4096 else max_len
        data = b""
        while len(data) < min(max_len, size - offset):
            part = fh.read(min(chunk, max_len - len(data), size - offset - len(data)))
            if not part:
                break
            data += part
            if b"\n" in part:
                break
            chunk *= 4
        nl = data.find(b"\n")
        if nl < 0:
            nl = len(data)
        raw = data[:nl]
        if raw.endswith(b"\r"):
            raw = raw[:-1]
        return offset, raw

    def read_context(
        self, offset: int, before: int = 20, after: int = 20
    ) -> tuple[list[tuple[int, bytes]], int]:
        """Return (lines, index_of_target).  Expands the window if needed.

        At file start/end there may be fewer than ``before``/``after`` lines;
        return what exists instead of falling back to a single line.
        """
        size = self.size
        window = 256 * 1024
        for _ in range(6):
            start = max(0, offset - window)
            end = min(size, offset + window)
            fh = self._handle()
            fh.seek(start)
            data = fh.read(end - start)
            if data.endswith(b"\r"):
                data = data[:-1]
            parts = data.split(b"\n")
            if end == size and parts and parts[-1] == b"":
                parts = parts[:-1]
            idx = None
            acc = start
            spans: list[tuple[int, int]] = []
            for i, part in enumerate(parts):
                p_start = acc
                p_end = acc + len(part)
                spans.append((p_start, p_end))
                if p_start <= offset <= p_end + 1:
                    idx = i
                acc = p_end + 1
            if idx is None:
                break
            enough_before = idx >= before or start == 0
            enough_after = (len(parts) - idx - 1) >= after or end == size
            if enough_before and enough_after:
                lo = max(0, idx - before)
                hi = min(len(parts), idx + after + 1)
                ret = []
                for i in range(lo, hi):
                    raw = parts[i][:-1] if parts[i].endswith(b"\r") else parts[i]
                    ret.append((spans[i][0], raw))
                return ret, idx - lo
            if start == 0 and end == size:
                break
            window *= 2
        # Fallback: only the target line (e.g. weird/truncated window).
        off, raw = self.read_line_at(offset)
        return [(off, raw)], 0

    # -- live tail ---------------------------------------------------------
    def reset_tail(self, pos: Optional[int] = None) -> None:
        self._tail_pos = self.size if pos is None else pos
        self._tail_partial = b""

    def read_new(self) -> tuple[bool, list[tuple[int, bytes]]]:
        """Return (reset, lines).  Keeps a partial line for the next poll."""
        size = self.size
        if size < self._tail_pos:
            self._tail_pos = 0
            self._tail_partial = b""
            return True, []
        if size == self._tail_pos:
            return False, []
        fh = self._handle()
        pos = self._tail_pos
        collected: list[tuple[int, bytes]] = []
        while pos < size and len(collected) < 20000:
            fh.seek(pos)
            data = fh.read(min(TAIL_CHUNK, size - pos))
            if not data:
                break
            base = pos - len(self._tail_partial)
            blob = self._tail_partial + data
            idx = 0
            while True:
                nl = blob.find(b"\n", idx)
                if nl < 0:
                    break
                raw = blob[idx:nl]
                if raw.endswith(b"\r"):
                    raw = raw[:-1]
                collected.append((base + idx, raw))
                idx = nl + 1
            self._tail_partial = blob[idx:]
            pos += len(data)
        self._tail_pos = pos
        return False, collected

    def last_lines(self, n: int = 200, max_bytes: int = 256 * 1024) -> list[str]:
        size = self.size
        start = max(0, size - max_bytes)
        fh = self._handle()
        fh.seek(start)
        data = fh.read()
        lines = data.splitlines()[-n:]
        return [decode_bytes(x)[:400] for x in lines]
