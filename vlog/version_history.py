"""Parse the bundled CHANGELOG into version-history entries."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .resources import resource_path

_HEADER_RE = re.compile(r"^##\s+(\d+\.\d+\.\d+)\s*(?:[—-]\s*(.*))?$")


@dataclass
class VersionEntry:
    version: str
    date: str
    core_title: str
    bullets: list[str]

    @property
    def label(self) -> str:
        return f"v{self.version}"


def _candidates() -> list[Path]:
    out: list[Path] = []
    if getattr(sys, "frozen", False):
        out.append(Path(sys.executable).resolve().parent / "CHANGELOG.md")
    out.append(Path(__file__).resolve().parents[1] / "CHANGELOG.md")
    try:
        out.append(Path(resource_path("CHANGELOG.md")))
    except Exception:
        pass
    return out


def changelog_path() -> Optional[Path]:
    for path in _candidates():
        if path.is_file():
            return path
    return None


def current_version() -> str:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "VERSION")
    candidates.append(Path(__file__).resolve().parents[1] / "VERSION")
    try:
        candidates.append(Path(resource_path("VERSION")))
    except Exception:
        pass
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text.lstrip("v")
        except OSError:
            pass
    return "1.0.0"


def parse_changelog(text: str) -> list[VersionEntry]:
    entries: list[VersionEntry] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    current: Optional[dict] = None
    for raw in lines:
        line = raw.strip()
        match = _HEADER_RE.match(line)
        if match:
            if current and current["version"]:
                entries.append(_finish(current))
            current = {
                "version": match.group(1),
                "date": (match.group(2) or "").strip(),
                "core_title": "",
                "bullets": [],
            }
            continue
        if current is None or not current["version"]:
            continue
        if not line or line.startswith("#") or line.startswith("---"):
            continue
        if line.startswith(("- ", "* ")):
            current["bullets"].append(line[2:].strip())
        elif not current["core_title"]:
            current["core_title"] = line.rstrip("：:").strip()
    if current and current["version"]:
        entries.append(_finish(current))
    return entries


def _finish(data: dict) -> VersionEntry:
    title = data.get("core_title") or "功能更新"
    return VersionEntry(
        version=data["version"],
        date=data.get("date", ""),
        core_title=title,
        bullets=list(data.get("bullets", [])),
    )


def load_version_history() -> tuple[list[VersionEntry], Optional[Path]]:
    path = changelog_path()
    if path is None:
        return [], None
    try:
        return parse_changelog(path.read_text(encoding="utf-8")), path
    except OSError:
        return [], path
