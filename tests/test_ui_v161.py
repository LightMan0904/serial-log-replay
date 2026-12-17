from pathlib import Path

from PySide6.QtWidgets import QApplication, QLabel

from vlog import __author__
from vlog.ui.version_history import VersionHistoryDialog

ROOT = Path(__file__).resolve().parents[1]


def test_author_metadata_and_license_notice():
    assert __author__ == "L19h4Man"
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Copyright (c) 2026 L19h4Man" in license_text
    assert "All rights reserved" in license_text
    assert "商业" in license_text
    assert "MIT" not in license_text


def test_version_dialog_shows_author_footer():
    app = QApplication.instance() or QApplication([])
    dlg = VersionHistoryDialog()
    try:
        dlg.show()
        app.processEvents()
        labels = [label.text() for label in dlg.findChildren(QLabel)]
        assert "作者：L19h4Man" in labels
    finally:
        dlg.close()
