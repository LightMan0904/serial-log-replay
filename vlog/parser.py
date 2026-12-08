"""Log line parsing for SecureCRT serial logs.

The log is a mix of four physical line shapes:
  * app log   ``[PC]2026-10-19 09:15:10 INFO  :[tid][tick] msg -- Func 1/2``
  * event     ``[PC]Evt: Gen: start: ... GpsTm=... (2026-... )``
  * raw/kernel ``[PC]ppp0 DEVICE_LINKED`` (no device time at all)
  * banner    ``[PC][20261030_14:21:10.800 ]``

Lines are frequently fragmented/interleaved by the serial capture, so parsing
must be tolerant: search for timestamps instead of matching the whole line.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
from dataclasses import dataclass, field
from typing import Optional

# PC prefix: [09:15:14:417] / [09:15:14.417] / [9:15:14]
PC_RE = re.compile(rb"^\[(\d{1,2}):(\d{2}):(\d{2})[:.](\d{3})\]")
PC_RE_NO_MS = re.compile(rb"^\[(\d{1,2}):(\d{2}):(\d{2})\]")
# SecureCRT can also be configured to log a full date/time or an epoch stamp.
PC_DT_RE = re.compile(
    rb"^\[(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T](\d{1,2}):(\d{2}):(\d{2})(?:[.:](\d{1,3}))?\]"
)
PC_COMPACT_RE = re.compile(
    rb"^\[?(\d{4})(\d{2})(\d{2})[_ T]?(\d{2}):(\d{2}):(\d{2})(?:[.:](\d{1,3}))?\]?"
)
PC_EPOCH_RE = re.compile(rb"^\[(\d{10})(?:\.(\d{1,6}))?\]")
PC_EPOCH_MS_RE = re.compile(rb"^\[(\d{13})\]")
# RTF-wrapped serial logs often prefix each physical line with the capture
# channel and a wall-clock time, e.g. "串4 12:02:40 ...".
RTF_LINE_RE = re.compile(rb"^\xe4\xb8\xb2(\d+)\s+(\d{1,2}):(\d{2}):(\d{2})(?:\s|$)")
# Device date/time inside the line (may be followed by junk/split text).
DEV_RE = re.compile(rb"(20\d{2})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})")
DEV_COMPACT_RE = re.compile(rb"(20\d{2})(\d{2})(\d{2})[_ T](\d{2}):(\d{2}):(\d{2})")
LEVEL_RE = re.compile(rb"\b(INFO|WARN|ERROR|DEBUG)\s*:")
EVT_RE = re.compile(rb"Evt\s*=\s*(\d+)\s*\(([^)]*)\)")

_LEVEL_MAP = {
    b"INFO": "INFO",
    b"WARN": "WARN",
    b"ERROR": "ERROR",
    b"DEBUG": "DEBUG",
}

_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


def decode_bytes(raw: bytes) -> str:
    """Decode one physical line: UTF-8 first, GB18030 fallback, replace last."""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


def _to_sec(y: int, mo: int, d: int, h: int, mi: int, s: int) -> int:
    try:
        return int(
            _dt.datetime(y, mo, d, h, mi, s, tzinfo=_dt.timezone.utc).timestamp()
        )
    except ValueError:
        return 0


def parse_pc_filename_date(path: str) -> _dt.date:
    """Infer the recording date from a log filename.

    SecureCRT and MobaXterm use several filename layouts, including
    ``2026-12-08-143742``, ``session-YYYYMMDD-HH-MM-SS`` and
    ``session_20240615_142238``.
    """
    name = os.path.basename(path)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})-\d{6}", name)
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # Compact YYYYMMDD surrounded by non-digits (not a longer number).
    for m in re.finditer(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", name):
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
    try:
        return _dt.datetime.fromtimestamp(os.path.getmtime(path)).date()
    except Exception:
        return _dt.date.today()


@dataclass
class PCDateTracker:
    """Rebuild an absolute PC timestamp from a time-of-day prefix.

    The prefix has no date, so we anchor on the file name date and advance the
    day when the time-of-day wraps around midnight.  This is what makes a
    multi-day, large log sortable without a per-line date.
    """

    base_date: _dt.date
    day_offset: int = 0
    last_tod_ms: Optional[int] = None
    last_pc_ms: Optional[int] = None
    jumps: int = 0

    def _midnight_ms(self) -> int:
        return int(
            _dt.datetime(
                self.base_date.year,
                self.base_date.month,
                self.base_date.day,
                tzinfo=_dt.timezone.utc,
            ).timestamp()
            * 1000
        )

    def track(self, tod_ms: int) -> int:
        if self.last_tod_ms is not None:
            if tod_ms + 12 * 3600_000 < self.last_tod_ms:
                self.day_offset += 1
            elif tod_ms - 12 * 3600_000 > self.last_tod_ms:
                # PC clock was moved backwards; keep the day, do not invent one.
                self.jumps += 1
        self.last_tod_ms = tod_ms
        self.last_pc_ms = (
            self._midnight_ms() + self.day_offset * 86_400_000 + tod_ms
        )
        return self.last_pc_ms


@dataclass
class ParsedLine:
    raw: bytes
    line_no: int
    offset: int
    pc_ms: Optional[int] = None
    dev_sec: Optional[int] = None
    dev_valid: bool = False
    level: str = ""
    has_pc: bool = False
    is_event: bool = False
    pc_raw: str = ""
    pc_kind: str = ""
    dev_raw: str = ""
    _text: Optional[str] = field(default=None, repr=False)

    @property
    def text(self) -> str:
        if self._text is None:
            self._text = decode_bytes(self.raw)
        return self._text

    @property
    def display_time(self) -> Optional[int]:
        """Device time when valid, else PC time (used for sorting/filters)."""
        if self.dev_valid and self.dev_sec:
            return self.dev_sec
        return None


_BOM = b"\xef\xbb\xbf"


def _strip_bom(raw: bytes) -> bytes:
    return raw[3:] if raw.startswith(_BOM) else raw


def _ms_from_ms(v: str | bytes | None) -> int:
    if not v:
        return 0
    s = v.decode("ascii", "ignore") if isinstance(v, bytes) else str(v)
    s = (s + "000")[:3]
    try:
        return int(s)
    except ValueError:
        return 0


def _wall_ms(y: int, mo: int, d: int, h: int, mi: int, s: int, ms: int = 0) -> int:
    return _to_sec(y, mo, d, h, mi, s) * 1000 + ms


def _epoch_ms(sec: int, ms: int = 0) -> int:
    """Unix epoch -> wall-clock ms in the local timezone.

    The rest of the tool formats times as if the local wall clock were UTC, so
    convert the local datetime back to a UTC-naive epoch for consistent display.
    """
    try:
        local = _dt.datetime.fromtimestamp(sec + ms / 1000.0)
        return int(local.replace(tzinfo=_dt.timezone.utc).timestamp() * 1000)
    except (OverflowError, OSError, ValueError):
        return 0



# Flexible time-of-day/full-date prefixes used by different terminal tools.
# SecureCRT's custom log data and MobaXterm's timestamp log type can produce
# several separator/locale combinations, so parse families instead of exact
# strings.
_FLEX_DT_RE = re.compile(
    r"^(?:"
    r"(?P<y>\d{4})[-/.](?P<mo>\d{1,2})[-/.](?P<d>\d{1,2})"
    r"|(?P<mo2>\d{1,2})/(?P<d2>\d{1,2})/(?P<y2>\d{4}|\d{2})"
    r"|(?P<y3>\d{4})(?P<mo3>\d{2})(?P<d3>\d{2})"
    r")"
    r"[ _T-]?"
    r"(?P<h>\d{1,2})[:.-](?P<mi>\d{2})[:.-](?P<s>\d{2})"
    r"(?:[.,:](?P<ms>\d{1,3}))?"
    r"(?:[ _]?(?:[A-Za-z]{1,8}|[+-]\d{2}:?\d{2}))?"
    r"$"
)
_FLEX_COMPACT_DT_RE = re.compile(
    r"^(?P<y>\d{4})(?P<mo>\d{2})(?P<d>\d{2})"
    r"[_ T-]?(?P<h>\d{2})(?P<mi>\d{2})(?P<s>\d{2})"
    r"(?:[.,](?P<ms>\d{1,3}))?$"
)
_FLEX_TIME_RE = re.compile(
    r"^(?P<h>\d{1,2})[:.\-](?P<mi>\d{2})[:.\-](?P<s>\d{2})"
    r"(?:[.,:](?P<ms>\d{1,3}))?$"
)


def _valid_date(y: int, mo: int, d: int) -> bool:
    try:
        _dt.date(y, mo, d)
        return True
    except ValueError:
        return False


def _valid_time(h: int, mi: int, s: int) -> bool:
    return 0 <= h < 24 and 0 <= mi < 60 and 0 <= s < 60


def _flex_clock(ms: str | None) -> int:
    return int(((ms or "0") + "000")[:3])


def _parse_flex_pc_prefix(
    b: bytes, tracker: PCDateTracker
) -> Optional[tuple[int, str, str, int]]:
    """Parse bracketed SecureCRT/MobaXterm timestamp families.

    Returns (pc_ms, raw_prefix, kind, prefix_len) or None.  Only the first
    bracket at the line start is considered, so device/business timestamps in
    the body are never promoted to PC time.
    """
    b = _strip_bom(b)
    if not b.startswith(b"["):
        return None
    end = b.find(b"]")
    if end <= 1:
        return None
    try:
        content = b[1:end].decode("ascii")
    except UnicodeDecodeError:
        return None
    prefix_len = end + 1
    raw = decode_bytes(b[:prefix_len])

    m = _FLEX_COMPACT_DT_RE.match(content)
    if m:
        y, mo, d = int(m.group("y")), int(m.group("mo")), int(m.group("d"))
        h, mi, sec = int(m.group("h")), int(m.group("mi")), int(m.group("s"))
        if _valid_date(y, mo, d) and _valid_time(h, mi, sec):
            pc = _wall_ms(y, mo, d, h, mi, sec, _flex_clock(m.group("ms")))
            tracker.last_pc_ms = pc
            return pc, raw, "compact", prefix_len

    m = _FLEX_DT_RE.match(content)
    if m:
        if m.group("y"):
            y = int(m.group("y"))
            mo = int(m.group("mo"))
            d = int(m.group("d"))
        elif m.group("y3"):
            y = int(m.group("y3"))
            mo = int(m.group("mo3"))
            d = int(m.group("d3"))
        else:
            y = int(m.group("y2"))
            if y < 100:
                y += 2000
            mo = int(m.group("mo2"))
            d = int(m.group("d2"))
        h, mi, sec = int(m.group("h")), int(m.group("mi")), int(m.group("s"))
        if _valid_date(y, mo, d) and _valid_time(h, mi, sec):
            pc = _wall_ms(y, mo, d, h, mi, sec, _flex_clock(m.group("ms")))
            tracker.last_pc_ms = pc
            return pc, raw, "datetime", prefix_len

    m = _FLEX_TIME_RE.match(content)
    if m:
        h, mi, sec = int(m.group("h")), int(m.group("mi")), int(m.group("s"))
        if _valid_time(h, mi, sec):
            tod = h * 3_600_000 + mi * 60_000 + sec * 1_000 + _flex_clock(
                m.group("ms")
            )
            pc = tracker.track(tod)
            return pc, raw, "time", prefix_len
    return None


def parse_pc_prefix(
    raw: bytes, tracker: PCDateTracker
) -> tuple[Optional[int], str, str, int]:
    """Parse the SecureCRT recording timestamp at the start of a line.

    Returns (pc_ms, raw_prefix, kind, prefix_len_bytes).  Handles the standard
    ``[HH:MM:SS:mmm]`` plus full date/time, compact ``YYYYMMDD_HH:MM:SS`` and
    10/13-digit epoch forms.
    """
    b = _strip_bom(raw)
    m = PC_RE.match(b)
    if m:
        tod_ms = (
            int(m.group(1)) * 3_600_000
            + int(m.group(2)) * 60_000
            + int(m.group(3)) * 1_000
            + int(m.group(4))
        )
        return tracker.track(tod_ms), decode_bytes(b[: m.end()]), "time", m.end()
    m = PC_RE_NO_MS.match(b)
    if m:
        tod_ms = (
            int(m.group(1)) * 3_600_000
            + int(m.group(2)) * 60_000
            + int(m.group(3)) * 1_000
        )
        return tracker.track(tod_ms), decode_bytes(b[: m.end()]), "time", m.end()
    m = PC_DT_RE.match(b)
    if m:
        pc = _wall_ms(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            int(m.group(6)),
            _ms_from_ms(m.group(7)),
        )
        tracker.last_pc_ms = pc
        return pc, decode_bytes(b[: m.end()]), "datetime", m.end()
    m = PC_COMPACT_RE.match(b)
    if m:
        pc = _wall_ms(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            int(m.group(6)),
            _ms_from_ms(m.group(7)),
        )
        tracker.last_pc_ms = pc
        return pc, decode_bytes(b[: m.end()]), "compact", m.end()
    m = PC_EPOCH_MS_RE.match(b)
    if m:
        pc = _epoch_ms(int(m.group(1)) // 1000, int(m.group(1)) % 1000)
        tracker.last_pc_ms = pc
        return pc, decode_bytes(b[: m.end()]), "epoch", m.end()
    m = PC_EPOCH_RE.match(b)
    if m:
        sec = int(m.group(1))
        ms = _ms_from_ms(m.group(2))
        pc = _epoch_ms(sec, ms)
        tracker.last_pc_ms = pc
        return pc, decode_bytes(b[: m.end()]), "epoch", m.end()
    m = RTF_LINE_RE.match(b)
    if m:
        tod_ms = (
            int(m.group(2)) * 3_600_000
            + int(m.group(3)) * 60_000
            + int(m.group(4)) * 1_000
        )
        return tracker.track(tod_ms), decode_bytes(b[: m.end()]), "rtf", m.end()
    flexible = _parse_flex_pc_prefix(b, tracker)
    if flexible is not None:
        return flexible
    return None, "", "", 0


def parse_line(
    raw: bytes,
    line_no: int,
    offset: int,
    tracker: PCDateTracker,
    last_pc_ms: Optional[int] = None,
) -> ParsedLine:
    """Parse one physical line.  Never raises on malformed input."""
    pl = ParsedLine(raw=raw, line_no=line_no, offset=offset)
    pc, pc_raw, pc_kind, prefix_len = parse_pc_prefix(raw, tracker)
    if pc is not None:
        pl.pc_ms = pc
        pl.has_pc = True
        pl.pc_raw = pc_raw
        pl.pc_kind = pc_kind
    elif last_pc_ms is not None:
        # Continuation fragment; keep monotonic ordering.
        pl.pc_ms = last_pc_ms

    # Device timestamp: search after the PC prefix so a full-date PC prefix is
    # not mistaken for a device timestamp.
    body = _strip_bom(raw)[prefix_len:]
    head = body[:400]
    dm = DEV_RE.search(head) or DEV_COMPACT_RE.search(head)
    if dm:
        y, mo, d, h, mi, s = (int(x) for x in dm.groups())
        if 2000 <= y <= 2100:
            sec = _to_sec(y, mo, d, h, mi, s)
            if sec:
                pl.dev_sec = sec
                pl.dev_valid = True
                pl.dev_raw = decode_bytes(dm.group(0))

    lm = LEVEL_RE.search(head)
    if lm:
        pl.level = _LEVEL_MAP.get(lm.group(1), "")
    elif b"Evt: Gen" in head:
        pl.level = "EVENT"
        pl.is_event = True

    if b"Evt: Gen" in head:
        pl.is_event = True

    return pl


# ---------------------------------------------------------------------------
# Field extractors (run only on lines that already matched an event anchor).
# These use str regexes for readability; they are called a few thousand times.
# ---------------------------------------------------------------------------

_ALARM_RE = re.compile(r"Evt\s*=\s*(\d+)\s*\(([^)]*)\)")
_ALARM_GPS_RE = re.compile(
    r"GpsTm\s*=\s*(\d+)\s*\((\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\)"
)
_SAVE_ALARM_RE = re.compile(
    r"GpsTm=(\d+),Chnl=(\d+),Ts=(\d+),PicLen=(\d+),AType=(\d+),"
    r"ASeq=(\d+),ATm=(\d+),File=([^)]+)"
)
_UP_LIST_RE = re.compile(
    r"Ctx=(\d+),DevSeq=(\d+),AlarmTm=(\d+),AlarmSeq=(\d+),FileCnt=(\d+)"
)
_UP_INFO_RE = re.compile(
    r"Ctx=(\d+),Size=(\d+),FrmLen=(\d+),File=([^,)\s]+),DevSeq=(\d+)"
)
_UP_PARAM_RE = re.compile(
    r"Ctx=(\d+),Chnl=(\d+),Bgn=(\d+),Dur=(\d+),Media=(\d+),Len=(\d+),"
    r"Fmt=(\d+),Ala=([^,]+),Seq=(\d+),Ts=(\d+),Ver=(\d+),File=([^,)\s]+)"
)
_UP_DATA_END_RE = re.compile(
    r"Ctx=(\d+),OK=(\d+),Err=(\d+),IP=([^,]*),File=([^)]+)"
)
_UP_OVER_SEND_RE = re.compile(
    r"Ctx=(\d+),DevSeq=(\d+),NeedLen=(\d+)(?:!=SendLen=|,SendLen=)(\d+),"
    r"Encrypt=(\d+),File=([^)]+)"
)
_UP_OVER_OK_RE = re.compile(
    r"Ctx=(\d+),(?:PlatSeq|Seq)=(\d+),File=([^)]+)"
)
_UP_OVER_RETRAN_RE = re.compile(r"Ctx=(\d+),Seq=(\d+),Cnt=(\d+).*?File=([^)]+)")
_CTX_RE = re.compile(r"Ctx=(\d+)")
_NET_BUSY_RE = re.compile(r"Ctx=(\d+),CurSend=(\d+),NetStock=(\d+)")
_LOCAL_IP_RE = re.compile(r"local ip = (\d+\.\d+\.\d+\.\d+)")
_GPS_LOST_RE = re.compile(r"Losted \((\d+) => (\d+)\)")
_GPS_BACK_RE = re.compile(r"Comeback \(LostDur=(\d+)\)")
_DISK_STATE_RE = re.compile(r"Disk\[(SD\d+)\] State Change (\d+)>>(\d+)")
_SD_MOUNT_RE = re.compile(r"(SD\d+) FileSystem Mount")
_UDISK_STATUS_RE = re.compile(r"Udisk(\d+) nowStatus:(\d+)")
_USB_DETECT_RE = re.compile(r"Usb: Detected: status=(\d+)")
_DXR_RE = re.compile(
    r"dxr_search: Start: fetch\[([^\]]+)\],Ctx=([^,]+),Tm=(.*?),CnlMask=([^,]+),"
    r"OutType=(\d+),MediaMask=([^,]+)"
)
_QUERY_HANDLE_RE = re.compile(r"Hdl=(\d+)")
_QUERY_BEGIN_RE = re.compile(r"Bgn=(\d+),End=(\d+)")


def extract_alarm(text: str) -> Optional[dict]:
    m = _ALARM_RE.search(text)
    if not m:
        return None
    out = {"type_id": m.group(1), "type_name": m.group(2).strip(), "dev_sec": None}
    g = _ALARM_GPS_RE.search(text)
    if g:
        out["dev_sec"] = _to_sec(
            int(g.group(2)[0:4]),
            int(g.group(2)[5:7]),
            int(g.group(2)[8:10]),
            int(g.group(2)[11:13]),
            int(g.group(2)[14:16]),
            int(g.group(2)[17:19]),
        )
    return out


def extract_save_alarm(text: str) -> Optional[dict]:
    m = _SAVE_ALARM_RE.search(text)
    if not m:
        return None
    return {
        "gps_sec": int(m.group(1)),
        "chnl": int(m.group(2)),
        "ts": int(m.group(3)),
        "pic_len": int(m.group(4)),
        "atype": int(m.group(5)),
        "aseq": int(m.group(6)),
        "atm": int(m.group(7)),
        "file": m.group(8).strip(),
    }


def extract_up_list(text: str) -> Optional[dict]:
    m = _UP_LIST_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "dev_seq": int(m.group(2)),
        "alarm_tm": m.group(3),
        "alarm_seq": int(m.group(4)),
        "file_cnt": int(m.group(5)),
    }


def extract_up_info(text: str) -> Optional[dict]:
    m = _UP_INFO_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "size": int(m.group(2)),
        "frm_len": int(m.group(3)),
        "file": m.group(4).strip(),
        "dev_seq": int(m.group(5)),
    }


def extract_up_param(text: str) -> Optional[dict]:
    m = _UP_PARAM_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "chnl": int(m.group(2)),
        "bgn": int(m.group(3)),
        "dur": int(m.group(4)),
        "media": int(m.group(5)),
        "len": int(m.group(6)),
        "fmt": int(m.group(7)),
        "ala": m.group(8).strip(),
        "seq": int(m.group(9)),
        "ts": int(m.group(10)),
        "ver": int(m.group(11)),
        "file": m.group(12).strip(),
    }


def extract_up_end(text: str) -> Optional[dict]:
    m = _UP_DATA_END_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "ok": int(m.group(2)),
        "err": int(m.group(3)),
        "ip": m.group(4).strip(),
        "file": m.group(5).strip(),
    }


def extract_over_send(text: str) -> Optional[dict]:
    m = _UP_OVER_SEND_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "dev_seq": int(m.group(2)),
        "need_len": int(m.group(3)),
        "send_len": int(m.group(4)),
        "encrypt": int(m.group(5)),
        "file": m.group(6).strip(),
    }


def extract_over_ok(text: str) -> Optional[dict]:
    m = _UP_OVER_OK_RE.search(text)
    if not m:
        return None
    return {"ctx": m.group(1), "plat_seq": int(m.group(2)), "file": m.group(3).strip()}


def extract_over_retran(text: str) -> Optional[dict]:
    m = _UP_OVER_RETRAN_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "seq": int(m.group(2)),
        "cnt": int(m.group(3)),
        "file": m.group(4).strip(),
    }


def extract_ctx(text: str) -> Optional[str]:
    m = _CTX_RE.search(text)
    return m.group(1) if m else None


def extract_net_busy(text: str) -> Optional[dict]:
    m = _NET_BUSY_RE.search(text)
    if not m:
        return None
    return {
        "ctx": m.group(1),
        "cur_send": int(m.group(2)),
        "net_stock": int(m.group(3)),
    }


def extract_local_ip(text: str) -> Optional[str]:
    m = _LOCAL_IP_RE.search(text)
    return m.group(1) if m else None


def extract_gps_lost(text: str) -> Optional[dict]:
    m = _GPS_LOST_RE.search(text)
    if not m:
        return None
    return {"from": int(m.group(1)), "to": int(m.group(2))}


def extract_gps_back(text: str) -> Optional[int]:
    m = _GPS_BACK_RE.search(text)
    return int(m.group(1)) if m else None


def extract_disk_state(text: str) -> Optional[dict]:
    m = _DISK_STATE_RE.search(text)
    if not m:
        return None
    return {"disk": m.group(1), "old": int(m.group(2)), "new": int(m.group(3))}


def extract_sd_mount(text: str) -> Optional[str]:
    m = _SD_MOUNT_RE.search(text)
    return m.group(1) if m else None


def extract_udisk_status(text: str) -> Optional[dict]:
    m = _UDISK_STATUS_RE.search(text)
    if not m:
        return None
    return {"idx": int(m.group(1)), "status": int(m.group(2))}


def extract_usb_detect(text: str) -> Optional[int]:
    m = _USB_DETECT_RE.search(text)
    return int(m.group(1)) if m else None


def extract_dxr(text: str) -> Optional[dict]:
    m = _DXR_RE.search(text)
    if not m:
        return None
    return {
        "disk": m.group(1),
        "ctx": m.group(2),
        "tm": m.group(3).strip(),
        "chn_mask": m.group(4),
        "out_type": int(m.group(5)),
        "media_mask": m.group(6),
    }


def extract_query_handle(text: str) -> Optional[int]:
    m = _QUERY_HANDLE_RE.search(text)
    return int(m.group(1)) if m else None


def fmt_pc(pc_ms: Optional[int]) -> str:
    if not pc_ms:
        return "-"
    return _dt.datetime.fromtimestamp(pc_ms / 1000, _dt.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S.%f"
    )[:-3]


def fmt_dev(dev_sec: Optional[int], valid: bool = True) -> str:
    if not dev_sec:
        return "-"
    s = _dt.datetime.fromtimestamp(dev_sec, _dt.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    return s if valid else s + " (未校时)"
