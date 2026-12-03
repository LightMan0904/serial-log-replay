"""User-configurable event definitions and built-in product profiles."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Optional

from .settings import config_dir

PROFILE_A = "profile_a"
PROFILE_B = "profile_b"

# xParam is the user-facing fuzzy placeholder.  The older [param]/{param}
# spelling is still accepted for compatibility with existing configurations.
_PLACEHOLDER_RE = re.compile(r"(\[xParam\]|\{xParam\}|xParam|\[param\]|\{param\})")


def has_placeholder(keyword: str) -> bool:
    return bool(_PLACEHOLDER_RE.search(keyword))


def expand_keyword(keyword: str, value: str) -> str:
    """Expand every supported xParam/param placeholder with *value*."""
    out = keyword
    out = out.replace("[xParam]", f"[{value}]")
    out = out.replace("{xParam}", f"{{{value}}}")
    out = out.replace("[param]", f"[{value}]")
    out = out.replace("{param}", f"{{{value}}}")
    # Bare xParam last, so bracketed forms are not replaced twice.
    out = out.replace("xParam", value)
    return out


def keyword_anchors(keyword: str, params: list[str]) -> list[str]:
    """Static fragments/expanded literals usable as full-scan anchors."""
    if not has_placeholder(keyword):
        return [keyword] if keyword else []
    pieces = [x for x in _PLACEHOLDER_RE.split(keyword) if x and not has_placeholder(x)]
    fragments = [x for x in pieces if len(x) >= 2]
    if fragments:
        return fragments
    if params:
        return [expand_keyword(keyword, p) for p in params if p]
    return []


@dataclass
class EventDef:
    id: str
    title: str
    keywords: list[str] = field(default_factory=list)
    params: list[str] = field(default_factory=list)
    case_sensitive: bool = False
    dedupe_seconds: int = 0
    mode: str = "keyword"  # keyword | run_end | ping_gap
    enabled: bool = True
    kind: str = ""  # for ping_gap: drop / resume
    gap_seconds: int = 600
    start_keywords: list[str] = field(default_factory=list)
    builtin: bool = True
    color: str = ""
    notify_enabled: bool = False
    notify_message: str = ""
    notify_duration_s: int = 8
    notify_persistent: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "keywords": list(self.keywords),
            "params": list(self.params),
            "case_sensitive": self.case_sensitive,
            "dedupe_seconds": self.dedupe_seconds,
            "mode": self.mode,
            "enabled": self.enabled,
            "kind": self.kind,
            "gap_seconds": self.gap_seconds,
            "start_keywords": list(self.start_keywords),
            "builtin": self.builtin,
            "color": self.color,
            "notify_enabled": self.notify_enabled,
            "notify_message": self.notify_message,
            "notify_duration_s": self.notify_duration_s,
            "notify_persistent": self.notify_persistent,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EventDef":
        kw = d.get("keywords") or d.get("关键词") or []
        if isinstance(kw, str):
            kw = [x.strip() for x in kw.split("|") if x.strip()]
        params = d.get("params") or d.get("param") or []
        if isinstance(params, str):
            params = [x.strip() for x in params.split(",") if x.strip()]
        try:
            duration = int(d.get("notify_duration_s", 8) or 8)
        except (TypeError, ValueError):
            duration = 8
        return cls(
            id=str(d.get("id") or d.get("标题") or d.get("title") or ""),
            title=str(d.get("title") or d.get("标题") or d.get("id") or ""),
            keywords=[str(x) for x in kw],
            params=[str(x) for x in params],
            case_sensitive=bool(d.get("case_sensitive", False)),
            dedupe_seconds=int(d.get("dedupe_seconds", 0) or 0),
            mode=str(d.get("mode", "keyword")),
            enabled=bool(d.get("enabled", True)),
            kind=str(d.get("kind", "")),
            gap_seconds=int(d.get("gap_seconds", 600) or 600),
            start_keywords=[str(x) for x in (d.get("start_keywords") or [])],
            builtin=bool(d.get("builtin", False)),
            notify_enabled=bool(d.get("notify_enabled", False)),
            notify_message=str(d.get("notify_message", "") or "")[:500],
            notify_duration_s=max(1, min(3600, duration)),
            notify_persistent=bool(d.get("notify_persistent", False)),
        )

    def matches_keyword(self, text: str, lower: str) -> Optional[tuple[str, str]]:
        """Return (actual matched keyword, matched parameter) or None."""
        hay = text if self.case_sensitive else lower
        for kw in self.keywords:
            if not kw:
                continue
            if has_placeholder(kw):
                for p in self.params:
                    expanded = expand_keyword(kw, p)
                    needle = expanded if self.case_sensitive else expanded.lower()
                    if needle and needle in hay:
                        return expanded, p
                continue
            k = kw if self.case_sensitive else kw.lower()
            if k not in hay:
                continue
            if self.params:
                for p in self.params:
                    pp = p if self.case_sensitive else p.lower()
                    if pp in hay:
                        return kw, p
                continue
            return kw, ""
        return None

    def scan_anchors(self) -> list[str]:
        out: list[str] = []
        for kw in self.keywords:
            if not kw:
                continue
            if self.mode == "keyword":
                out.extend(keyword_anchors(kw, self.params))
            else:
                out.append(kw)
        return out

    def validate(self) -> Optional[str]:
        """Return a Chinese validation error, or None."""
        if not self.title.strip():
            return "标题不能为空。"
        if self.notify_enabled:
            if len(self.notify_message) > 500:
                return "提醒内容不能超过 500 个字符。"
            if not (1 <= self.notify_duration_s <= 3600):
                return "提醒显示时长必须在 1–3600 秒之间。"
        if self.mode == "keyword":
            if not self.keywords:
                return "关键词匹配模式至少需要一个关键词。"
            if any(has_placeholder(k) for k in self.keywords) and not self.params:
                return "关键词包含 xParam，但参数值为空，请填写参数值。"
        elif self.mode == "run_end":
            if not self.start_keywords:
                return "运行结束推断模式需要填写启动锚点。"
        elif self.mode == "ping_gap":
            if not self.keywords:
                return "网络中断推断模式需要填写网络探测关键词。"
            if self.kind not in ("drop", "resume"):
                return "请选择网络中断类型：断开或恢复。"
            if self.gap_seconds <= 0:
                return "中断判定阈值必须大于 0 秒。"
        else:
            return "未知的匹配方式。"
        return None


def _profile_a_events() -> list[EventDef]:
    return [
        EventDef("sys_start", "系统启动", ["Starting application"], dedupe_seconds=60),
        EventDef(
            "sys_thread",
            "创建线程和消息队列",
            ["thread app create and open mq -- x_poll_thread"],
        ),
        EventDef(
            "sys_end",
            "系统结束运行",
            mode="run_end",
            start_keywords=["Starting application"],
        ),
        EventDef("acc_off", "熄火", ["ACC OFF"]),
        EventDef("rec_start", "开启录制", ["CMD START RECORD"]),
        EventDef("rec_stop", "结束录制", ["CMD STOP RECORD"]),
        EventDef("mount_up", "挂载存储设备", ["Mount: Node up"]),
        EventDef("mount_down", "卸载存储设备", ["Mount: node down"]),
        EventDef(
            "safety",
            "主动安全告警",
            ["WARNING[xParam]"],
            params=["adas", "dms", "hod", "bsd"],
        ),
        EventDef("upload_start", "附件上传开始", ["Js: Conn: Start (Ctx="]),
        EventDef("upload_end", "附件上传结束", ["Js: DisConn: ok (Ctx="]),
        EventDef(
            "net_busy",
            "附件传输网络阻塞",
            ["pause, net busy"],
        ),
        EventDef("platform_ok", "平台连接成功", ["IPNet: Tcp: Conn: OK"]),
        EventDef("platform_disconn", "平台连接断开", ["IPNet: Tcp: Disconn"]),
        EventDef(
            "phys_drop",
            "网络断开（推断）",
            ["64 bytes from"],
            mode="ping_gap",
            kind="drop",
            gap_seconds=600,
        ),
        EventDef(
            "phys_resume",
            "网络连接（推断）",
            ["64 bytes from"],
            mode="ping_gap",
            kind="resume",
            gap_seconds=600,
        ),
        EventDef(
            "tbox_reset",
            "终端连接计数复位（候选）",
            ["tboxDisConnectCnt=1!"],
            enabled=False,
        ),
    ]


def _profile_b_events() -> list[EventDef]:
    return [
        EventDef(
            "sys_start",
            "系统启动",
            ["System startup", "Starting application"],
            dedupe_seconds=60,
        ),
        EventDef(
            "sys_end",
            "系统结束运行",
            mode="run_end",
            start_keywords=["System startup", "Starting application"],
        ),
        EventDef("shutdown", "正常关机", ["Sent SIGTERM to all processes"]),
        EventDef("rec_start", "开启录制", ["CMD START RECORD"]),
        EventDef("rec_stop", "结束录制", ["CMD STOP RECORD"]),
        EventDef("mount_up", "挂载存储设备", ["FileSystem Mount", "Mount: Node up"]),
        EventDef("mount_down", "卸载存储设备", ["Mount: node down"]),
        EventDef("alarm", "主动安全告警", ["Evt: Gen: start"]),
        EventDef("alarm_save", "告警附件存档", ["Js: SaveAlarmFile"]),
        EventDef("upload_start", "附件上传开始", ["Js: UpFileList: Send"]),
        EventDef("upload_end", "附件上传结束", ["Plat: Over: Rsp: ok"]),
        EventDef("net_busy", "附件传输网络阻塞", ["pause, net busy"]),
        EventDef("platform_ok", "平台连接成功", ["local ip = "]),
        EventDef("platform_disconn", "平台连接断开", ["FlowSum: Ppp down"]),
        EventDef("gps_lost", "定位丢失", ["Gps: Tm: Losted"]),
        EventDef("gps_back", "定位恢复", ["GPS Comeback"]),
    ]


BUILTIN_PROFILES = {
    PROFILE_A: _profile_a_events,
    PROFILE_B: _profile_b_events,
}
PROFILE_LABELS = {
    PROFILE_A: "方案一",
    PROFILE_B: "方案二",
}


def profile_for_path(path: str) -> str:
    # Public build uses two generic profiles; choose A/B in the top bar.
    return PROFILE_A


def user_events_path(profile: str) -> str:
    return os.path.join(config_dir(), "events", f"{profile}.json")


def default_events(profile: str) -> list[EventDef]:
    fn = BUILTIN_PROFILES.get(profile) or BUILTIN_PROFILES[PROFILE_A]
    return fn()


def load_profile(profile: str) -> tuple[list[EventDef], bool]:
    """Load user profile if present; return (events, customized)."""
    p = user_events_path(profile)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            events = [EventDef.from_dict(x) for x in data.get("events", [])]
            if events:
                return events, True
        except Exception:
            pass
    return default_events(profile), False


def save_profile(profile: str, events: list[EventDef]) -> str:
    p = user_events_path(profile)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    payload = {
        "schema": 2,
        "profile": profile,
        "events": [e.to_dict() for e in events],
    }
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    return p


def reset_profile(profile: str) -> None:
    p = user_events_path(profile)
    try:
        os.remove(p)
    except OSError:
        pass


def import_compact(data) -> list[EventDef]:
    """Accept [{'标题','关键词','param'}, ...] or internal list."""
    if isinstance(data, dict) and "events" in data:
        data = data["events"]
    out: list[EventDef] = []
    for i, item in enumerate(data or []):
        e = EventDef.from_dict(item)
        if not e.id:
            e.id = f"custom_{i + 1}"
        # Normalise the compact warning[param] style to the UI xParam token.
        expanded: list[str] = []
        for kw in e.keywords:
            norm = kw.replace("[param]", "[xParam]").replace("{param}", "{xParam}")
            expanded.append(norm)
        e.keywords = expanded or e.keywords
        e.builtin = False
        out.append(e)
    return out


def export_compact(events: list[EventDef]) -> list[dict]:
    out = []
    for e in events:
        item = {
            "标题": e.title,
            "关键词": " | ".join(e.keywords),
            "param": list(e.params),
            "case_sensitive": e.case_sensitive,
            "dedupe_seconds": e.dedupe_seconds,
            "mode": e.mode,
            "enabled": e.enabled,
            "kind": e.kind,
            "gap_seconds": e.gap_seconds,
            "start_keywords": list(e.start_keywords),
            "notify_enabled": e.notify_enabled,
            "notify_message": e.notify_message,
            "notify_duration_s": e.notify_duration_s,
            "notify_persistent": e.notify_persistent,
        }
        out.append(item)
    return out
