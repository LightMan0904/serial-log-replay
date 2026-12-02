"""Locate bundled resources in source and PyInstaller builds."""
from __future__ import annotations

import os
import sys


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)
