"""串口日志回放统计主窗口：全量日志、动态事件与导出交互。"""
from __future__ import annotations

import csv
import os
import time
from datetime import date, datetime, timezone

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QEventLoop,
    QModelIndex,
    QPropertyAnimation,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QTableView,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..clock import ClockMap
from ..dyn_events import DynamicEventEngine, EventHit
from ..eventdefs import (
    PROFILE_LABELS,
    load_profile,
    profile_for_path,
    save_profile,
)
from ..lineindex import LineIndex
from ..parser import PCDateTracker, decode_bytes, fmt_dev, fmt_pc, parse_line
from ..quick_notes import QuickNote, QuickNoteStore
from ..resource_metrics import (
    ResourceConfig,
    ResourceSeries,
    ResourceTracker,
    format_bytes,
    load_resource_config,
)
from ..resources import resource_path
from ..rtf import discard_document
from ..rules import default_rules_path, load_rules
from ..search import Hit, Query, _time_filter, parse_query
from ..settings import load_settings, save_settings
from ..source import LogSource, detect_record_state, probe_file
from ..workers import (
    ResourceScanWorker,
    RtfConvertWorker,
    ScanV2Worker,
    SearchWorker,
)
from .all_lines import AllLinesModel
from .datetime_field import DateTimeField
from .dialogs import ConfirmDialog, ExportProgressDialog, NoticeDialog
from .detail_text import DetailTextEdit
from .event_editor import EventEditorDialog
from .event_panel import EventDrawer, EventPanel
from .labels import level_label, seconds
from .menu_button import TextMenuButton
from .models import HitModel
from .quick_notes import QuickNotesPanel
from .resource_panel import ResourceChart, ResourcePanel
from .resource_settings import ResourceSettingsDialog
from .regex_builder import RegexBuilderDialog, SearchLineEdit
from .reminder import ReminderManager
from .snippet_popup import SnippetPopover
from .theme import qss
from .version_history import VersionHistoryDialog
from .wheel import AutoScrollWheelFilter, ShiftWheelFilter, ZoomWheelFilter

TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%m-%d %H:%M:%S",
    "%m-%d %H:%M",
    "%H:%M:%S",
    "%H:%M",
)
COLUMNS = 6
DEFAULT_VISIBLE = [3, 5]


def parse_bound(text: str, base: date) -> int | None:
    text = text.strip()
    if not text:
        return None
    for fmt in TIME_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt.startswith("%H"):
            dt = dt.replace(year=base.year, month=base.month, day=base.day)
        elif fmt.startswith("%m"):
            dt = dt.replace(year=base.year)
        return int(dt.replace(tzinfo=timezone.utc).timestamp())
    return None


