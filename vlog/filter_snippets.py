"""Persistent storage for short user-defined search phrases."""
from __future__ import annotations

import json
import os
from datetime import datetime

from .settings import config_dir

MAX_ITEMS = 200
MAX_TEXT = 500


def _path() -> str:
    return os.path.join(config_dir(), "filter_snippets.json")


def normalize(text: str) -> str:
    return str(text or "").strip()[:MAX_TEXT]


def load_snippets() -> list[str]:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    raw = data.get("items", []) if isinstance(data, dict) else data
    out: list[str] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        text = normalize(item if isinstance(item, str) else item.get("text", ""))
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out[:MAX_ITEMS]


def save_snippets(items: list[str]) -> list[str]:
    clean: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = normalize(item)
        if not text or text in seen:
            continue
        seen.add(text)
        clean.append(text)
        if len(clean) >= MAX_ITEMS:
            break
    try:
        directory = config_dir()
        os.makedirs(directory, exist_ok=True)
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "version": 1,
                    "saved_at": datetime.now().isoformat(timespec="seconds"),
                    "items": clean,
                },
                f,
                ensure_ascii=False,
                indent=1,
            )
        os.replace(tmp, _path())
    except Exception:
        pass
    return clean


def add_snippet(text: str) -> list[str]:
    items = load_snippets()
    text = normalize(text)
    if text:
        if text in items:
            items.remove(text)
        items.insert(0, text)
    return save_snippets(items)


def remove_snippet(text: str) -> list[str]:
    items = [x for x in load_snippets() if x != normalize(text)]
    return save_snippets(items)
