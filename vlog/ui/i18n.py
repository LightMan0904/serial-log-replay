"""Load Qt's built-in Chinese translations for standard dialogs/buttons."""
from __future__ import annotations

import os


def install_chinese_translations(app) -> None:
    """Best effort: standard Qt buttons become Chinese when the .qm exists."""
    try:
        from PySide6.QtCore import QLibraryInfo, QTranslator
    except Exception:
        return
    paths = [QLibraryInfo.path(QLibraryInfo.TranslationsPath)]
    try:
        import PySide6

        paths.append(os.path.join(os.path.dirname(PySide6.__file__), "translations"))
    except Exception:
        pass
    translators = []
    for name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm"):
        tr = QTranslator(app)
        loaded = False
        for path in paths:
            if path and tr.load(name, path):
                loaded = True
                break
        if loaded:
            app.installTranslator(tr)
            translators.append(tr)
    # Keep references alive for the lifetime of the application.
    app._zh_translators = translators
