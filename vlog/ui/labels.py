"""Chinese display labels shared by the UI.

Internal event JSON values stay stable (keyword/run_end/ping_gap, drop/resume)
so existing user configurations remain compatible.
"""
from __future__ import annotations

LEVEL_LABELS = {
    "ERROR": "错误",
    "WARN": "警告",
    "INFO": "信息",
    "DEBUG": "调试",
    "EVENT": "事件",
}

MODE_ITEMS = [
    ("keyword", "关键词匹配"),
    ("run_end", "运行结束推断"),
    ("ping_gap", "网络中断推断"),
]
MODE_LABELS = dict(MODE_ITEMS)
MODE_HINTS = {
    "keyword": "按日志内容匹配；xParam 会依次替换为参数值。最常用。",
    "run_end": "不直接匹配日志；遇到启动锚点时，把上一轮最后一条非空日志记为运行结束。",
    "ping_gap": "不直接匹配日志；同一目标地址的网络探测间隔超过阈值时，记录断开或恢复。",
}

KIND_ITEMS = [
    ("drop", "断开"),
    ("resume", "恢复"),
]
KIND_LABELS = dict(KIND_ITEMS)


def level_label(value: str) -> str:
    return LEVEL_LABELS.get(value, value)


def mode_label(value: str) -> str:
    return MODE_LABELS.get(value, value)


def kind_label(value: str) -> str:
    return KIND_LABELS.get(value, value)


def seconds(value: float) -> str:
    return f"{value:.2f} 秒"
