"""RTF-wrapped serial log conversion.

The RTF container is only a presentation wrapper: the actual payload is one
text line per physical serial log line.  This module extracts that text with a
small, dependency-free converter and writes a temporary UTF-8 text file that
the existing log pipeline can scan.  It deliberately does not carry character
colour or font markup; those are presentation-only and would add a per-cell
rendering cost to the virtual table.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import sys
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class RtfDocument:
    original_path: str
    original_size: int
    text_path: str
    start_date: _dt.date
    line_count: int
    timestamp_count: int
    date_source: str


# Control words whose entire group is presentation metadata, not log text.
_HEADER_MARKERS = (
    "\\fonttbl",
    "\\colortbl",
    "\\stylesheet",
    "\\info",
    "\\generator",
    "\\pict",
    "\\object",
    "\\header",
    "\\footer",
    "\\listtable",
    "\\listoverridetable",
)

_UNICODE_RE = re.compile(r"\\u(-?\d+)\??")
_HEX_RUN_RE = re.compile(r"(?:\\'[0-9a-fA-F]{2})+")
_FILENAME_DATE_RE = re.compile(
    r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-]?(\d{6})(?!\d)"
)


def _remove_group(text: str, marker: str) -> str:
    """Remove a balanced RTF group starting at the nearest ``{`` before marker."""
    i = text.find(marker)
    if i < 0:
        return text
    start = text.rfind("{", 0, i)
    if start < 0:
        return text
    depth = 0
    for j in range(start, len(text)):
        ch = text[j]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[:start] + text[j + 1 :]
    return text[:start]


def _codepage_from_header(text: str) -> str:
    m = re.search(r"\\ansicpg(\d+)", text[:4096])
    if not m:
        return "cp1252"
    cp = int(m.group(1))
    if cp in (936, 54936):
        return "gb18030"
    if cp == 65001:
        return "utf-8"
    if cp in (1252, 0):
        return "cp1252"
    try:
        return f"cp{cp}"
    except ValueError:
        return "cp1252"


def _unicode_char(match: re.Match) -> str:
    cp = int(match.group(1))
    if cp < 0:
        cp += 65536
    try:
        return chr(cp)
    except ValueError:
        return ""


def _decode_hex_run(match: re.Match, codec: str) -> str:
    raw = b"".join(
        bytes((int(h, 16),))
        for h in re.findall(r"\\'([0-9a-fA-F]{2})", match.group(0))
    )
    try:
        return raw.decode(codec, "replace")
    except LookupError:
        return raw.decode("cp1252", "replace")


def _filename_date(name: str) -> Optional[_dt.date]:
    m = _FILENAME_DATE_RE.search(name)
    if not m:
        return None
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _creation_datetime(path: str):
    st = os.stat(path)
    ts = getattr(st, "st_birthtime", None)
    if ts is None:
        ts = st.st_ctime if os.name == "nt" else st.st_mtime
    try:
        return _dt.datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        try:
            return _dt.datetime.fromtimestamp(st.st_mtime)
        except (OverflowError, OSError, ValueError):
            return _dt.datetime.now()


def _guess_start_date(path: str, timestamps: list[tuple[int, int, int]]) -> tuple[_dt.date, str]:
    name_date = _filename_date(os.path.basename(path))
    if name_date is not None:
        return name_date, "文件名日期"

    created = _creation_datetime(path)
    base = created.date()
    if timestamps:
        h, m, s = timestamps[0]
        first_tod = h * 3600 + m * 60 + s
        save_tod = created.hour * 3600 + created.minute * 60 + created.second
        # The file is normally saved after the log tail.  If the first logged
        # time-of-day is later than the save time-of-day, the log started on
        # the previous calendar day.
        if first_tod > save_tod:
            base -= _dt.timedelta(days=1)
    return base, "文件创建日期"


def _extract_text(raw: bytes) -> tuple[str, str]:
    text = raw.decode("latin1")
    codec = _codepage_from_header(text)

    # Header tables live at the start; avoid rescanning the whole payload for
    # each marker on large files.
    header_len = min(len(text), 65536)
    header = text[:header_len]
    for marker in _HEADER_MARKERS:
        header = _remove_group(header, marker)
    text = header + text[header_len:]

    # Unicode escapes come first: every RTF \uN is followed by a one-char
    # fallback in this format (usually '?'), which must be consumed too.
    text = _UNICODE_RE.sub(_unicode_char, text)

    # Hex escapes are ANSI-codepage bytes.  Convert whole contiguous runs so a
    # double-byte GBK character is decoded as one unit.
    if "\\'" in text:
        text = _HEX_RUN_RE.sub(lambda m: _decode_hex_run(m, codec), text)

    text = re.sub(r"\\(?:line|par) ?", "\n", text)

    # Preserve escaped braces/backslashes while stripping RTF group braces.
    text = (
        text.replace("\\\\", "\ue000")
        .replace("\\{", "\ue001")
        .replace("\\}", "\ue002")
        .replace("{", "")
        .replace("}", "")
    )
    text = (
        text.replace("\ue000", "\\")
        .replace("\ue001", "{")
        .replace("\ue002", "}")
    )

    # Drop remaining control words and control symbols.
    text = re.sub(r"\\(?:[a-zA-Z]+-?\d* ?|[^a-zA-Z])", "", text)
    text = text.replace("\\", "").replace("\x00", "")

    # Drop RTF header residue before the first timestamped serial line.
    first_stamp = re.search(r"串\d+\s+\d{1,2}:\d{2}:\d{2}\s", text)
    if first_stamp and first_stamp.start() > 0:
        text = text[first_stamp.start() :]

    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines), codec


def _rtf_temp_candidates() -> list[str]:
    """Writable locations for the converted RTF text, in preference order.

    ``tempfile``'s default directory discovery can fail when the app is
    launched by file association (different working directory / process
    context).  Do not rely solely on TEMP; use the app's own cache directories,
    including a portable cache next to the executable for locked-down hosts.
    """
    directories: list[str] = []
    for env_name in ("LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env_name)
        if base:
            directories.append(os.path.join(base, "VehicleLogLens", "rtf-cache"))
    # Portable fallback: next to the exe in a packaged build, or the project
    # root when running from source.
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    directories.append(os.path.join(app_dir, ".rtf-cache"))
    user_home = os.path.expanduser("~")
    if user_home and user_home != "~":
        directories.append(os.path.join(user_home, ".vehicleloglens", "rtf-cache"))
    for env_name in ("TEMP", "TMP"):
        base = os.environ.get(env_name)
        if base:
            directories.append(base)
    return directories


def _write_converted_text(text: str) -> str:
    errors: list[str] = []
    tried: set[str] = set()
    for directory in _rtf_temp_candidates():
        key = os.path.abspath(directory)
        if key in tried:
            continue
        tried.add(key)
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
            continue
        # Avoid tempfile.mkstemp here: with some file-association launch
        # contexts its default temp-dir probe can spin/fail on locked-down
        # hosts.  Use a bounded create-exclusive loop in each chosen dir.
        for _ in range(16):
            path = os.path.join(
                directory, "vll_rtf_" + os.urandom(6).hex() + ".txt"
            )
            try:
                f = open(path, "x", encoding="utf-8", newline="\n")
            except FileExistsError:
                continue
            except OSError as exc:
                errors.append(f"{directory}: {exc}")
                break
            try:
                with f:
                    f.write(text)
                    if text and not text.endswith("\n"):
                        f.write("\n")
                return path
            except OSError as exc:
                try:
                    os.remove(path)
                except OSError:
                    pass
                errors.append(f"{directory}: {exc}")
                break
    detail = "; ".join(errors[:3]) if errors else "没有可用的临时目录"
    raise OSError(f"无法创建 RTF 转换临时文件：{detail}")


def convert_rtf(path: str) -> RtfDocument:
    """Convert one RTF serial log to a temporary UTF-8 text file.

    Raises ValueError when the file is not a timestamped serial log.
    """
    st = os.stat(path)
    raw = open(path, "rb").read()
    text, _codec = _extract_text(raw)
    if not text:
        raise ValueError("RTF 中没有可显示的文本内容")

    stamps = [
        (int(h), int(mi), int(s))
        for h, mi, s in re.findall(
            r"(?m)^串\d+\s+(\d{1,2}):(\d{2}):(\d{2})\s", text
        )
    ]
    if not stamps:
        raise ValueError("RTF 中没有发现可识别的串口时间前缀")

    start_date, date_source = _guess_start_date(path, stamps)
    temp_path = _write_converted_text(text)

    return RtfDocument(
        original_path=path,
        original_size=st.st_size,
        text_path=temp_path,
        start_date=start_date,
        line_count=len(text.splitlines()),
        timestamp_count=len(stamps),
        date_source=date_source,
    )


def discard_document(doc: RtfDocument) -> None:
    try:
        os.remove(doc.text_path)
    except OSError:
        pass
