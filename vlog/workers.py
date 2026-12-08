"""QThread workers for v0.2 scanning/searching."""
from __future__ import annotations

import time

from PySide6.QtCore import QThread, Signal

from .eventdefs import EventDef
from .lineindex import LineIndex
from .resource_metrics import ResourceConfig, scan_resources
from .rtf import convert_rtf
from .rules import RuleSet
from .scan_v2 import ScanResult, scan_dynamic
from .search import Query, search_source
from .source import LogSource


class RtfConvertWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path

    def run(self):
        try:
            self.done.emit(convert_rtf(self.path))
        except Exception as e:
            self.failed.emit(f"{type(e).__name__}: {e}")


class ScanV2Worker(QThread):
    progress = Signal(int, int, str)
    done = Signal(object, float)
    failed = Signal(str)

    def __init__(self, source: LogSource, defs: list[EventDef], parent=None):
        super().__init__(parent)
        self.source = source
        self.defs = defs
        self._cancel = False
        self.result: ScanResult | None = None

    def cancel(self):
        self._cancel = True

    def run(self):
        t0 = time.time()
        try:
            self.result = scan_dynamic(
                self.source,
                self.defs,
                lambda a, b, c: self.progress.emit(a, b, c),
                lambda: self._cancel,
            )
            if not self._cancel:
                self.done.emit(self.result, time.time() - t0)
        except Exception as e:  # pragma: no cover
            self.failed.emit(f"{type(e).__name__}: {e}")


class ResourceScanWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        source: LogSource,
        index=None,
        config: ResourceConfig | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.source = source
        self.index = index
        self.config = config or ResourceConfig()
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            index = self.index
            if index is None:
                index = LineIndex.build(
                    self.source,
                    progress=lambda done, total: self.progress.emit(
                        int(done * 30 / max(1, total)),
                        100,
                        "构建资源索引",
                    ),
                    cancel=lambda: self._cancel,
                )
                if self._cancel:
                    return
            series = scan_resources(
                self.source,
                index,
                self.config,
                progress=lambda a, b, c: self.progress.emit(
                    30 + int(a * 70 / max(1, b)), 100, c
                ),
                cancel=lambda: self._cancel,
            )
            if not self._cancel:
                self.done.emit(series)
        except Exception as e:  # pragma: no cover
            self.failed.emit(f"{type(e).__name__}: {e}")


class SearchWorker(QThread):
    progress = Signal(int, int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        source: LogSource,
        query: Query,
        ruleset: RuleSet,
        scope: str,
        time_start=None,
        time_end=None,
        parent=None,
        line_index=None,
        clock_map=None,
        keep_unknown_time: bool = True,
    ):
        super().__init__(parent)
        self.source = source
        self.query = query
        self.ruleset = ruleset
        self.scope = scope
        self.time_start = time_start
        self.time_end = time_end
        self.line_index = line_index
        self.clock_map = clock_map
        self.keep_unknown_time = keep_unknown_time
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            res = search_source(
                self.source,
                self.query,
                self.ruleset,
                scope=self.scope,
                time_start=self.time_start,
                time_end=self.time_end,
                progress=lambda a, b, c: self.progress.emit(a, b, c),
                cancel=lambda: self._cancel,
                line_index=self.line_index,
                clock_map=self.clock_map,
                keep_unknown_time=self.keep_unknown_time,
            )
            if not self._cancel:
                self.done.emit(res)
        except Exception as e:  # pragma: no cover
            self.failed.emit(f"{type(e).__name__}: {e}")
