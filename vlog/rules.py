"""Minimal rule set kept for the optional "events only" search scope.

v0.2 uses dynamic event definitions (eventdefs.py); this module intentionally
contains no product-specific patterns.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    label: str
    pattern: str
    kind: str = "point"
    dedupe_ms: int = 0
    confidence: str = "high"

    def matches(self, text: str) -> bool:
        return self.pattern in text

    @property
    def anchor(self) -> bytes:
        return self.pattern.encode("utf-8")


@dataclass
class RuleSet:
    product: str = "generic"
    version: str = ""
    rules: list = field(default_factory=list)
    alarm_types: dict = field(default_factory=dict)
    scan: dict = field(default_factory=dict)
    scan_anchors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    source_path: str = ""

    def by_id(self, rule_id):
        return None

    def groups(self):
        return {}

    def classify(self, text):
        return []

    def alarm_name(self, type_id):
        return ""

    def build_anchor_regex(self):
        return re.compile(rb"(?!)")

    def anchors(self):
        return []


def load_rules(path: Optional[str] = None) -> RuleSet:
    return RuleSet()


def default_rules_path() -> str:
    return ""