class DetailRestoreBar(QFrame):
    """收起详情后保留的底部恢复条。"""

    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("detailRestoreBar")
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        label = QLabel("详情已收起，双击此区域还原")
        label.setObjectName("restoreHint")
        label.setAlignment(Qt.AlignCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.addWidget(label)
        self.setToolTip("双击还原底部详情区域")

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("串口日志回放统计  版本 1.6.0")
        icon_path = resource_path("assets/app_icon.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.setAcceptDrops(True)
        self.settings = load_settings()
        self.ui_version = int(self.settings.get("ui_version", 0) or 0)
        self.dark = self.settings.get("theme", "dark") == "dark"
        self.last_dir = self.settings.get("last_dir") or os.path.expanduser("~")
        self.ruleset = load_rules(default_rules_path())
        self.profile = self.settings.get("event_profile", "profile_a")
        self.defs, _custom = load_profile(self.profile)
        self.visible_cols = set(self.settings.get("visible_columns", DEFAULT_VISIBLE))
        self.keep_unknown = bool(self.settings.get("keep_unknown_time", True))

        self.source: LogSource | None = None
        self.index: LineIndex | None = None
        self.clock: ClockMap | None = None
        self.dyn: DynamicEventEngine | None = None
        self.snapshot: dict = {}
        self.all_model: AllLinesModel | None = None
        self.hit_model = HitModel(self.dark)
        self.current_query: Query | None = None
        self.view_mode = "all"
        self.live = False

        self.scan_worker: ScanV2Worker | None = None
        self.search_worker: SearchWorker | None = None
        self.rtf_worker: RtfConvertWorker | None = None
        self._open_seq = 0
        self.tail_timer = QTimer(self)
        self.tail_timer.timeout.connect(self._tail_tick)
        self.tail_tracker: PCDateTracker | None = None
        self.tail_line_no = 0
        self.tail_last_pc = None
        self._last_stats_ts = 0.0
        self._pending_path = ""
        self._pending_size = 0
        self._state_hint = None
        self._search_start_size = 0
        self._drawer_open = False
        self._exporting = False
        self._detail_saved_sizes: list[int] = [620, 180]
        self._context_raw: list[str] = []
        self._context_index = -1
        self._detail_first_line_no = 1
        self._detail_offsets: list[int] = []
        self._main_zoom = 1.0
        self._detail_zoom = 1.0
        self._main_base_font = 9
        self._main_base_row = 23
        self._detail_base_font = 9
        self._live_time_start = None
        self._live_time_end = None
        self._live_keep_unknown = True
        self._live_scope = "all"
        self._auto_scroll = False
        self._center_pending = False
        self.resources = ResourceSeries()
        self.resource_tracker: ResourceTracker | None = None
        self.resource_scan_worker: ResourceScanWorker | None = None
        self.resource_config: ResourceConfig = load_resource_config()
        self._resource_scan_seq = 0
        self._last_resource_ui_ts = 0.0
        self._resource_panel_height = 210

        self._build_ui()
        self.quick_notes = QuickNoteStore(self)
        self.quick_panel = QuickNotesPanel(self.quick_notes, self)
        self.quick_notes.changed.connect(self._update_quick_note_button)
        self.reminder_manager = ReminderManager(self)
        self.reminder_manager.activated.connect(self._on_reminder_activated)
        self._notify_counts: dict[str, int] = {}
        self._apply_theme()
        self._restore_or_center()
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        if self._drawer_open and event.type() == QEvent.MouseButtonPress:
            w = obj if isinstance(obj, QWidget) else None
            if w is None:
                return super().eventFilter(obj, event)
            # Splitter handles are used for resizing the visible drawer; they
            # must never be treated as an outside click.
            if isinstance(w, QSplitterHandle) or w is self.split:
                return super().eventFilter(obj, event)
            inside_drawer = w is self.drawer or self.drawer.isAncestorOf(w)
            inside_panel = w is self.event_panel or self.event_panel.isAncestorOf(w)
            if not inside_drawer and not inside_panel:
                self.close_drawer()
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 4)
        root.setSpacing(6)

        self.top_bar = QFrame()
        self.top_bar.setObjectName("topBar")
        top = QHBoxLayout(self.top_bar)
        top.setContentsMargins(8, 5, 8, 5)
        self.open_btn = QPushButton("打开日志")
        self.open_btn.clicked.connect(self.open_dialog)
        self.file_label = QLabel("把串口日志文件拖进来，或点“打开日志”")
        self.file_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.scroll_btn = QToolButton()
        self.scroll_btn.setText("滚动")
        self.scroll_btn.setCheckable(True)
        self.scroll_btn.setEnabled(False)
        self.scroll_btn.setToolTip("仅实时录制日志可自动滚动")
        self.scroll_btn.toggled.connect(self._on_scroll_toggled)
        self.live_reset_btn = QToolButton()
        self.live_reset_btn.setText("从此刻")
        self.live_reset_btn.setEnabled(False)
        self.live_reset_btn.setToolTip(
            "实时模式下从当前时刻重新开始显示和资源统计；会清空已有实时记录"
        )
        self.live_reset_btn.clicked.connect(self._restart_live_from_now)
        self.state_label = QLabel("未加载")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["自动检测", "全程分析", "实时跟随"])
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.profile_combo = QComboBox()
        for key, label in PROFILE_LABELS.items():
            self.profile_combo.addItem(label, key)
        self.profile_combo.blockSignals(True)
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findData(self.profile)))
        self.profile_combo.blockSignals(False)
        self.profile_combo.currentIndexChanged.connect(self._profile_changed)
        self.profile_combo.setToolTip("选择内置事件配置方案，可手动切换")
        self.columns_btn = TextMenuButton("列显示")
        self._build_column_menu()
        self.export_btn = TextMenuButton("导出")
        em = QMenu(self.export_btn)
        em.addAction("导出当前结果为表格").triggered.connect(self.export_csv)
        em.addAction("导出事件统计与资源说明").triggered.connect(self.export_markdown)
        em.addAction("导出资源占用为 CSV…").triggered.connect(
            self.export_resources_csv
        )
        em.addAction("导出资源趋势图为 PNG…").triggered.connect(
            self.export_resource_chart_png
        )
        self.export_btn.setMenu(em)
        self.theme_btn = QToolButton()
        self.theme_btn.setText("切换浅色" if self.dark else "切换深色")
        self.theme_btn.clicked.connect(self._toggle_theme)
        self.version_btn = QToolButton()
        self.version_btn.setText("版本")
        self.version_btn.setToolTip("查看版本历史与各版本核心功能")
        self.version_btn.clicked.connect(self._show_version_history)
        top.addWidget(self.open_btn)
        top.addWidget(self.file_label, 1)
        top.addWidget(self.scroll_btn)
        top.addWidget(self.live_reset_btn)
        top.addWidget(self.state_label)
        top.addWidget(QLabel("模式"))
        top.addWidget(self.mode_combo)
        top.addWidget(QLabel("配置方案"))
        top.addWidget(self.profile_combo)
        top.addWidget(self.columns_btn)
        top.addWidget(self.export_btn)
        top.addWidget(self.theme_btn)
        top.addWidget(self.version_btn)
        root.addWidget(self.top_bar)

        self.search_bar = QFrame()
        self.search_bar.setObjectName("searchBar")
        search = QHBoxLayout(self.search_bar)
        search.setContentsMargins(8, 5, 8, 5)
        self.search_edit = SearchLineEdit()
        self.search_edit.setPlaceholderText(
            "关键词：空格=并且，| = 或者，-排除，/正则/；空回车=显示全部日志"
        )
        self.search_edit.returnPressed.connect(self.on_search)
        self.search_edit.regex_builder_requested.connect(self._open_regex_builder)
        self.snippet_btn = QToolButton()
        self.snippet_btn.setText("常用")
        self.snippet_btn.setToolTip("常用过滤词暂存中转站")
        self.snippet_btn.clicked.connect(self._show_snippets)
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["全部行", "仅事件"])
        self.level_combo = QComboBox()
        self.level_combo.addItem("全部级别", "")
        self.level_combo.addItem("错误", "ERROR")
        self.level_combo.addItem("警告", "WARN")
        self.level_combo.addItem("信息", "INFO")
        self.aa_btn = QToolButton()
        self.aa_btn.setText("区分大小写")
        self.aa_btn.setCheckable(True)
        self.aa_btn.setToolTip("打开后区分英文字母大小写")
        self.time_label = QLabel("时间（设备时间）")
        self.time_label.setObjectName("accentText")
        self.time_label.setToolTip("统一按设备时间过滤；无设备时间的行默认保留并标出估算值")
        self.time_start = DateTimeField("start")
        self.time_start.setMinimumWidth(185)
        self.time_start.setMaximumWidth(215)
        self.time_end = DateTimeField("end")
        self.time_end.setMinimumWidth(185)
        self.time_end.setMaximumWidth(215)
        self.clear_time_btn = QPushButton("清空时间")
        self.clear_time_btn.setEnabled(False)
        self.clear_time_btn.clicked.connect(self.clear_time_filters)
        self.time_start.textChanged.connect(self._update_clear_time_btn)
        self.time_end.textChanged.connect(self._update_clear_time_btn)
        self.keep_unknown_cb = QCheckBox("保留无设备时间行")
        self.keep_unknown_cb.setChecked(self.keep_unknown)
        self.keep_unknown_cb.setToolTip("时间过滤时，没有设备时间的行默认保留，避免误过滤")
        self.search_btn = QPushButton("搜索 / 回车")
        self.search_btn.clicked.connect(self.on_search)
        search.addWidget(self.search_edit, 1)
        search.addWidget(self.snippet_btn)
        search.addWidget(self.scope_combo)
        search.addWidget(self.level_combo)
        search.addWidget(self.aa_btn)
        search.addWidget(self.time_label)
        search.addWidget(self.time_start)
        search.addWidget(QLabel("至"))
        search.addWidget(self.time_end)
        search.addWidget(self.clear_time_btn)
        search.addWidget(self.keep_unknown_cb)
        search.addWidget(self.search_btn)
        root.addWidget(self.search_bar)
        self.time_error = QLabel("")
        self.time_error.setObjectName("errorText")
        self.time_error.setVisible(False)
        root.addWidget(self.time_error)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setObjectName("mainSplit")
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(6)
        self.left_split = QSplitter(Qt.Vertical)
        self.left_split.setObjectName("logArea")
        self.left_split.setChildrenCollapsible(False)
        self.left_split.setHandleWidth(6)
        self.table = QTableView()
        self.table.setObjectName("logTable")
        self.table.setModel(self.hit_model)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_context_menu)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(23)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(QHeaderView.Interactive)
        for col, width in ((0, 82), (1, 176), (2, 176), (3, 72), (4, 80), (5, 1800)):
            self.table.setColumnWidth(col, width)
        self.table.setFont(QFont("Consolas", 9))
        self.table.clicked.connect(self._table_clicked)
        self._table_wheel = ShiftWheelFilter(self.table, self)
        self.table.viewport().installEventFilter(self._table_wheel)
        self._auto_scroll_wheel = AutoScrollWheelFilter(self._on_main_content_wheel, self)
        self.table.viewport().installEventFilter(self._auto_scroll_wheel)
        self._table_zoom_wheel = ZoomWheelFilter(self._on_main_zoom_wheel, self)
        self.table.viewport().installEventFilter(self._table_zoom_wheel)
        self.table.verticalScrollBar().sliderPressed.connect(self._on_manual_scroll)
        self.table.verticalScrollBar().actionTriggered.connect(
            self._on_manual_scroll_action
        )
        self.left_split.addWidget(self.table)

        self.detail = QFrame()
        self.detail.setObjectName("detailPanel")
        dl = QVBoxLayout(self.detail)
        dl.setContentsMargins(6, 4, 6, 4)
        dl.setSpacing(4)
        bar = QHBoxLayout()
        self.detail_label = QLabel("详情")
        self.detail_label.setObjectName("sectionTitle")
        bar.addWidget(self.detail_label)
        bar.addStretch(1)
        self.copy_btn = QPushButton("复制本行")
        self.copy_btn.clicked.connect(self.copy_current)
        self.copy_ctx_btn = QPushButton("复制上下文")
        self.copy_ctx_btn.clicked.connect(self.copy_context)
        self.detail_zoom_btn = QToolButton()
        self.detail_zoom_btn.setText("缩放 100%")
        self.detail_zoom_btn.setToolTip("点击恢复详情 100%；也可 Ctrl+滚轮缩放")
        self.detail_zoom_btn.clicked.connect(self._reset_detail_zoom)
        close_btn = QPushButton("收起")
        close_btn.clicked.connect(self._collapse_detail)
        bar.addWidget(self.detail_zoom_btn)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.copy_ctx_btn)
        bar.addWidget(close_btn)
        dl.addLayout(bar)
        self.detail_pulse = QFrame()
        self.detail_pulse.setObjectName("detailPulse")
        self.detail_pulse.setFixedHeight(3)
        self._pulse_effect = QGraphicsOpacityEffect(self.detail_pulse)
        self._pulse_effect.setOpacity(0.0)
        self.detail_pulse.setGraphicsEffect(self._pulse_effect)
        self._pulse_anim = QPropertyAnimation(self._pulse_effect, b"opacity", self)
        self._pulse_anim.setDuration(620)
        self._pulse_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._pulse_anim.setKeyValueAt(0.0, 0.0)
        self._pulse_anim.setKeyValueAt(0.18, 1.0)
        self._pulse_anim.setKeyValueAt(0.45, 0.25)
        self._pulse_anim.setKeyValueAt(0.72, 1.0)
        self._pulse_anim.setKeyValueAt(1.0, 0.0)
        dl.addWidget(self.detail_pulse)
        self.detail_box = DetailTextEdit()
        self.detail_box.setObjectName("detailText")
        self.detail_box.setReadOnly(True)
        self.detail_box.add_notes_requested.connect(self._add_detail_notes_to_quick_notes)
        self.detail_box.setFont(QFont("Consolas", 9))
        self.detail_box.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.detail_box.setMaximumBlockCount(3000)
        dl.addWidget(self.detail_box, 1)
        self.detail.setVisible(False)
        self._detail_highlight_timer = QTimer(self)
        self._detail_highlight_timer.setSingleShot(True)
        self._detail_highlight_timer.timeout.connect(self._clear_detail_highlight)
        self.left_split.addWidget(self.detail)
        self.left_split.setSizes([620, 180])
        self._detail_wheel = ShiftWheelFilter(self.detail_box, self)
        self.detail_box.viewport().installEventFilter(self._detail_wheel)
        self._detail_zoom_wheel = ZoomWheelFilter(self._on_detail_zoom_wheel, self)
        self.detail_box.viewport().installEventFilter(self._detail_zoom_wheel)

        self.detail_restore = DetailRestoreBar()
        self.detail_restore.setVisible(False)
        self.detail_restore.double_clicked.connect(self._restore_detail)
        self.left_pane = QWidget()
        self.left_pane.setObjectName("leftPane")
        left_lay = QVBoxLayout(self.left_pane)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(0)
        left_lay.addWidget(self.left_split, 1)
        left_lay.addWidget(self.detail_restore, 0)

        self.event_panel = EventPanel()
        self.event_panel.event_selected.connect(self.on_event_selected)
        self.event_panel.edit_requested.connect(self.on_edit_events)
        self.drawer = EventDrawer()
        self.drawer.close_requested.connect(self.close_drawer)
        self.drawer.row_activated.connect(self.on_event_hit)
        self.drawer.setVisible(False)
        self._drawer_wheel = ShiftWheelFilter(self.drawer.table, self)
        self.drawer.table.viewport().installEventFilter(self._drawer_wheel)

        self.split.addWidget(self.left_pane)
        self.split.addWidget(self.drawer)
        self.split.addWidget(self.event_panel)
        self.split.setSizes([950, 0, 300])
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setStretchFactor(2, 0)
        self.split.setCollapsible(0, False)
        self.split.setCollapsible(1, False)
        self.split.setCollapsible(2, False)
        self.resource_panel = ResourcePanel()
        self.resource_panel.setVisible(False)
        self.resource_panel.close_requested.connect(self._hide_resource_panel)
        self.resource_panel.sample_activated.connect(self._locate_resource_sample)
        self.resource_panel.settings_requested.connect(self._show_resource_settings)

        self.workspace_split = QSplitter(Qt.Vertical)
        self.workspace_split.setObjectName("workspaceSplit")
        self.workspace_split.setHandleWidth(6)
        self.workspace_split.setChildrenCollapsible(False)
        self.workspace_split.addWidget(self.split)
        self.workspace_split.addWidget(self.resource_panel)
        self.workspace_split.setStretchFactor(0, 1)
        self.workspace_split.setStretchFactor(1, 0)
        self.workspace_split.setSizes([600, 210])
        root.addWidget(self.workspace_split, 1)

        sb = self.statusBar()
        self.status_label = QLabel("就绪")
        self.count_label = QLabel("")
        self.progress = QProgressBar()
        self.progress.setFixedWidth(220)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setToolTip("停止当前的扫描或搜索")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self.cancel_search)
        self.main_zoom_btn = QToolButton()
        self.main_zoom_btn.setText("主区 100%")
        self.main_zoom_btn.setToolTip("点击恢复主区 100%；也可 Ctrl+滚轮缩放")
        self.main_zoom_btn.clicked.connect(self._reset_main_zoom)
        self.quick_note_btn = QToolButton()
        self.quick_note_btn.setText("速记")
        self.quick_note_btn.setToolTip("打开速记区")
        self.quick_note_btn.clicked.connect(self._show_quick_notes)
        self.resource_btn = QToolButton()
        self.resource_btn.setText("资源 --")
        self.resource_btn.setToolTip("查看日志中的 CPU / 内存占用")
        self.resource_btn.setEnabled(False)
        self.resource_btn.clicked.connect(self._toggle_resource_panel)
        sb.addWidget(self.status_label, 1)
        sb.addPermanentWidget(self.resource_btn)
        sb.addPermanentWidget(self.quick_note_btn)
        sb.addPermanentWidget(self.main_zoom_btn)
        sb.addPermanentWidget(self.count_label)
        sb.addPermanentWidget(self.stop_btn)
        sb.addPermanentWidget(self.progress)

        for key, fn in (
            (QKeySequence.Open, self.open_dialog),
            (QKeySequence.Find, self.search_edit.setFocus),
        ):
            sc = QShortcut(key, self)
            sc.activated.connect(fn)
        sc = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        sc.activated.connect(self.copy_context)
        sc = QShortcut(QKeySequence("Ctrl+0"), self)
        sc.activated.connect(self._reset_focused_zoom)
        sc = QShortcut(QKeySequence("Esc"), self)
        sc.activated.connect(self.cancel_search)

    def _build_column_menu(self):
        menu = QMenu(self.columns_btn)
        self.column_actions: dict[int, QAction] = {}
        for col, name in enumerate(["行号", "设备时间", "电脑时间", "级别", "事件", "内容"]):
            act = QAction(name, self)
            act.setCheckable(True)
            act.setChecked(col in self.visible_cols)
            act.toggled.connect(lambda checked, c=col: self._toggle_column(c, checked))
            menu.addAction(act)
            self.column_actions[col] = act
        self.columns_btn.setMenu(menu)

    def _toggle_column(self, col: int, checked: bool):
        if checked:
            self.visible_cols.add(col)
        else:
            self.visible_cols.discard(col)
        self._apply_columns()
        self._save_settings()

    def _apply_columns(self):
        for col in range(COLUMNS):
            self.table.setColumnHidden(col, col not in self.visible_cols)
        self.table.setColumnWidth(5, 1800)
        self.table.setColumnWidth(3, 72)

    # ------------------------------------------------------------------
    def _on_scroll_toggled(self, checked: bool):
        self._set_auto_scroll(checked, "按钮")

    def _set_auto_scroll(self, enabled: bool, reason: str = ""):
        enabled = bool(enabled)
        self._auto_scroll = enabled
        if hasattr(self, "scroll_btn"):
            self.scroll_btn.blockSignals(True)
            self.scroll_btn.setChecked(enabled)
            self.scroll_btn.blockSignals(False)
            if enabled:
                self.scroll_btn.setToolTip("滚动中：自动显示最新日志；再次按下停止")
            else:
                self.scroll_btn.setToolTip("已停止自动滚动；按下恢复跟随")
        if enabled:
            self._scroll_to_bottom()
        elif reason:
            self.status_label.setText(f"已停止自动滚动（{reason}）")

    def _scroll_to_bottom(self):
        if not hasattr(self, "table"):
            return
        self.table.scrollToBottom()

    def _on_main_content_wheel(self):
        if self._auto_scroll:
            self._set_auto_scroll(False, "鼠标滚轮")

    def _on_manual_scroll(self):
        if self._auto_scroll:
            self._set_auto_scroll(False, "手动拖动滚动条")

    def _on_manual_scroll_action(self, _action: int):
        if self._auto_scroll:
            self._set_auto_scroll(False, "滚动条操作")

    def _refresh_file_label(self):
        if not self.source:
            return
        if self.source.source_format == "rtf":
            size = self.source.display_size
        else:
            try:
                size = self.source.size
            except OSError:
                return
        name = os.path.basename(self.source.display_path)
        text = f"{name}   {size / 1024 / 1024:.2f} 兆字节"
        if self.source.source_format == "rtf":
            text += f"   RTF 日志 {self.source.start_date.isoformat()}"
        if self.file_label.text() != text:
            self.file_label.setText(text)

    # ------------------------------------------------------------------
    ZOOM_MIN = 0.7
    ZOOM_MAX = 2.0
    ZOOM_STEP = 0.1

    def _on_main_zoom_wheel(self, step: int):
        self._set_main_zoom(self._main_zoom + step * self.ZOOM_STEP)

    def _on_detail_zoom_wheel(self, step: int):
        self._set_detail_zoom(self._detail_zoom + step * self.ZOOM_STEP)

    def _set_main_zoom(self, factor: float):
        self._main_zoom = max(self.ZOOM_MIN, min(self.ZOOM_MAX, float(factor)))
        font = QFont("Consolas")
        font.setPointSizeF(self._main_base_font * self._main_zoom)
        self.table.setFont(font)
        self.table.horizontalHeader().setFont(font)
        self.table.verticalHeader().setDefaultSectionSize(
            max(16, round(self._main_base_row * self._main_zoom))
        )
        self.main_zoom_btn.setText(f"主区 {round(self._main_zoom * 100)}%")

    def _set_detail_zoom(self, factor: float):
        self._detail_zoom = max(self.ZOOM_MIN, min(self.ZOOM_MAX, float(factor)))
        font = QFont("Consolas")
        font.setPointSizeF(self._detail_base_font * self._detail_zoom)
        self.detail_box.setFont(font)
        self.detail_zoom_btn.setText(f"缩放 {round(self._detail_zoom * 100)}%")

    def _reset_main_zoom(self):
        self._set_main_zoom(1.0)

    def _reset_detail_zoom(self):
        self._set_detail_zoom(1.0)

    def _reset_focused_zoom(self):
        focus = QApplication.focusWidget()
        if focus is self.detail_box or (
            focus is not None and self.detail_box.isAncestorOf(focus)
        ):
            self._reset_detail_zoom()
        elif focus is self.table or (
            focus is not None and self.table.isAncestorOf(focus)
        ):
            self._reset_main_zoom()
        else:
            self._reset_main_zoom()
            self._reset_detail_zoom()

    # ------------------------------------------------------------------
    def _apply_theme(self):
        QApplication.instance().setStyleSheet(qss(self.dark))
        self.hit_model.set_dark(self.dark)
        if self.all_model:
            self.all_model.set_dark(self.dark)
        self.theme_btn.setText("切换浅色" if self.dark else "切换深色")
        if hasattr(self, "resource_panel"):
            self.resource_panel.set_dark(self.dark)
        if hasattr(self, "reminder_manager"):
            self.reminder_manager.set_dark(self.dark)

    def _toggle_theme(self):
        self.dark = not self.dark
        self._apply_theme()
        self._save_settings()

    def _restore_or_center(self):
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        width, height = 1360, 820
        saved = self.settings.get("window_size")
        legacy = self.settings.get("geometry_v2")
        try:
            if isinstance(saved, list) and len(saved) >= 2:
                width, height = int(saved[0]), int(saved[1])
            elif isinstance(legacy, list) and len(legacy) == 4:
                width, height = int(legacy[2]), int(legacy[3])
        except (TypeError, ValueError):
            width, height = 1360, 820
        width, height = max(600, width), max(400, height)
        if avail:
            width = min(width, int(avail.width() * 0.9))
            height = min(height, int(avail.height() * 0.9))
        self.resize(width, height)
        # Position is intentionally not restored: every launch centers the
        # window after the native frame has been created.
        self._center_pending = True
        self.ui_version = 3

    def showEvent(self, event):
        super().showEvent(event)
        if self._center_pending:
            self._center_pending = False
            QTimer.singleShot(0, self._center_on_screen)

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        frame = self.frameGeometry()
        x = avail.x() + max(0, (avail.width() - frame.width()) // 2)
        y = avail.y() + max(0, (avail.height() - frame.height()) // 2)
        self.move(x, y)

    def _save_settings(self):
        normal = self.normalGeometry() if self.isMaximized() else self.geometry()
        width, height = normal.width(), normal.height()
        if width <= 0 or height <= 0:
            width, height = self.width(), self.height()
        self.settings.update(
            {
                "theme": "dark" if self.dark else "light",
                "last_dir": self.last_dir,
                "window_size": [width, height],
                "ui_version": 3,
                "event_profile": self.profile,
                "visible_columns": sorted(self.visible_cols),
                "keep_unknown_time": self.keep_unknown_cb.isChecked(),
            }
        )
        save_settings(self.settings)

    def closeEvent(self, event):
        self._stop_rtf()
        self._stop_all()
        self.reminder_manager.close_all()
        try:
            QApplication.instance().removeEventFilter(self)
        except Exception:
            pass
        self._save_settings()
        if self.source:
            self.source.close()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开串口日志",
            self.last_dir,
            "日志文件 (*.log *.txt *.rtf);;文本日志 (*.log *.txt);;RTF 日志 (*.rtf);;所有文件 (*.*)",
        )
        if path:
            self.open_path(path)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for u in event.mimeData().urls():
            if u.isLocalFile():
                self.open_path(u.toLocalFile())
                event.acceptProposedAction()
                return

    def open_path(self, path: str):
        if not os.path.isfile(path):
            self._warn("文件不存在", path)
            return
        self._open_seq += 1
        probe = probe_file(path)
        if probe.kind == "rtf":
            self._clear_quick_notes()
            self._open_rtf(path, probe)
            return
        if probe.kind in ("empty", "unknown"):
            self._warn("无法识别", "文件为空或不是可识别的串口文本日志。")
            return
        self._clear_quick_notes()
        self._stop_rtf()
        self._stop_all()
        if self.source:
            self.source.close()
        self.source = LogSource(path)
        self._set_time_basis(False)
        self.time_start.setBaseDate(self.source.start_date)
        self.time_end.setBaseDate(self.source.start_date)
        self.last_dir = os.path.dirname(path) or self.last_dir
        self.profile = profile_for_path(path)
        self.defs, _ = load_profile(self.profile)
        self.profile_combo.blockSignals(True)
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findData(self.profile)))
        self.profile_combo.blockSignals(False)
        self._refresh_file_label()
        self.file_label.setToolTip(path)
        self._pending_path = path
        self._pending_size = probe.size
        self._set_state("检测中", "#8a8f98")
        self.status_label.setText("检测录制状态（1.2 秒）…")
        self.search_edit.clear()
        self.time_start.clear()
        self.time_end.clear()
        self.time_error.setVisible(False)
        self.close_drawer()
        self._clear_view()
        QTimer.singleShot(1200, self._finish_probe)

    def _set_time_basis(self, pc_time: bool):
        self.time_label.setText("时间（电脑时间）" if pc_time else "时间（设备时间）")
        self.time_label.setToolTip(
            "RTF 日志按行首电脑时间和文件日期过滤"
            if pc_time
            else "统一按设备时间过滤；无设备时间的行默认保留并标出估算值"
        )

    def _stop_rtf(self):
        worker = self.rtf_worker
        self.rtf_worker = None
        if worker is not None:
            try:
                worker.done.disconnect()
                worker.failed.disconnect()
            except (RuntimeError, TypeError):
                pass
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait(5000)

    def _open_rtf(self, path: str, probe):
        self._stop_rtf()
        self._stop_all()
        if self.source:
            self.source.close()
            self.source = None
        self._pending_path = path
        self._pending_size = probe.size
        self.file_label.setText(
            f"{os.path.basename(path)}   {probe.size / 1024 / 1024:.2f} 兆字节   RTF 日志"
        )
        self.file_label.setToolTip(path)
        self._set_time_basis(True)
        self._set_state("转换中", "#4c9aff")
        self.status_label.setText("正在解析 RTF 日志…")
        self.search_edit.clear()
        self.time_start.clear()
        self.time_end.clear()
        self.time_error.setVisible(False)
        self.close_drawer()
        self._clear_view()
        self.search_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        seq = self._open_seq
        worker = RtfConvertWorker(path, self)
        self.rtf_worker = worker
        worker.done.connect(lambda doc, s=seq: self._on_rtf_converted(doc, s))
        worker.failed.connect(lambda msg, s=seq: self._on_rtf_failed(msg, s))
        worker.start()

    def _on_rtf_converted(self, doc, seq: int):
        if seq != self._open_seq:
            discard_document(doc)
            return
        self.rtf_worker = None
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        self.search_btn.setEnabled(True)
        self.source = LogSource(
            doc.text_path,
            display_path=doc.original_path,
            display_size=doc.original_size,
            start_date=doc.start_date,
            cleanup_path=doc.text_path,
            source_format="rtf",
        )
        self.time_start.setBaseDate(self.source.start_date)
        self.time_end.setBaseDate(self.source.start_date)
        self.last_dir = os.path.dirname(doc.original_path) or self.last_dir
        self.profile = profile_for_path(doc.original_path)
        self.defs, _ = load_profile(self.profile)
        self.profile_combo.blockSignals(True)
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findData(self.profile)))
        self.profile_combo.blockSignals(False)
        self._pending_path = doc.original_path
        self._pending_size = doc.original_size
        self._detected_state = ("finished", "RTF 日志")
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(1)
        self.mode_combo.blockSignals(False)
        self._set_time_basis(True)
        self._refresh_file_label()
        self.status_label.setText(
            f"RTF 日志已解析：{doc.line_count:,} 行，{doc.timestamp_count:,} 条时间前缀；"
            f"日期 {doc.start_date.isoformat()}（{doc.date_source}）"
        )
        self._start_scan()

    def _on_rtf_failed(self, msg: str, seq: int):
        if seq != self._open_seq:
            return
        self.rtf_worker = None
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        self.search_btn.setEnabled(True)
        self._set_state("错误", "#e05a5a")
        self.status_label.setText("RTF 解析失败")
        self._warn("RTF 解析失败", msg)

    def _finish_probe(self):
        if not self.source or not self._pending_path:
            return
        probe = probe_file(self._pending_path)
        try:
            grew = os.path.getsize(self._pending_path) > self._pending_size
        except OSError:
            grew = False
        if grew:
            state, reason = "live", "文件在增长"
        else:
            state, reason = detect_record_state(probe, 0)
            if state == "likely":
                self._state_hint = ("疑似录制中", "#d8a13a", reason + "；已按从头分析")
                state = "finished"
        self._detected_state = (state, reason)
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(2 if state == "live" else 1)
        self.mode_combo.blockSignals(False)
        self._start_live() if state == "live" else self._start_scan()

    def _clear_view(self):
        self.hit_model.clear()
        self.detail.setVisible(False)
        self.detail_restore.setVisible(False)
        self.count_label.setText("")
        self.current_query = None
        self.view_mode = "all"
        self._set_auto_scroll(False)
        self.scroll_btn.setEnabled(False)
        self.live_reset_btn.setEnabled(False)
        self._reset_resources()

    # ------------------------------------------------------------------
    def _start_scan(self):
        if not self.source:
            return
        self._stop_all()
        self.live = False
        self._reset_resources()
        self.reminder_manager.close_all()
        self._set_auto_scroll(False)
        self.scroll_btn.setEnabled(False)
        self.live_reset_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.search_btn.setEnabled(False)
        self.stop_btn.setVisible(True)
        self.stop_btn.setEnabled(True)
        self._set_state("扫描中", "#4c9aff")
        self.status_label.setText("扫描中…")
        self.scan_worker = ScanV2Worker(self.source, self.defs, self)
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.done.connect(self._on_scan_done)
        self.scan_worker.failed.connect(self._on_scan_failed)
        self.scan_worker.start()

    def _on_scan_progress(self, done: int, total: int, phase: str):
        if total:
            self.progress.setValue(int(min(100, done * 100 / total)))
        self.status_label.setText(f"{phase} {self.progress.value()}%")

    def _on_scan_done(self, result, elapsed: float):
        self.index = result.index
        self.clock = result.index.clock
        self.dyn = result.engine
        self.snapshot = result.snapshot
        self.all_model = AllLinesModel(self.source, self.index, self.clock, self.dark)
        self.table.setModel(self.all_model)
        self._apply_columns()
        self.view_mode = "all"
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)
        self.event_panel.update_snapshot(self.snapshot)
        if self._state_hint:
            label, color, note = self._state_hint
            self._set_state(label, color)
            self.status_label.setText(f"{note}；索引 {self.index.count:,} 行，{seconds(elapsed)}")
            self._state_hint = None
        else:
            self._set_state("已结束", "#6b7280")
            self.status_label.setText(
                f"已加载 {self.index.count:,} 行（{seconds(elapsed)}）；默认显示全部日志"
            )
        self.count_label.setText(f"全部 {self.index.count:,} 行")
        self._start_resource_scan()

    def _on_scan_failed(self, msg: str):
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)
        self._set_state("错误", "#e05a5a")
        self.status_label.setText("扫描失败：" + msg)

    # ------------------------------------------------------------------
    def _start_live(self):
        if not self.source:
            return
        self._stop_all()
        self.live = True
        self._pending_path = ""
        self._reset_resources()
        self.resource_tracker = ResourceTracker(load_resource_config())
        self._last_resource_ui_ts = 0.0
        self.index = LineIndex()
        self.clock = ClockMap()
        self.dyn = DynamicEventEngine(self.defs, self.clock, self.source, self.index)
        self.all_model = AllLinesModel(self.source, self.index, self.clock, self.dark)
        self.table.setModel(self.all_model)
        self._apply_columns()
        self.source.reset_tail()
        self.tail_tracker = PCDateTracker(base_date=datetime.now().date())
        self.tail_line_no = 0
        self.tail_last_pc = None
        self._last_stats_ts = 0
        self.tail_timer.start(500)
        self.reminder_manager.close_all()
        self._reset_notify_counts()
        self.event_panel.update_snapshot(self.dyn.snapshot())
        self.scroll_btn.setEnabled(True)
        self.live_reset_btn.setEnabled(True)
        self._set_auto_scroll(True)
        self._refresh_file_label()
        self._set_state("录制中", "#4caf72")
        self.status_label.setText("实时跟随：从当前时刻开始显示全部新日志")
        self.count_label.setText("实时 0 行")
        self._start_resource_scan(build_index=True)

    def _stop_tail(self):
        self.tail_timer.stop()

    def _reset_live_from_now(self):
        self._stop_tail()
        self._stop_search()
        self._reset_resources()
        self.resource_tracker = ResourceTracker(load_resource_config())
        self._last_resource_ui_ts = 0.0
        self.source.reset_tail()
        self.index = LineIndex()
        self.clock = ClockMap()
        self.dyn = DynamicEventEngine(self.defs, self.clock, self.source, self.index)
        self.all_model = AllLinesModel(self.source, self.index, self.clock, self.dark)
        self.table.setModel(self.all_model)
        self._apply_columns()
        self.current_query = None
        self.tail_tracker = PCDateTracker(base_date=datetime.now().date())
        self.tail_line_no = 0
        self.tail_last_pc = None
        self.event_panel.update_snapshot(self.dyn.snapshot())
        self.tail_timer.start(500)
        self._reset_notify_counts()
        self.scroll_btn.setEnabled(True)
        self.live_reset_btn.setEnabled(True)
        self._set_auto_scroll(True)
        self._refresh_file_label()
        self._set_state("录制中", "#4caf72")
        self.status_label.setText("实时跟随：已从当前时刻重新开始显示和资源统计")
        self.count_label.setText("实时 0 行")

    def _reset_notify_counts(self):
        self._notify_counts = {
            ed.id: (self.dyn.counts.get(ed.id, 0) if self.dyn else 0)
            for ed in self.defs
        }

    def _check_event_notifications(self):
        if not self.live or self.dyn is None:
            return
        for ed in self.defs:
            count = self.dyn.counts.get(ed.id, 0)
            previous = self._notify_counts.get(ed.id, 0)
            if count <= previous:
                continue
            self._notify_counts[ed.id] = count
            if not ed.notify_enabled:
                continue
            hits = self.dyn.hits.get(ed.id, [])
            hit = hits[-1] if hits else None
            when = fmt_pc(hit.pc_ms) if hit is not None and hit.pc_ms else ""
            message = self._format_notify_message(ed, count, when)
            self.reminder_manager.notify(
                ed.id,
                ed.title,
                message,
                count,
                when,
                ed.notify_persistent,
                ed.notify_duration_s,
            )

    @staticmethod
    def _format_notify_message(ed, count: int, when: str) -> str:
        template = (ed.notify_message or "").strip()
        if not template:
            return f"事件「{ed.title}」已触发，第 {count} 次"
        return (
            template.replace("{事件}", ed.title)
            .replace("{次数}", str(count))
            .replace("{时间}", when or "-")
        )

    def _on_reminder_activated(self, event_id: str):
        try:
            self.showNormal()
            self.raise_()
            self.activateWindow()
        except Exception:
            pass
        self.on_event_selected(event_id)

    def _tail_tick(self):
        if not self.source or self.index is None or self.dyn is None:
            return
        reset, lines = self.source.read_new()
        self._refresh_file_label()
        if reset:
            self._reset_live_from_now()
            return
        if not lines:
            return
        old = self.index.count
        new_hits: list[Hit] = []
        for off, raw in lines:
            p = parse_line(raw, self.tail_line_no, off, self.tail_tracker, self.tail_last_pc)
            self.tail_last_pc = p.pc_ms
            self.tail_line_no += 1
            self.index.append(off, p.pc_ms)
            if p.dev_valid and p.pc_ms:
                self.clock.add(p.pc_ms, p.dev_sec)
            self.dyn.process_line(p, p.text)
            if self.resource_tracker:
                resource_sample = self.resource_tracker.feed(
                    p.text,
                    p.pc_ms,
                    p.dev_sec if p.dev_valid else None,
                    p.line_no,
                    off,
                )
                if resource_sample is not None:
                    self.resources.add(resource_sample)
            if self.current_query is not None:
                if self._live_accept(p, p.text, raw):
                    dev = p.dev_sec if p.dev_valid else None
                    dev_est = None
                    note = ""
                    if dev is None:
                        dev_est, _ = self.clock.estimate(p.pc_ms)
                        note = "无设备时间，已保留"
                    new_hits.append(
                        Hit(
                            offset=off,
                            line_no=self.tail_line_no,
                            pc_ms=p.pc_ms or 0,
                            dev_sec=dev,
                            dev_valid=bool(dev),
                            dev_est=dev_est,
                            time_note=note,
                            level=p.level,
                            snippet=p.text.strip()[:400],
                        )
                    )
        self.clock.build()
        self.all_model.append_from(old)
        if new_hits:
            self.hit_model.append_hits(new_hits)
        self.count_label.setText(
            f"实时 {self.index.count:,} 行"
            if self.current_query is None
            else f"命中 {self.hit_model.rowCount():,}"
        )
        self._check_event_notifications()
        if self._auto_scroll:
            QTimer.singleShot(0, self._scroll_to_bottom)
        now = time.time()
        if now - self._last_stats_ts > 1.0:
            self._last_stats_ts = now
            self.event_panel.update_snapshot(self.dyn.snapshot())
        if now - self._last_resource_ui_ts > 1.0:
            self._last_resource_ui_ts = now
            self._refresh_resource_ui()

    # ------------------------------------------------------------------
    def _live_accept(self, p, text: str, raw: bytes) -> bool:
        q = self.current_query
        if q is None:
            return True
        if q.levels and p.level not in q.levels:
            return False
        if self._live_scope == "events" and not self.ruleset.classify(text):
            return False
        if not q.match_all and not q.matches_text(text, raw, self.ruleset):
            return False
        ok, _est, _note = _time_filter(
            p,
            self._live_time_start,
            self._live_time_end,
            self.clock,
            self._live_keep_unknown,
        )
        return ok

    def _update_clear_time_btn(self, _text: str = ""):
        if hasattr(self, "clear_time_btn"):
            self.clear_time_btn.setEnabled(
                bool(self.time_start.text().strip() or self.time_end.text().strip())
            )

    def clear_time_filters(self):
        if not (self.time_start.text().strip() or self.time_end.text().strip()):
            return
        if not ConfirmDialog.ask(
            self,
            "清空时间条件",
            "确认清空开始时间和结束时间吗？",
            "清空",
        ):
            return
        self.time_start.clear()
        self.time_end.clear()
        self.time_error.setVisible(False)
        self._update_clear_time_btn()
        self.status_label.setText("已清空时间条件")
        if self.source:
            self.on_search()

    def _time_bounds(self, base: date):
        self.time_error.setVisible(False)
        self.time_start.setStyleSheet("")
        self.time_end.setStyleSheet("")
        st = self.time_start.text().strip()
        en = self.time_end.text().strip()
        start = parse_bound(st, base) if st else None
        end = parse_bound(en, base) if en else None
        if (st and start is None) or (en and end is None):
            self.time_error.setText("时间格式不对：请用 设备时间 YYYY-MM-DD HH:MM:SS / HH:MM:SS")
            self.time_error.setVisible(True)
            self.time_start.setStyleSheet("border:1px solid #e05a5a;")
            self.time_end.setStyleSheet("border:1px solid #e05a5a;")
            return None, None, False
        if start is not None and end is not None and end < start:
            end += 86400
        return start, end, True

    def _show_snippets(self):
        old = getattr(self, "_snippet_popup", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        popup = SnippetPopover(self.search_edit.text(), self)
        popup.insert_requested.connect(self._insert_snippet)
        self._snippet_popup = popup
        popup.show_at(self.snippet_btn)

    def _show_version_history(self):
        dlg = VersionHistoryDialog(self)
        dlg.exec()

    def _insert_snippet(self, text: str, replace: bool):
        text = (text or "").strip()
        if not text:
            return
        current = self.search_edit.text().strip()
        if replace or not current:
            self.search_edit.setText(text)
        else:
            self.search_edit.setText(current + " " + text)
        self.search_edit.setFocus()

    def _open_regex_builder(self):
        dlg = RegexBuilderDialog(self)
        dlg.insert_requested.connect(self._insert_regex)
        dlg.exec()

    def _insert_regex(self, pattern: str):
        pattern = (pattern or "").strip()
        if not pattern:
            return
        self.search_edit.setText("/" + pattern.replace("/", r"\/") + "/")
        self.search_edit.setFocus()

    def on_search(self):
        if not self.source:
            return
        start, end, ok = self._time_bounds(self.source.start_date)
        if not ok:
            return
        self.keep_unknown = self.keep_unknown_cb.isChecked()
        text = self.search_edit.text().strip()
        level = self.level_combo.currentData() or ""
        scope = "events" if self.scope_combo.currentText() == "仅事件" else "all"
        self._live_time_start = start
        self._live_time_end = end
        self._live_keep_unknown = self.keep_unknown
        self._live_scope = scope

        if not text:
            if self.live:
                if start is not None or end is not None or level or scope != "all":
                    q = Query(match_all=True)
                    if level:
                        q.levels = {level}
                    self.current_query = q
                    self._start_search(q, start, end, scope)
                    return
                # Clearing a filter only returns to the all-lines view of the
                # current live session. It must not reset the tail, index or
                # resource series. The explicit "从此刻" button does that.
                self._show_all_live_logs_preserving_session()
                return
            if (
                not self.live
                and start is None
                and end is None
                and not level
                and scope == "all"
                and self.all_model is not None
            ):
                self._stop_search()
                self.current_query = None
                self.table.setModel(self.all_model)
                self._apply_columns()
                self.view_mode = "all"
                self.count_label.setText(f"全部 {self.index.count:,} 行")
                self.status_label.setText("已显示全部日志")
                return
            q = Query(match_all=True)
            if level:
                q.levels = {level}
            self.current_query = q
            self._start_search(q, start, end, scope)
            return

        q = parse_query(text, self.aa_btn.isChecked())
        if q.error:
            self.status_label.setText(q.error)
            return
        if level:
            q.levels = {level}
        self.current_query = q
        self._start_search(q, start, end, scope)

    def _show_all_live_logs_preserving_session(self):
        """Leave a filter without resetting live rows or resource samples."""
        self._stop_search()
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)
        self.hit_model.clear()
        self.current_query = None
        if self.all_model is not None:
            self.table.setModel(self.all_model)
            self._apply_columns()
        self.view_mode = "all"
        self.count_label.setText(
            f"实时 {self.index.count:,} 行" if self.index is not None else "实时 0 行"
        )
        self.status_label.setText("已显示全部实时日志；资源统计保持连续")
        if self._auto_scroll:
            QTimer.singleShot(0, self._scroll_to_bottom)

    def _restart_live_from_now(self):
        if self.source and self.live:
            self._reset_live_from_now()

    def _start_search(self, q, start, end, scope):
        self._stop_search()
        self.hit_model.clear()
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.stop_btn.setVisible(True)
        self.stop_btn.setEnabled(True)
        self.search_btn.setEnabled(False)
        self.status_label.setText("搜索中…")
        self._search_start_size = self.source.size
        worker = SearchWorker(
            self.source,
            q,
            self.ruleset,
            scope,
            start,
            end,
            self,
            line_index=self.index,
            clock_map=self.clock,
            keep_unknown_time=self.keep_unknown,
        )
        self.search_worker = worker
        worker.progress.connect(self._on_search_progress)
        worker.done.connect(self._on_search_done)
        worker.failed.connect(self._on_search_failed)
        worker.start()

    def _on_search_progress(self, done, total, hits):
        if total:
            self.progress.setValue(int(min(100, done * 100 / total)))

    def _on_search_done(self, res):
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)
        if res.error:
            self.status_label.setText(res.error)
            return
        self.table.setModel(self.hit_model)
        self.hit_model.set_hits(res.hits)
        self._apply_columns()
        self.view_mode = "hits"
        if self._auto_scroll:
            QTimer.singleShot(0, self._scroll_to_bottom)
        unknown = sum(1 for h in res.hits if h.time_note.startswith("无设备时间"))
        extra = f"，无设备时间保留 {unknown}" if unknown else ""
        self.count_label.setText(f"命中 {len(res.hits):,}")
        self.status_label.setText(f"搜索完成：命中 {len(res.hits):,}{extra}，用时 {seconds(res.elapsed)}")
        if self.live:
            self.source.reset_tail(self._search_start_size)

    def _on_search_failed(self, msg):
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)
        self.status_label.setText("搜索失败：" + msg)

    def cancel_search(self):
        if self.search_worker and self.search_worker.isRunning():
            self.search_worker.cancel()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
        self.stop_btn.setEnabled(False)
        self.status_label.setText("已请求取消…")

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    def _table_context_menu(self, pos):
        if not self.source:
            return
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        selected = self.table.selectionModel().selectedRows()
        if not any(idx.row() == index.row() for idx in selected):
            self.table.clearSelection()
            self.table.setCurrentIndex(index)
            self.table.selectRow(index.row())
            selected = [index]
        rows = sorted({idx.row() for idx in selected})
        menu = QMenu(self.table)
        action = menu.addAction(f"加入速记（{len(rows)} 行）")
        action.triggered.connect(
            lambda _checked=False, rs=rows: self._add_table_rows_to_quick_notes(rs)
        )
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _add_table_rows_to_quick_notes(self, rows: list[int]):
        if not self.source:
            return
        notes: list[QuickNote] = []
        model = self.table.model()
        for row in rows:
            try:
                if model is self.all_model and self.index is not None:
                    offset = self.index.offsets[row]
                    line_no = row + 1
                    pc_ms = self.index.pc(row)
                    dev_sec = None
                elif model is self.hit_model:
                    hit = self.hit_model.hit_at(row)
                    if hit is None:
                        continue
                    offset = hit.offset
                    line_no = hit.line_no
                    pc_ms = hit.pc_ms or None
                    dev_sec = hit.dev_sec
                else:
                    continue
                _off, raw = self.source.read_line_at(offset)
                text = decode_bytes(raw).rstrip("\r\n")
                notes.append(
                    QuickNote(
                        self.source.display_path,
                        line_no,
                        offset,
                        text,
                        pc_ms,
                        dev_sec,
                        "main",
                    )
                )
            except Exception:
                continue
        self._finish_quick_notes(notes)

    def _add_detail_notes_to_quick_notes(self, blocks: list[int]):
        if not self.source:
            return
        notes: list[QuickNote] = []
        for block in blocks:
            if not (0 <= block < len(self._context_raw)):
                continue
            line_no = self._detail_first_line_no + block
            offset = (
                self._detail_offsets[block]
                if block < len(self._detail_offsets)
                else 0
            )
            pc_ms = None
            if self.index is not None and 0 < line_no <= self.index.count:
                pc_ms = self.index.pc(line_no - 1)
            notes.append(
                QuickNote(
                    self.source.display_path,
                    line_no,
                    offset,
                    self._context_raw[block],
                    pc_ms,
                    None,
                    "detail",
                )
            )
        self._finish_quick_notes(notes)

    def _finish_quick_notes(self, notes: list[QuickNote]):
        added = self.quick_notes.add_many(notes)
        if added:
            self.quick_panel.show_panel()
            self.status_label.setText(
                f"已加入速记 {added} 条，共 {self.quick_notes.count()} 条"
            )
        elif notes:
            self.status_label.setText("这些行已经在速记区中")
        self._update_quick_note_button()

    def _update_quick_note_button(self):
        count = self.quick_notes.count() if hasattr(self, "quick_notes") else 0
        self.quick_note_btn.setText(f"速记 {count}" if count else "速记")
        self.quick_note_btn.setToolTip(
            f"打开速记区（{count} 条）" if count else "打开速记区"
        )

    def _show_quick_notes(self):
        self.quick_panel.show_panel()

    def _clear_quick_notes(self):
        if hasattr(self, "quick_notes"):
            self.quick_notes.clear()

    def _table_clicked(self, index: QModelIndex):
        if self._drawer_open:
            self.close_drawer()
        if self.table.model() is self.all_model and self.all_model and self.index:
            row = index.row()
            self.show_detail_at(self.index.offsets[row], row + 1, self.index.pc(row), None)
        elif self.table.model() is self.hit_model:
            h = self.hit_model.hit_at(index.row())
            if h:
                self.show_detail_at(h.offset, h.line_no, h.pc_ms, h.dev_sec)

    def show_detail_at(self, offset, line_no, pc_ms, dev_sec):
        if not self.source:
            return
        try:
            lines, idx = self.source.read_context(offset, 100, 100)
        except Exception as e:
            self.status_label.setText(f"读取上下文失败：{e}")
            return
        self._context_raw = []
        self._detail_offsets = []
        out = []
        start_no = max(1, line_no - idx)
        for i, (off, raw) in enumerate(lines):
            text = decode_bytes(raw)
            self._context_raw.append(text)
            self._detail_offsets.append(off)
            mark = ">>" if i == idx else "  "
            out.append(f"{mark}{start_no + i:>8}  {text}")
        self._context_index = idx
        self._detail_first_line_no = start_no
        self.detail_box.setPlainText("\n".join(out))
        self.detail_label.setText(f"第 {line_no} 行（前后各 100 条，共 {len(lines)} 条）")
        self.detail.setVisible(True)
        self.detail_restore.setVisible(False)
        if self.detail.height() < 80:
            total = max(200, self.left_split.height())
            self.left_split.setSizes([max(120, total - 220), 220])
        block = self.detail_box.document().findBlockByNumber(idx)
        if block.isValid():
            cursor = self.detail_box.textCursor()
            cursor.setPosition(block.position())
            self.detail_box.setTextCursor(cursor)
            self.detail_box.centerCursor()
        self._highlight_detail_line(idx)
        self._start_detail_pulse()

    def _highlight_detail_line(self, block_no: int):
        block = self.detail_box.document().findBlockByNumber(block_no)
        if not block.isValid():
            self.detail_box.setExtraSelections([])
            return
        cursor = QTextCursor(block)
        block_fmt = QTextBlockFormat()
        block_fmt.setBackground(QColor(76, 154, 255, 55))
        cursor.setBlockFormat(block_fmt)
        cursor.select(QTextCursor.LineUnderCursor)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(76, 154, 255, 105))
        fmt.setProperty(QTextFormat.FullWidthSelection, True)
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cursor
        sel.format = fmt
        self.detail_box.setExtraSelections([sel])

    def _start_detail_pulse(self):
        self._pulse_anim.stop()
        self._pulse_effect.setOpacity(0.0)
        self._pulse_anim.start()
        self.detail.setProperty("active", True)
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)
        self._detail_highlight_timer.start(850)

    def _clear_detail_highlight(self):
        self.detail.setProperty("active", False)
        self.detail.style().unpolish(self.detail)
        self.detail.style().polish(self.detail)

    def _collapse_detail(self):
        if not self.detail.isVisible():
            return
        self._detail_saved_sizes = list(self.left_split.sizes())
        self.detail.setVisible(False)
        self.detail_restore.setVisible(True)
        total = max(200, self.left_split.height())
        self.left_split.setSizes([total, 0])

    def _restore_detail(self):
        self.detail_restore.setVisible(False)
        self.detail.setVisible(True)
        total = max(200, self.left_split.height())
        saved = self._detail_saved_sizes[1] if len(self._detail_saved_sizes) > 1 else 180
        h = max(120, min(saved, max(120, total - 120)))
        self.left_split.setSizes([max(120, total - h), h])

    def copy_current(self):
        if 0 <= self._context_index < len(self._context_raw):
            QApplication.clipboard().setText(self._context_raw[self._context_index])

    def copy_context(self):
        if self._context_raw:
            QApplication.clipboard().setText("\n".join(self._context_raw))

    # ------------------------------------------------------------------
    def _drawer_max_width(self) -> int:
        panel = self.event_panel.width() or 300
        handles = self.split.handleWidth() * 2
        available = self.width() - panel - 330 - handles
        max_by_window = int(self.width() * 2 / 3)
        return max(300, min(max_by_window, available))

    def _drawer_target_width(self) -> int:
        max_w = self._drawer_max_width()
        desired = self.drawer.preferred_width()
        return max(300, min(desired, max_w))

    def _clamp_drawer_width(self):
        if not self._drawer_open:
            return
        max_w = self._drawer_max_width()
        self.drawer.setMaximumWidth(max_w)
        current = self.drawer.width()
        if current > max_w:
            target = max_w
        elif current < 300:
            target = min(300, max_w)
        else:
            target = current
        total = max(600, self.split.width())
        panel = self.event_panel.width() or 300
        left = max(330, total - target - panel)
        self.split.setSizes([left, target, panel])

    def on_event_selected(self, event_id: str):
        ev = self.event_panel.get_event(event_id)
        if not ev:
            return
        was_visible = self.drawer.isVisible()
        self.drawer.set_event(ev)
        if not was_visible:
            target = self._drawer_target_width()
            max_w = self._drawer_max_width()
            self.drawer.setMinimumWidth(min(300, target))
            self.drawer.setMaximumWidth(max_w)
            self.drawer.setVisible(True)
            self._drawer_open = True
            total = max(600, self.split.width())
            panel = self.event_panel.width() or 300
            left = max(330, total - target - panel)
            self.split.setSizes([left, target, panel])
        else:
            self._drawer_open = True
            self.drawer.setVisible(True)

    def close_drawer(self):
        self.drawer.setVisible(False)
        self._drawer_open = False
        total = max(600, self.split.width())
        panel = self.event_panel.width() or 300
        self.split.setSizes([max(330, total - panel), 0, panel])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._drawer_open:
            QTimer.singleShot(0, self._clamp_drawer_width)

    def on_event_hit(self, hit: EventHit):
        self.show_detail_at(hit.offset, hit.line_no, hit.pc_ms, hit.dev_sec)

    def on_edit_events(self, event_id: str = ""):
        dlg = EventEditorDialog(
            self.defs, self.profile, self, initial_event_id=event_id
        )
        if dlg.exec():
            self.defs = dlg.result_events()
            save_profile(self.profile, self.defs)
            if self.live:
                self._reset_live_from_now()
            else:
                self._start_scan()

    # ------------------------------------------------------------------
    def _mode_changed(self, idx: int):
        if not self.source:
            return
        if idx == 1:
            self._start_scan()
        elif idx == 2:
            self._start_live()
        else:
            state = getattr(self, "_detected_state", ("finished", ""))[0]
            self._start_live() if state == "live" else self._start_scan()

    def _profile_changed(self, idx: int):
        key = self.profile_combo.itemData(idx)
        if not key:
            return
        self.profile = key
        self.defs, _ = load_profile(key)
        self._save_settings()
        if not self.source:
            return
        if self.live:
            self._reset_live_from_now()
        else:
            self._start_scan()

    def _stop_scan(self):
        if self.scan_worker:
            w = self.scan_worker
            self.scan_worker = None
            w.cancel()
            for sig in (w.done, w.failed, w.progress):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            w.wait(5000)

    # ------------------------------------------------------------------
    def _stop_resource_scan(self):
        if self.resource_scan_worker:
            w = self.resource_scan_worker
            self.resource_scan_worker = None
            self._resource_scan_seq += 1
            w.cancel()
            for sig in (w.done, w.failed, w.progress):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            w.wait(5000)

    def _reset_resources(self):
        self._stop_resource_scan()
        self.resources = ResourceSeries()
        self.resource_tracker = None
        if hasattr(self, "resource_panel"):
            self.resource_panel.set_scanning(False)
            self.resource_panel.set_series(self.resources)
        self._update_resource_button()

    def _start_resource_scan(self, build_index: bool = False):
        self._stop_resource_scan()
        if not self.source:
            self._update_resource_button()
            return
        if not self.live:
            self.resources = ResourceSeries()
            self.resource_tracker = None
        if not build_index:
            if self.index is None or self.index.count <= 0:
                self._update_resource_button()
                return
            scan_index = self.index
        else:
            scan_index = None
        self._resource_scan_seq += 1
        seq = self._resource_scan_seq
        self.resource_config = load_resource_config()
        self.resource_btn.setEnabled(True)
        self.resource_btn.setText("资源 分析中")
        self.resource_panel.set_scanning(True)
        w = ResourceScanWorker(self.source, scan_index, self.resource_config, self)
        self.resource_scan_worker = w
        w.progress.connect(
            lambda done, total, phase, s=seq: self._on_resource_progress(
                done, total, phase, s
            )
        )
        w.done.connect(lambda series, s=seq: self._on_resource_done(series, s))
        w.failed.connect(lambda msg, s=seq: self._on_resource_failed(msg, s))
        w.start()

    def _on_resource_progress(self, done: int, total: int, phase: str, seq: int):
        if seq != self._resource_scan_seq:
            return
        pct = int(min(100, done * 100 / total)) if total else 0
        self.resource_btn.setText(f"资源 分析中 {pct}%")

    def _on_resource_done(self, series: ResourceSeries, seq: int):
        if seq != self._resource_scan_seq:
            return
        self.resource_scan_worker = None
        scanned = series or ResourceSeries()
        if self.live:
            # Keep samples already received from the live tail and merge the
            # one-time scan of the file contents that existed at open time.
            for sample in scanned.samples:
                self.resources.add(sample)
        else:
            self.resources = scanned
        self.resource_panel.set_scanning(False)
        self.resource_panel.set_series(
            self.resources,
            "实时" if self.live else "全日志",
        )
        self._update_resource_button()

    def _on_resource_failed(self, msg: str, seq: int):
        if seq != self._resource_scan_seq:
            return
        self.resource_scan_worker = None
        if not self.live:
            self.resources = ResourceSeries()
        self.resource_panel.set_scanning(False)
        self.resource_panel.set_series(self.resources)
        self._update_resource_button()
        self.resource_btn.setToolTip(f"资源分析失败：{msg}")

    def _update_resource_button(self):
        if not self.source:
            self.resource_btn.setEnabled(False)
            self.resource_btn.setText("资源 --")
            self.resource_btn.setToolTip("先打开日志")
            return
        self.resource_btn.setEnabled(True)
        if self.resource_scan_worker is not None:
            return
        cpu = (
            self.resources.latest_cpu_sample.cpu_busy
            if self.resources.latest_cpu_sample is not None
            else None
        )
        mem = (
            self.resources.latest_mem_sample.mem_used_pct
            if self.resources.latest_mem_sample is not None
            else None
        )
        parts = []
        if cpu is not None:
            parts.append(f"CPU 使用 {cpu:.1f}%")
        if mem is not None:
            parts.append(f"内存 使用 {mem:.1f}%")
        self.resource_btn.setText(" · ".join(parts) if parts else "资源 --")
        count = len(self.resources.samples)
        self.resource_btn.setToolTip(
            f"CPU/内存资源占用，采样 {count} 条；点击打开趋势"
            if count
            else "未识别到资源占用日志；点击查看说明"
        )

    def _toggle_resource_panel(self):
        if self.resource_panel.isVisible():
            self._hide_resource_panel()
        else:
            self._show_resource_panel()

    def _show_resource_panel(self):
        self.resource_panel.setVisible(True)
        total = max(300, self.workspace_split.height())
        height = max(170, min(self._resource_panel_height, max(170, total - 250)))
        self.workspace_split.setSizes([max(200, total - height), height])
        if self.resource_scan_worker is not None:
            self.resource_panel.set_scanning(True)
        else:
            self.resource_panel.set_scanning(False)
            self.resource_panel.set_series(
                self.resources, "实时" if self.live else "全日志"
            )

    def _hide_resource_panel(self):
        if self.resource_panel.isVisible() and self.resource_panel.height() > 0:
            self._resource_panel_height = self.resource_panel.height()
        self.resource_panel.setVisible(False)

    def _refresh_resource_ui(self):
        self._update_resource_button()
        if self.resource_panel.isVisible() and self.resource_scan_worker is None:
            self.resource_panel.set_series(
                self.resources, "实时" if self.live else "全日志"
            )

    def _locate_resource_sample(self, sample):
        if not self.source or sample is None:
            return
        self.show_detail_at(
            sample.offset,
            sample.line_no,
            sample.pc_ms,
            sample.dev_sec,
        )

    def _show_resource_settings(self):
        dlg = ResourceSettingsDialog(self.resource_config, parent=self)
        if not dlg.exec():
            return
        self.resource_config = dlg.build_config()
        self._stop_resource_scan()
        if self.live:
            self.resources = ResourceSeries()
            self.resource_tracker = ResourceTracker(self.resource_config)
            self._last_resource_ui_ts = 0.0
            self.resource_panel.set_scanning(True)
            self.resource_panel.set_series(self.resources)
            self._start_resource_scan(build_index=True)
        elif self.source and self.index is not None and self.index.count > 0:
            self._start_resource_scan()
        else:
            self._update_resource_button()
        self.status_label.setText("资源解析配置已保存，正在按新关键词分析")

    def _stop_search(self):
        if self.search_worker:
            w = self.search_worker
            self.search_worker = None
            w.cancel()
            for sig in (w.done, w.failed, w.progress):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            w.wait(5000)

    def _stop_all(self):
        self._stop_tail()
        self._stop_scan()
        self._stop_search()
        self._stop_resource_scan()
        self.progress.setVisible(False)
        self.stop_btn.setVisible(False)
        self.search_btn.setEnabled(True)

    def _set_state(self, text, color):
        fg = "#0d1117" if color in ("#4caf72", "#d8a13a") else "#ffffff"
        self.state_label.setText(text)
        self.state_label.setStyleSheet(
            f"padding:2px 8px; border-radius:8px; background:{color}; color:{fg};"
        )

    def _warn(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Information)
        box.addButton("知道了", QMessageBox.AcceptRole)
        box.exec()

    def _notice(self, title: str, message: str, success: bool = True):
        old = getattr(self, "_notice_dialog", None)
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        dlg = NoticeDialog(title, message, success, self)
        self._notice_dialog = dlg
        dlg.show()

    # ------------------------------------------------------------------
    def export_csv(self):
        if self._exporting:
            return
        model = self.table.model()
        if model is None or model.rowCount() == 0:
            self._warn("没有可导出的结果", "先搜索或过滤出结果。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出结果",
            os.path.join(self.last_dir, "日志结果.csv"),
            "表格文件 (*.csv)",
        )
        if not path:
            return
        n = min(model.rowCount(), 200000)
        progress = ExportProgressDialog("正在导出表格", self)
        progress.set_detail(f"共 {n:,} 行")
        progress.set_progress(0, n)
        progress.show()
        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
        self._exporting = True
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["行号", "设备时间", "电脑时间", "级别", "内容"])
                for r in range(n):
                    row = []
                    for c in (0, 1, 2, 3, 5):
                        row.append(str(model.data(model.index(r, c)) or ""))
                    w.writerow(row)
                    if r % 250 == 0:
                        progress.set_progress(r + 1, n)
                        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
            progress.set_progress(n, n)
            progress.finish()
            extra = "（已达到 20 万行上限，仅导出前 20 万行）" if model.rowCount() > 200000 else ""
            self.status_label.setText(f"已导出 {n:,} 行：{path}")
            self._notice("导出成功", f"已导出 {n:,} 行{extra}\n文件：{path}", True)
        except Exception as e:
            progress.finish()
            self.status_label.setText("导出失败")
            self._notice("导出失败", f"无法写入文件：\n{path}\n\n原因：{e}", False)
        finally:
            self._exporting = False

    def export_resources_csv(self):
        if self._exporting:
            return
        if not self.resources.samples:
            self._warn("没有资源数据", "当前日志未识别到 CPU/内存资源采样。")
            return
        stem = "日志"
        if self.source:
            stem = os.path.splitext(os.path.basename(self.source.display_path))[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出资源占用",
            os.path.join(self.last_dir, f"资源占用_{stem}.csv"),
            "表格文件 (*.csv)",
        )
        if not path:
            return
        samples = list(self.resources.samples)
        n = len(samples)
        progress = ExportProgressDialog("正在导出资源占用", self)
        progress.set_detail(f"共 {n:,} 条资源采样")
        progress.set_progress(0, n)
        progress.show()
        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
        self._exporting = True
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(
                    [
                        "行号",
                        "电脑时间",
                        "设备时间",
                        "CPU使用率(%)",
                        "USER",
                        "SYS",
                        "WAIT",
                        "IDLE",
                        "SIRQ",
                        "SOFTIRQ",
                        "IRQ",
                        "NICE",
                        "STEAL",
                        "内存总量(KB)",
                        "内存空闲(KB)",
                        "内存可用(KB)",
                        "Buffers(KB)",
                        "Cache(KB)",
                        "应用占用(KB)",
                        "应用占用(%)",
                        "原始日志",
                    ]
                )
                for i, sample in enumerate(samples):
                    cpu = sample.cpu_fields
                    mem = sample.mem_bytes

                    def kb(key):
                        value = mem.get(key)
                        return f"{value / 1024.0:.2f}" if value is not None else ""

                    writer.writerow(
                        [
                            sample.line_no,
                            fmt_pc(sample.pc_ms) if sample.pc_ms else "",
                            fmt_dev(sample.dev_sec, True) if sample.dev_sec else "",
                            f"{sample.cpu_busy:.2f}"
                            if sample.cpu_busy is not None
                            else "",
                            f"{cpu.get('user', '')}",
                            f"{cpu.get('sys', '')}",
                            f"{cpu.get('wait', '')}",
                            f"{cpu.get('idle', '')}",
                            f"{cpu.get('sirq', '')}",
                            f"{cpu.get('softirq', '')}",
                            f"{cpu.get('irq', '')}",
                            f"{cpu.get('nice', '')}",
                            f"{cpu.get('steal', '')}",
                            kb("total"),
                            kb("free"),
                            kb("available"),
                            kb("buffers"),
                            kb("cache"),
                            f"{sample.mem_used / 1024.0:.2f}"
                            if sample.mem_used is not None
                            else "",
                            f"{sample.mem_used_pct:.2f}"
                            if sample.mem_used_pct is not None
                            else "",
                            sample.text.replace("\r", " ").replace("\n", " "),
                        ]
                    )
                    if i % 250 == 0:
                        progress.set_progress(i + 1, n)
                        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
            progress.set_progress(n, n)
            progress.finish()
            self.status_label.setText(f"已导出 {n:,} 条资源采样：{path}")
            self._notice("导出成功", f"资源占用已导出。\n文件：{path}", True)
        except Exception as e:
            progress.finish()
            self.status_label.setText("资源导出失败")
            self._notice("导出失败", f"无法写入文件：\n{path}\n\n原因：{e}", False)
        finally:
            self._exporting = False

    def export_resource_chart_png(self):
        if not self.resources.samples:
            self._warn("没有资源数据", "当前日志未识别到 CPU/内存资源采样。")
            return
        stem = "日志"
        if self.source:
            stem = os.path.splitext(os.path.basename(self.source.display_path))[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出资源趋势图",
            os.path.join(self.last_dir, f"资源趋势_{stem}.png"),
            "PNG 图片 (*.png)",
        )
        if not path:
            return
        try:
            if self.resource_panel.isVisible() and self.resource_panel.chart.width() > 20:
                pix = self.resource_panel.chart.grab()
            else:
                chart = ResourceChart()
                chart.set_dark(self.dark)
                chart.set_series(self.resources)
                chart.resize(1200, 300)
                pix = chart.grab()
            if not pix.save(path, "PNG"):
                raise OSError("保存 PNG 失败")
            self.status_label.setText(f"已导出资源趋势图：{path}")
            self._notice("导出成功", f"资源趋势图已导出。\n文件：{path}", True)
        except Exception as e:
            self.status_label.setText("资源图表导出失败")
            self._notice("导出失败", f"无法写入文件：\n{path}\n\n原因：{e}", False)

    def _resource_markdown_lines(self) -> list[str]:
        if not self.resources.samples:
            return []
        lines = ["", "## 资源占用", ""]
        lines.append(f"- 数据范围：{'实时' if self.live else '全日志'}")
        lines.append(f"- 采样数：{len(self.resources.samples)}")
        cpu = self.resources.latest_cpu_sample
        mem = self.resources.latest_mem_sample
        if cpu and cpu.cpu_busy is not None:
            lines.extend(
                [
                    "",
                    "### CPU",
                    f"- 当前使用率：{cpu.cpu_busy:.1f}%（剩余 {100 - cpu.cpu_busy:.1f}%）",
                ]
            )
            if self.resources.cpu_peak is not None:
                lines.append(
                    f"- 峰值：{self.resources.cpu_peak:.1f}% / "
                    f"平均：{self.resources.avg_cpu:.1f}%"
                )
            breakdown = " / ".join(
                f"{k.upper()} {v:g}" for k, v in cpu.cpu_fields.items()
            )
            if breakdown:
                lines.append(f"- 字段：{breakdown}")
        if mem and (mem.mem_used_pct is not None or mem.mem_bytes):
            lines.extend(["", "### 内存"])
            if mem.mem_used_pct is not None:
                lines.append(
                    f"- 应用占用：{mem.mem_used_pct:.1f}%"
                    f"（剩余 {100 - mem.mem_used_pct:.1f}%）"
                )
            if self.resources.mem_peak is not None:
                lines.append(
                    f"- 峰值：{self.resources.mem_peak:.1f}% / "
                    f"平均：{self.resources.avg_mem:.1f}%"
                )
            labels = {
                "total": "总量",
                "free": "空闲",
                "available": "可用",
                "buffers": "Buffers",
                "cache": "Cache",
            }
            for key, label in labels.items():
                value = mem.mem_bytes.get(key)
                if value is not None:
                    lines.append(f"- {label}：{format_bytes(value)}")
        return lines

    def export_markdown(self):
        if self._exporting:
            return
        if not self.snapshot:
            self._warn("没有统计", "先打开并扫描日志。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出事件统计",
            os.path.join(self.last_dir, "事件统计.md"),
            "说明文件 (*.md)",
        )
        if not path:
            return
        lines = ["# 串口日志回放统计事件统计", "", f"- 文件：`{self.source.display_path if self.source else ''}`"]
        for ev in self.snapshot.get("events", []):
            if not ev.get("enabled", True):
                continue
            lines.append(f"- {ev['title']}：{ev['count']}")
            for h in (ev.get("hits") or [])[:20]:
                dev = fmt_dev(h.dev_sec, True) if h.dev_sec else (
                    "~" + fmt_dev(h.dev_est, True) if h.dev_est else "无设备时间"
                )
                lines.append(f"  - {dev}  {h.matched} {h.param}  {h.note}")
        lines.extend(self._resource_markdown_lines())
        progress = ExportProgressDialog("正在导出事件统计", self, busy=True)
        progress.set_detail("正在写入说明文件…")
        progress.show()
        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
        self._exporting = True
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            progress.finish()
            self.status_label.setText("已导出事件统计")
            self._notice("导出成功", f"事件统计已导出。\n文件：{path}", True)
        except Exception as e:
            progress.finish()
            self.status_label.setText("导出失败")
            self._notice("导出失败", f"无法写入文件：\n{path}\n\n原因：{e}", False)
        finally:
            self._exporting = False

