#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Copyright (c) 2026 L19h4Man. All rights reserved.
"""VehicleLogLens entry point."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from vlog.resources import resource_path
from vlog.ui.i18n import install_chinese_translations
from vlog.ui.main_window import MainWindow


def _set_app_icon(app: QApplication):
    path = resource_path("assets/app_icon.png")
    if os.path.exists(path):
        app.setWindowIcon(QIcon(path))


def _selftest(path: str) -> int:
    """Headless acceptance check used after packaging."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer

    app = QApplication(sys.argv[:1])
    install_chinese_translations(app)
    _set_app_icon(app)
    win = MainWindow()
    win.show()
    win.open_path(path)
    started = time.time()
    done = {"v": False}

    def finish():
        if done["v"]:
            return
        done["v"] = True
        events = {}
        for ev in (win.snapshot or {}).get("events", []):
            if ev.get("count"):
                events[ev.get("title", ev.get("id"))] = ev.get("count")
        model = win.table.model()
        data = {
            "path": path,
            "state": win.state_label.text(),
            "status": win.status_label.text(),
            "rows": model.rowCount() if model is not None else 0,
            "all_lines": win.index.count if win.index else 0,
            "events": events,
            "elapsed": round(time.time() - started, 2),
        }
        out = os.environ.get("VLOG_SELFTEST_OUT") or os.path.join(
            tempfile.gettempdir(), "vlog_selftest.json"
        )
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        try:
            win._stop_all()
            win.close()
        except Exception:
            pass
        app.quit()

    def poll():
        if time.time() - started > 60:
            finish()
            return
        if win.state_label.text() in ("检测中", "转换中", "扫描中", "搜索中"):
            return
        rtf_worker = getattr(win, "rtf_worker", None)
        if rtf_worker is not None and rtf_worker.isRunning():
            return
        worker = win.scan_worker
        if worker is not None and worker.isRunning():
            return
        # Give live tail a moment to receive appended lines, then finish.
        if win.state_label.text() == "录制中" and time.time() - started < 2.5:
            return
        finish()

    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(250)
    return app.exec()


def main() -> int:
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        if i + 1 < len(sys.argv):
            return _selftest(sys.argv[i + 1])
    app = QApplication(sys.argv)
    install_chinese_translations(app)
    app.setApplicationName("串口日志回放统计")
    app.setOrganizationName("串口日志回放统计")
    _set_app_icon(app)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    win = MainWindow()
    win.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        win.open_path(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
