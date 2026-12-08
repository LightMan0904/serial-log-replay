"""Qt styles: compact dark/light themes with visible borders."""
from __future__ import annotations

DARK = {
    "bg": "#1b1d20",
    "panel": "#23262a",
    "panel2": "#2a2e33",
    "text": "#e7e9ec",
    "muted": "#9aa1aa",
    "accent": "#4c9aff",
    "border": "#3c424a",
    "sel": "#284b73",
    "ok": "#4caf72",
    "warn": "#d8a13a",
    "err": "#e05a5a",
}

LIGHT = {
    "bg": "#f4f6f9",
    "panel": "#ffffff",
    "panel2": "#eef1f5",
    "text": "#1f2329",
    "muted": "#6b7280",
    "accent": "#1a73e8",
    "border": "#d3d9e2",
    "sel": "#d7e7ff",
    "ok": "#1f8a4c",
    "warn": "#a86a00",
    "err": "#c62828",
}


def colors(dark: bool) -> dict[str, str]:
    return DARK if dark else LIGHT


def qss(dark: bool) -> str:
    c = colors(dark)
    return f"""
* {{ outline: none; }}
QMainWindow, QDialog, QWidget {{ background: {c['bg']}; color: {c['text']}; }}
QLabel {{ background: transparent; }}
QStatusBar {{ background: {c['panel']}; color: {c['muted']}; border-top: 1px solid {c['border']}; }}

/* Areas */
QFrame#topBar, QFrame#searchBar {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 6px;
}}
QFrame#eventPanel, QFrame#eventDrawer, QFrame#detailPanel {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 6px;
}}
QFrame#resourcePanel {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 6px;
}}
QLabel#resourceScope {{
    color: {c['muted']};
    background: {c['panel2']};
    border: 1px solid {c['border']};
    border-radius: 4px;
    padding: 1px 6px;
}}
QLabel#resourceChip {{
    color: {c['accent']};
    background: {c['panel2']};
    border: 1px solid {c['border']};
    border-radius: 4px;
    padding: 1px 7px;
}}
QLabel#resourceSummary {{ color: {c['muted']}; }}
QDialog#resourceDetailsDialog, QDialog#resourceSettingsDialog {{ background: {c['panel']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; background: {c['panel']}; }}
QTabBar::tab {{
    background: {c['panel2']};
    color: {c['text']};
    border: 1px solid {c['border']};
    padding: 5px 12px;
}}
QTabBar::tab:selected {{ background: {c['sel']}; color: {c['accent']}; }}
QTableWidget#resourceTable {{
    background: {c['panel']};
    alternate-background-color: {c['panel2']};
    border: 1px solid {c['border']};
    gridline-color: {c['border']};
    color: {c['text']};
}}
QTableWidget#resourceTable::item:selected {{
    background: {c['sel']};
    color: {c['accent']};
}}
QFrame#detailPanel[active="true"] {{ border: 2px solid {c['accent']}; }}
QSplitter#mainSplit, QSplitter#logArea {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 6px;
}}
QSplitter::handle {{ background: {c['border']}; }}
QSplitter::handle:hover {{ background: {c['accent']}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea#eventScroll {{ background: transparent; }}

/* Buttons: every button gets a visible border */
QPushButton, QToolButton {{
    background: {c['panel2']};
    color: {c['text']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 4px 9px;
}}
QPushButton:hover, QToolButton:hover {{ border-color: {c['accent']}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {c['sel']}; }}
QPushButton:checked, QToolButton:checked {{
    background: {c['sel']};
    border-color: {c['accent']};
    color: {c['accent']};
}}
QPushButton:disabled, QToolButton:disabled {{
    color: {c['muted']};
    border-color: {c['border']};
    background: {c['panel']};
}}
QToolButton::menu-indicator {{ image: none; width: 0px; }}
QToolButton#textMenuButton {{ padding-right: 8px; }}
QToolButton#dateArrow {{
    border: 1px solid {c['border']};
    border-left: none;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
    padding: 0 4px;
    margin: 0;
    min-width: 22px;
}}

/* Inputs */
QLineEdit, QComboBox, QSpinBox {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 3px 6px;
    selection-background-color: {c['sel']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {c['accent']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    color: {c['muted']};
    background: {c['panel2']};
    border-color: {c['border']};
}}
QCheckBox:disabled {{ color: {c['muted']}; }}
QComboBox::drop-down {{ border-left: 1px solid {c['border']}; width: 18px; }}
QCheckBox::indicator {{
    width: 14px; height: 14px;
    border: 1px solid {c['border']};
    border-radius: 3px;
    background: {c['panel']};
}}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}

/* Tables and headers */
QTableView, QTableWidget {{
    background: {c['panel']};
    alternate-background-color: {c['panel2']};
    border: 1px solid {c['border']};
    gridline-color: {c['border']};
    selection-background-color: {c['sel']};
    selection-color: {c['text']};
}}
QTableView::item {{ padding: 1px 4px; }}
QHeaderView::section {{
    background: {c['panel2']};
    color: {c['muted']};
    border: none;
    border-right: 1px solid {c['border']};
    border-bottom: 1px solid {c['border']};
    padding: 4px 6px;
}}
QTableCornerButton::section {{ background: {c['panel2']}; border: 1px solid {c['border']}; }}

/* Event tiles */
QFrame#eventTile {{
    background: {c['panel2']};
    border: 1px solid {c['border']};
    border-radius: 5px;
}}
QFrame#eventTile:hover {{ border-color: {c['accent']}; }}
QFrame#eventTile[selected="true"] {{
    background: {c['sel']};
    border: 2px solid {c['accent']};
}}
QFrame#eventTile QLabel#tileTitle {{ color: {c['text']}; font-size: 10px; }}
QWidget#tileTitle {{ color: {c['text']}; font-size: 12px; }}
QFrame#eventTile QLabel#tileCount {{ color: {c['accent']}; font-size: 18px; font-weight: 600; }}
QFrame#detailRestoreBar {{
    background: {c['panel2']};
    border-top: 1px solid {c['border']};
}}
QFrame#detailRestoreBar QLabel#restoreHint {{
    color: {c['accent']};
    font-size: 11px;
}}
QDialog#noticeDialog {{ background: {c['panel']}; }}
QDialog#snippetPopup {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 7px;
}}
QLabel#snippetTitle {{ color: {c['text']}; font-size: 13px; font-weight: 600; }}
QListWidget#snippetList {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 3px;
}}
QListWidget#snippetList::item {{ padding: 6px 8px; border-radius: 4px; }}
QListWidget#snippetList::item:hover {{ background: {c['panel2']}; }}
QListWidget#snippetList::item:selected {{ background: {c['sel']}; color: {c['accent']}; }}

QFrame#reminderToast {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 8px;
}}
QLabel#reminderTitle {{ color: {c['text']}; font-size: 13px; font-weight: 600; }}
QLabel#reminderBody {{ color: {c['text']}; font-size: 12px; }}
QLabel#reminderMeta {{ color: {c['muted']}; font-size: 10px; }}
QToolButton#reminderClose {{
    background: transparent;
    border: none;
    color: {c['muted']};
    font-size: 15px;
    padding: 0 4px;
}}
QToolButton#reminderClose:hover {{ color: {c['accent']}; }}
QDialog#versionHistoryDialog {{ background: {c['panel']}; }}
QListWidget#versionList {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 3px;
}}
QListWidget#versionList::item {{ padding: 7px 8px; margin: 2px 0; border-radius: 4px; }}
QListWidget#versionList::item:hover {{ background: {c['panel2']}; }}
QListWidget#versionList::item:selected {{
    background: {c['sel']};
    color: {c['accent']};
}}
QLabel#versionCoreTitle {{ color: {c['text']}; font-size: 17px; font-weight: 600; padding: 2px 0 2px 0; }}
QLabel#versionMeta {{ color: {c['muted']}; font-size: 11px; }}
QTextBrowser#versionBody {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    color: {c['text']};
}}

QDialog#quickNotesPanel {{ background: {c['panel']}; }}
QTableWidget#quickNotesTable {{
    background: {c['panel']};
    alternate-background-color: {c['panel2']};
    border: 1px solid {c['border']};
    gridline-color: {c['border']};
    color: {c['text']};
}}
QTableWidget#quickNotesTable::item:selected {{
    background: {c['sel']};
    color: {c['accent']};
}}
QHeaderView::section {{
    background: {c['panel2']};
    color: {c['text']};
    border: 1px solid {c['border']};
    padding: 3px;
}}

QDialog#regexBuilderDialog {{ background: {c['bg']}; }}
QGroupBox#regexBuilderGroup {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 8px;
}}
QPlainTextEdit#regexPattern, QPlainTextEdit#regexSample {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    color: {c['text']};
}}
QTextEdit#regexSample {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    color: {c['text']};
    selection-background-color: {c['sel']};
}}
QLabel#regexError {{ color: {c['err']}; }}
QLabel#regexCheat {{ color: {c['muted']}; font-size: 11px; }}
QLabel#noticeTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#dialogSuccess {{ color: {c['ok']}; font-size: 24px; font-weight: 700; }}
QLabel#dialogError {{ color: {c['err']}; font-size: 24px; font-weight: 700; }}
QLabel#dialogIcon {{ color: {c['accent']}; font-size: 24px; font-weight: 700; }}

/* Section titles and hints */
QLabel#sectionTitle {{
    font-weight: 600;
    border-bottom: 1px solid {c['border']};
    padding: 1px 0 4px;
}}
QLabel#fieldHint {{ color: {c['muted']}; font-size: 11px; }}
QLabel#mutedText {{ color: {c['muted']}; }}
QLabel#errorText, QLabel#configError {{ color: {c['err']}; }}
QLabel#accentText {{ color: {c['accent']}; }}
QLabel#xparamPreview {{
    background: {c['panel2']};
    color: {c['muted']};
    border: 1px dashed {c['border']};
    border-radius: 4px;
    padding: 5px;
}}
QFrame#detailPulse {{ background: {c['accent']}; border: none; }}

/* Lists and groups */
QListWidget#eventConfigList {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 5px;
    padding: 3px;
}}
QListWidget::item {{
    padding: 7px 6px;
    border: 1px solid transparent;
    border-bottom: 1px solid {c['border']};
    border-radius: 4px;
    color: {c['text']};
}}
QListWidget::item:hover {{ border-color: {c['accent']}; }}
QListWidget::item:selected {{
    background: {c['sel']};
    border: 1px solid {c['accent']};
    color: {c['text']};
}}
QGroupBox {{
    border: 1px solid {c['border']};
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 6px 8px;
    background: {c['panel']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    background: {c['panel']};
    color: {c['accent']};
}}

/* Misc */
QPlainTextEdit {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    selection-background-color: {c['sel']};
}}
QToolTip {{
    background: {c['panel2']};
    color: {c['text']};
    border: 1px solid {c['border']};
}}
QMessageBox {{ background: {c['panel']}; }}
QMenu {{ background: {c['panel']}; border: 1px solid {c['border']}; }}
QMenu::item:selected {{ background: {c['sel']}; }}
QProgressBar {{
    background: {c['panel2']};
    border: 1px solid {c['border']};
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 3px; }}
"""
