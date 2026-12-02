"""Tiny JSON settings store (per-user, or portable next to the exe)."""
from __future__ import annotations

import json
import os
from typing import Any

APP_NAME = "VehicleLogLens"


def _dir() -> str:
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.exists(os.path.join(base, "portable.flag")):
        return base
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, APP_NAME)


def config_dir() -> str:
    return _dir()


def settings_path() -> str:
    return os.path.join(_dir(), "settings.json")


def load_settings() -> dict[str, Any]:
    try:
        with open(settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data: dict[str, Any]) -> None:
    try:
        os.makedirs(_dir(), exist_ok=True)
        tmp = settings_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, settings_path())
    except Exception:
        pass
