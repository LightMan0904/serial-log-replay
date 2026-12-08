"""Generic CPU/memory resource-line parsing and aggregation.

The parser intentionally works on common key/value shapes instead of one
vendor's exact log format.  Users can extend field aliases through
``%APPDATA%/VehicleLogLens/resource_aliases.json``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .parser import PCDateTracker, decode_bytes, parse_line
from .settings import config_dir
from .source import LogSource

MAX_SAMPLES = 20_000
MAX_CANDIDATES = 200_000

CPU_ALIASES_DEFAULT: dict[str, list[str]] = {
    "user": ["USER", "USR", "用户"],
    "sys": ["SYS", "SYSTEM", "系统"],
    "wait": ["WAIT", "IOWAIT", "IO_WAIT", "等待"],
    "idle": ["IDLE"],
    "sirq": ["SIRQ", "软中断"],
    "softirq": ["SOFTIRQ"],
    "irq": ["IRQ", "中断"],
    "nice": ["NICE"],
    "steal": ["STEAL"],
}
CPU_DIRECT_ALIASES = [
    "CPU",
    "CPU_USAGE",
    "CPU_USAGE_RATE",
    "CPU_LOAD",
    "CPU_BUSY",
    "USAGE",
    "CPU使用率",
    "CPU占用",
    "CPU占用率",
]
MEM_ALIASES_DEFAULT: dict[str, list[str]] = {
    "total": ["TOTAL", "MEMTOTAL", "RTOL", "RAMTOTAL", "内存总量", "总内存"],
    "free": ["FREE", "MEMFREE", "RAMFREE", "空闲内存", "空闲"],
    "available": ["AVAILABLE", "MEMAVAILABLE", "可用内存", "可用"],
    "buffers": ["BUFF", "BUFFERS", "缓冲区"],
    "cache": ["CACHE", "CACHED", "缓存"],
    "used": ["USED", "MEMUSED", "已用内存", "已用"],
}
MEM_DIRECT_ALIASES = [
    "MEM",
    "MEMORY",
    "MEM_USAGE",
    "MEMORY_USAGE",
    "MEM_PERCENT",
    "内存使用率",
    "内存占用",
    "内存占用率",
]
DEFAULT_EXTRA_ANCHORS = ["cpu:", "mem:", "内存", "memory"]

_BUSY_CPU_KEYS = (
    "user",
    "sys",
    "wait",
    "sirq",
    "softirq",
    "irq",
    "nice",
    "steal",
)

_FIELD_RE = re.compile(
    r"(?<![\w])(?P<key>[A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff_.\-]{0,24}?)"
    r"(?:\s*\((?P<keyunit>[^)]{1,8})\))?\s*[:=：]\s*"
    r"(?P<num>-?\d+(?:\.\d+)?)\s*"
    r"(?P<valunit>%|[KMGTPE]i?B?|B(?:ytes?)?)?(?![A-Za-z])",
    re.IGNORECASE,
)
_TOP_CPU_RE = re.compile(
    r"(?:%?cpu(?:\(s\))?)\s*[:=]\s*"
    r"(?P<us>\d+(?:\.\d+)?)\s*%?\s*us[, ]+"
    r"(?P<sy>\d+(?:\.\d+)?)\s*%?\s*sy[, ]+"
    r".*?(?P<idle>\d+(?:\.\d+)?)\s*%?\s*id",
    re.IGNORECASE,
)
_CPU_CN_RE = re.compile(
    r"(?:CPU|处理器).{0,8}?(?:占用率?|使用率).{0,4}?[:=：]\s*"
    r"(?P<value>\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_MEM_CN_RE = re.compile(
    r"内存.{0,8}?(?:占用率?|使用率).{0,4}?[:=：]\s*"
    r"(?P<value>\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_UNIT_FACTORS = {
    "b": 1.0,
    "byte": 1.0,
    "bytes": 1.0,
    "k": 1024.0,
    "kb": 1024.0,
    "kib": 1024.0,
    "m": 1024.0**2,
    "mb": 1024.0**2,
    "mib": 1024.0**2,
    "g": 1024.0**3,
    "gb": 1024.0**3,
    "gib": 1024.0**3,
    "t": 1024.0**4,
    "tb": 1024.0**4,
    "tib": 1024.0**4,
}


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(key).lower())


def _unit_factor(unit: Optional[str]) -> Optional[float]:
    if not unit:
        return None
    return _UNIT_FACTORS.get(unit.lower().replace(" ", ""))


@dataclass
class ResourceConfig:
    cpu_aliases: dict[str, list[str]] = field(
        default_factory=lambda: {k: list(v) for k, v in CPU_ALIASES_DEFAULT.items()}
    )
    mem_aliases: dict[str, list[str]] = field(
        default_factory=lambda: {k: list(v) for k, v in MEM_ALIASES_DEFAULT.items()}
    )
    cpu_direct_aliases: list[str] = field(
        default_factory=lambda: list(CPU_DIRECT_ALIASES)
    )
    memory_direct_aliases: list[str] = field(
        default_factory=lambda: list(MEM_DIRECT_ALIASES)
    )
    extra_anchors: list[str] = field(
        default_factory=lambda: list(DEFAULT_EXTRA_ANCHORS)
    )
    warnings: list[str] = field(default_factory=list)

    def token_map(self) -> dict[str, tuple[str, str]]:
        out: dict[str, tuple[str, str]] = {}
        for canonical, aliases in self.cpu_aliases.items():
            for alias in aliases:
                out[_norm_key(alias)] = ("cpu", canonical)
        for alias in self.cpu_direct_aliases:
            out[_norm_key(alias)] = ("cpu_direct", "cpu")
        for canonical, aliases in self.mem_aliases.items():
            for alias in aliases:
                out[_norm_key(alias)] = ("mem", canonical)
        for alias in self.memory_direct_aliases:
            out[_norm_key(alias)] = ("mem_direct", "mem")
        return out

    def anchors(self) -> list[str]:
        values = set(self.extra_anchors)
        for aliases in self.cpu_aliases.values():
            values.update(aliases)
        for aliases in self.mem_aliases.values():
            values.update(aliases)
        values.update(self.cpu_direct_aliases)
        values.update(self.memory_direct_aliases)
        return sorted(
            {v.strip() for v in values if len(v.strip()) >= 2},
            key=len,
            reverse=True,
        )


def resource_config_path() -> str:
    return os.path.join(config_dir(), "resource_aliases.json")


def load_resource_config(path: Optional[str] = None) -> ResourceConfig:
    cfg = ResourceConfig()
    path = path or resource_config_path()
    if not os.path.isfile(path):
        return cfg
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        cfg.warnings.append(f"资源别名配置读取失败，已使用内置配置：{exc}")
        return cfg
    if not isinstance(data, dict):
        cfg.warnings.append("资源别名配置不是 JSON 对象，已使用内置配置。")
        return cfg

    for field_name, target in (
        ("cpu_aliases", cfg.cpu_aliases),
        ("memory_aliases", cfg.mem_aliases),
    ):
        raw = data.get(field_name)
        if not isinstance(raw, dict):
            continue
        for canonical, aliases in raw.items():
            if not isinstance(canonical, str) or not isinstance(aliases, list):
                continue
            values = [str(v).strip() for v in aliases if str(v).strip()]
            if values:
                target[canonical.strip().lower()] = values
    extra = data.get("extra_anchors")
    if isinstance(extra, list):
        cfg.extra_anchors.extend(
            str(v).strip() for v in extra if str(v).strip()
        )
    for key, target in (
        ("cpu_direct_aliases", cfg.cpu_direct_aliases),
        ("memory_direct_aliases", cfg.memory_direct_aliases),
    ):
        raw = data.get(key)
        if isinstance(raw, list):
            values = [str(v).strip() for v in raw if str(v).strip()]
            if values:
                target[:] = values
    return cfg


def save_resource_config(config: ResourceConfig, path: Optional[str] = None) -> str:
    path = path or resource_config_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    payload = {
        "version": 1,
        "cpu_aliases": {
            key: list(values) for key, values in config.cpu_aliases.items()
        },
        "memory_aliases": {
            key: list(values) for key, values in config.mem_aliases.items()
        },
        "cpu_direct_aliases": list(config.cpu_direct_aliases),
        "memory_direct_aliases": list(config.memory_direct_aliases),
        "extra_anchors": list(config.extra_anchors),
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


@dataclass
class ResourceSample:
    line_no: int
    offset: int
    pc_ms: Optional[int]
    dev_sec: Optional[int]
    text: str
    cpu_fields: dict[str, float] = field(default_factory=dict)
    cpu_busy: Optional[float] = None
    mem_bytes: dict[str, float] = field(default_factory=dict)
    mem_used: Optional[float] = None
    mem_used_pct: Optional[float] = None
    mem_units_known: bool = False

    @property
    def has_cpu(self) -> bool:
        return self.cpu_busy is not None or bool(self.cpu_fields)

    @property
    def has_memory(self) -> bool:
        return (
            self.mem_used_pct is not None
            or bool(self.mem_bytes)
        )


def _cpu_fields_from_text(
    text: str, token_map: dict[str, tuple[str, str]]
) -> tuple[dict[str, float], Optional[float]]:
    fields: dict[str, float] = {}
    direct: Optional[float] = None
    for match in _FIELD_RE.finditer(text):
        key = _norm_key(match.group("key"))
        if key not in token_map:
            continue
        kind, canonical = token_map[key]
        try:
            value = float(match.group("num"))
        except ValueError:
            continue
        if value < 0 or value > 100:
            continue
        unit = match.group("valunit") or ""
        if kind == "cpu":
            fields[canonical] = value
        elif kind == "cpu_direct" and (unit == "%" or value <= 100):
            direct = value

    # Common top-style line: "%Cpu(s): 3.4 us, 7.1 sy, 89.5 id"
    top = _TOP_CPU_RE.search(text)
    if top:
        try:
            fields.setdefault("user", float(top.group("us")))
            fields.setdefault("sys", float(top.group("sy")))
            fields.setdefault("idle", float(top.group("idle")))
            # The "%Cpu(s): ... us/sy/id" shape is more precise than a
            # direct "CPU: number" token on the same line.
            direct = None
        except ValueError:
            pass
    chinese = _CPU_CN_RE.search(text)
    if chinese:
        try:
            direct = float(chinese.group("value"))
        except ValueError:
            pass
    return fields, direct


def _mem_fields_from_text(
    text: str,
    token_map: dict[str, tuple[str, str]],
) -> tuple[dict[str, float], Optional[float], bool]:
    fields: dict[str, float] = {}
    direct: Optional[float] = None
    units_known = True
    for match in _FIELD_RE.finditer(text):
        key = _norm_key(match.group("key"))
        if key not in token_map:
            continue
        kind, canonical = token_map[key]
        try:
            value = float(match.group("num"))
        except ValueError:
            continue
        if value < 0:
            continue
        unit = match.group("valunit") or match.group("keyunit") or ""
        if kind == "mem_direct":
            if unit == "%" or value <= 100:
                direct = value
            continue
        factor = _unit_factor(unit)
        if factor is None:
            units_known = False
            continue
        fields[canonical] = value * factor

    chinese = _MEM_CN_RE.search(text)
    if chinese:
        try:
            direct = float(chinese.group("value"))
        except ValueError:
            pass
    return fields, direct, units_known and bool(fields)


def parse_resource_line(
    text: str,
    config: Optional[ResourceConfig] = None,
) -> tuple[
    dict[str, float],
    Optional[float],
    dict[str, float],
    Optional[float],
    Optional[float],
    bool,
]:
    """Return cpu fields, cpu busy, mem bytes, mem used, mem pct, units known."""
    cfg = config or ResourceConfig()
    token_map = cfg.token_map()
    low = text.lower()
    has_cpu_marker = bool(re.search(r"\bcpu\b|处理器", low))
    has_mem_marker = bool(re.search(r"\bmem(?:ory)?\b|内存", low))

    cpu_fields, direct_cpu = _cpu_fields_from_text(text, token_map)
    cpu_busy: Optional[float] = None
    if direct_cpu is not None and (has_cpu_marker or cpu_fields):
        cpu_busy = direct_cpu
    elif "idle" in cpu_fields:
        cpu_busy = 100.0 - cpu_fields["idle"]
    elif cpu_fields:
        cpu_busy = sum(cpu_fields.get(k, 0.0) for k in _BUSY_CPU_KEYS)
    if cpu_busy is not None:
        cpu_busy = max(0.0, min(100.0, cpu_busy))
    if not cpu_fields and cpu_busy is None:
        cpu_fields = {}

    mem_bytes, direct_mem, units_known = _mem_fields_from_text(text, token_map)
    mem_used: Optional[float] = None
    mem_used_pct: Optional[float] = direct_mem
    total = mem_bytes.get("total")
    if total and total > 0:
        if "available" in mem_bytes:
            mem_used = total - mem_bytes["available"]
        elif "free" in mem_bytes and (
            "buffers" in mem_bytes or "cache" in mem_bytes
        ):
            mem_used = (
                total
                - mem_bytes.get("free", 0.0)
                - mem_bytes.get("buffers", 0.0)
                - mem_bytes.get("cache", 0.0)
            )
        elif "free" in mem_bytes:
            mem_used = total - mem_bytes["free"]
        elif "used" in mem_bytes:
            mem_used = mem_bytes["used"]
        if mem_used is not None:
            mem_used = max(0.0, min(total, mem_used))
            mem_used_pct = mem_used * 100.0 / total
    if mem_used_pct is not None:
        mem_used_pct = max(0.0, min(100.0, mem_used_pct))

    if not has_cpu_marker and len(cpu_fields) < 2 and cpu_busy is None:
        cpu_fields = {}
        cpu_busy = None
    if not has_mem_marker and len(mem_bytes) < 2 and mem_used_pct is None:
        mem_bytes = {}
        mem_used_pct = None
        mem_used = None

    return (
        cpu_fields,
        cpu_busy,
        mem_bytes,
        mem_used,
        mem_used_pct,
        units_known,
    )


@dataclass
class ResourceSeries:
    samples: list[ResourceSample] = field(default_factory=list)
    _seen_keys: set = field(default_factory=set, repr=False)
    revision: int = 0
    cpu_count: int = 0
    mem_count: int = 0
    cpu_sum: float = 0.0
    mem_sum: float = 0.0
    cpu_peak: Optional[float] = None
    mem_peak: Optional[float] = None
    cpu_peak_sample: Optional[ResourceSample] = None
    mem_peak_sample: Optional[ResourceSample] = None
    latest_cpu_sample: Optional[ResourceSample] = None
    latest_mem_sample: Optional[ResourceSample] = None

    def add(self, sample: ResourceSample) -> bool:
        has_cpu = sample.has_cpu
        has_mem = sample.has_memory
        if not has_cpu and not has_mem:
            return False
        key = sample.offset if sample.offset > 0 else ("line", sample.line_no)
        if key in self._seen_keys:
            return False
        self._seen_keys.add(key)
        self.samples.append(sample)
        self.revision += 1
        if has_cpu and sample.cpu_busy is not None:
            self.cpu_count += 1
            self.cpu_sum += sample.cpu_busy
            self.latest_cpu_sample = sample
            if self.cpu_peak is None or sample.cpu_busy > self.cpu_peak:
                self.cpu_peak = sample.cpu_busy
                self.cpu_peak_sample = sample
        if has_mem and sample.mem_used_pct is not None:
            self.mem_count += 1
            self.mem_sum += sample.mem_used_pct
            self.latest_mem_sample = sample
            if self.mem_peak is None or sample.mem_used_pct > self.mem_peak:
                self.mem_peak = sample.mem_used_pct
                self.mem_peak_sample = sample
        elif has_mem:
            self.latest_mem_sample = sample
        if len(self.samples) > MAX_SAMPLES:
            self._trim()
        return True

    def _trim(self) -> None:
        keep: list[ResourceSample] = []
        for i, sample in enumerate(self.samples):
            if i == 0 or i == len(self.samples) - 1 or i % 2 == 0:
                keep.append(sample)
        peaks = {id(self.cpu_peak_sample), id(self.mem_peak_sample)}
        for p in (self.cpu_peak_sample, self.mem_peak_sample):
            if p is not None and all(id(s) != id(p) for s in keep):
                keep.append(p)
        keep.sort(key=lambda s: s.line_no)
        self.samples = keep

    @property
    def has_cpu(self) -> bool:
        return self.cpu_count > 0

    @property
    def has_memory(self) -> bool:
        return self.mem_count > 0 or self.latest_mem_sample is not None

    @property
    def avg_cpu(self) -> Optional[float]:
        return self.cpu_sum / self.cpu_count if self.cpu_count else None

    @property
    def avg_mem(self) -> Optional[float]:
        return self.mem_sum / self.mem_count if self.mem_count else None


class ResourceTracker:
    def __init__(self, config: Optional[ResourceConfig] = None):
        self.config = config or ResourceConfig()
        self.series = ResourceSeries()

    def feed(
        self,
        text: str,
        pc_ms: Optional[int] = None,
        dev_sec: Optional[int] = None,
        line_no: int = 0,
        offset: int = 0,
    ) -> Optional[ResourceSample]:
        (
            cpu_fields,
            cpu_busy,
            mem_bytes,
            mem_used,
            mem_pct,
            units_known,
        ) = parse_resource_line(text, self.config)
        if not cpu_fields and cpu_busy is None and not mem_bytes and mem_pct is None:
            return None
        sample = ResourceSample(
            line_no=line_no,
            offset=offset,
            pc_ms=pc_ms,
            dev_sec=dev_sec,
            text=text,
            cpu_fields=cpu_fields,
            cpu_busy=cpu_busy,
            mem_bytes=mem_bytes,
            mem_used=mem_used,
            mem_used_pct=mem_pct,
            mem_units_known=units_known,
        )
        return sample if self.series.add(sample) else None


def _candidate_starts(mm, anchors: list[bytes], cancel=None) -> list[int]:
    starts: set[int] = set()
    total = len(mm)
    for anchor in anchors:
        pos = 0
        while True:
            hit = mm.find(anchor, pos)
            if hit < 0:
                break
            starts.add(mm.rfind(b"\n", 0, hit) + 1)
            pos = hit + 1
            if len(starts) >= MAX_CANDIDATES:
                return sorted(starts)
        if cancel and cancel():
            break
    return sorted(starts)


def scan_resources(
    source: LogSource,
    index,
    config: Optional[ResourceConfig] = None,
    progress: Optional[Callable[[int, int, str], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> ResourceSeries:
    cfg = config or load_resource_config()
    tracker = ResourceTracker(cfg)
    total = source.size
    if total <= 0 or index is None or index.count <= 0:
        return tracker.series
    anchors = []
    seen: set[bytes] = set()
    for anchor in cfg.anchors():
        for variant in (anchor, anchor.lower(), anchor.upper()):
            raw = variant.encode("utf-8", "ignore")
            if raw and raw not in seen:
                seen.add(raw)
                anchors.append(raw)
    with source.map() as mm:
        starts = _candidate_starts(mm, anchors, cancel)
    if progress:
        progress(0, total, "分析资源占用")
    parse_tracker = PCDateTracker(source.start_date)
    for n, off in enumerate(starts):
        if cancel and cancel():
            break
        try:
            row = index.row_for_offset(off)
            _o, raw = source.read_line_at(off)
            p = parse_line(raw, row + 1, off, parse_tracker, index.pc(row) or 0)
            tracker.feed(p.text, p.pc_ms, p.dev_sec if p.dev_valid else None, row + 1, off)
        except Exception:
            pass
        if progress and n % 100 == 0:
            progress(int((n + 1) * total / max(1, len(starts))), total, "分析资源占用")
    if progress:
        progress(total, total, "资源分析完成")
    return tracker.series


def format_bytes(value: Optional[float]) -> str:
    if value is None:
        return "-"
    n = float(value)
    if abs(n) >= 1024.0**3:
        return f"{n / 1024.0**3:.1f} GB"
    if abs(n) >= 1024.0**2:
        return f"{n / 1024.0**2:.1f} MB"
    if abs(n) >= 1024.0:
        return f"{n / 1024.0:.1f} KB"
    return f"{n:.0f} B"
