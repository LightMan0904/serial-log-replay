"""事件配置对话框：中文提示、xParam 模糊匹配、模式说明与校验。"""
from __future__ import annotations

import copy
import json

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..eventdefs import (
    PROFILE_LABELS,
    EventDef,
    default_events,
    expand_keyword,
    export_compact,
    has_placeholder,
    import_compact,
)
from .dialogs import ConfirmDialog, NoticeDialog
from .event_list import EventListWidget
from .focus_wheel import FocusWheelComboBox, FocusWheelSpinBox
from .labels import KIND_ITEMS, MODE_HINTS, MODE_ITEMS, kind_label, mode_label


class EventEditorDialog(QDialog):
    def __init__(self, events: list[EventDef], profile: str, parent=None, initial_event_id: str = ""):
        super().__init__(parent)
        self.profile = profile
        self.profile_label = PROFILE_LABELS.get(profile, "事件方案")
        self.setWindowTitle(f"事件配置 — {self.profile_label}")
        self.events = copy.deepcopy(events)
        self._loading = False
        self._last_row = -1
        self._initial_event_id = initial_event_id or ""

        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            width = min(980, int(avail.width() * 0.9))
            height = min(700, int(avail.height() * 0.9))
        else:
            width, height = 980, 700
        self.resize(width, height)
        self.setMinimumSize(860, 600)

        # ---- left event list -------------------------------------------
        self.list = EventListWidget()
        self.list.setFixedWidth(300)
        self.list.setSpacing(3)
        self.list.setWordWrap(True)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._load_row)
        self.list.drag_started.connect(self._apply_current)
        self.list.order_changed.connect(self._on_list_reordered)
        self.list.setMinimumHeight(320)

        left_title = QLabel("事件列表")
        left_title.setObjectName("sectionTitle")
        left_hint = QLabel("选中后编辑右侧字段；事件较多时可用滚轮上下查看。")
        left_hint.setObjectName("fieldHint")
        left_hint.setWordWrap(True)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(6)
        ll.addWidget(left_title)
        ll.addWidget(left_hint)
        ll.addWidget(self.list, 1)

        # ---- right form -------------------------------------------------
        self.title = QLineEdit()
        self.title.setPlaceholderText("显示在右侧事件方块上的名称")

        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText("多个关键词用 | 分隔，例如：日志关键词[xParam]")
        self.params = QLineEdit()
        self.params.setPlaceholderText("xParam 的实际值，用逗号分隔")
        self.mode = FocusWheelComboBox()
        for value, label in MODE_ITEMS:
            self.mode.addItem(label, value)
        self.kind = FocusWheelComboBox()
        for value, label in KIND_ITEMS:
            self.kind.addItem(label, value)
        self.gap = FocusWheelSpinBox()
        self.gap.setRange(1, 86400)
        self.gap.setValue(600)
        self.gap.setSuffix(" 秒")
        self.start_keywords = QLineEdit()
        self.start_keywords.setPlaceholderText(
            "仅运行结束推断使用，例如：启动日志中的固定文字"
        )
        self.dedupe = FocusWheelSpinBox()
        self.dedupe.setRange(0, 86400)
        self.dedupe.setSuffix(" 秒")
        self.case = QCheckBox("区分大小写")
        self.enabled = QCheckBox("启用该事件")
        self.enabled.setChecked(True)
        self.notify = QCheckBox("开启事件提醒")
        self.notify_message = QLineEdit()
        self.notify_message.setPlaceholderText(
            "自定义提醒内容，可留空；支持 {事件}、{次数}、{时间}"
        )
        self.notify_message.setMaxLength(500)
        self.notify_duration = FocusWheelSpinBox()
        self.notify_duration.setRange(1, 3600)
        self.notify_duration.setValue(8)
        self.notify_duration.setSuffix(" 秒")
        self.notify_persistent = QCheckBox("常显（不自动关闭）")

        def hint(text: str) -> QLabel:
            lb = QLabel(text)
            lb.setObjectName("fieldHint")
            lb.setWordWrap(True)
            return lb

        match_box = QGroupBox("匹配设置")
        match_form = QFormLayout(match_box)
        match_form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        match_form.setHorizontalSpacing(10)
        match_form.setVerticalSpacing(4)
        match_form.addRow("标题", self.title)
        match_form.addRow("", hint("显示在右侧事件方块上的名称。"))
        match_form.addRow("关键词（支持 xParam）", self.keywords)
        match_form.addRow(
            "",
            hint("多个关键词用 | 分隔。xParam 是模糊值占位符，例如：日志关键词[xParam]；"
                 "只有一个关键词时直接填日志中的固定文字。"),
        )
        match_form.addRow("参数值（xParam 实际值）", self.params)
        match_form.addRow(
            "",
            hint("填写 xParam 的实际值，用逗号分隔。"
                 "关键词里没有 xParam 时，参数作为附加过滤条件使用。"),
        )
        match_form.addRow("重复去重窗口", self.dedupe)
        match_form.addRow("", hint("同一事件在多少秒内重复出现只记一次；0 表示不去重。"))
        match_form.addRow("", self.case)
        match_form.addRow("", self.enabled)

        infer_box = QGroupBox("推断设置")
        infer_form = QFormLayout(infer_box)
        infer_form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        infer_form.setHorizontalSpacing(10)
        infer_form.setVerticalSpacing(4)
        infer_form.addRow("匹配方式", self.mode)
        self.mode_hint = hint(MODE_HINTS["keyword"])
        infer_form.addRow("", self.mode_hint)
        infer_form.addRow("启动锚点", self.start_keywords)
        infer_form.addRow(
            "",
            hint("仅运行结束推断使用。出现该日志时，把上一轮最后一条非空日志记为结束；"
                 "例如：启动日志中的固定文字。"),
        )
        infer_form.addRow("网络中断类型", self.kind)
        infer_form.addRow(
            "",
            hint("仅网络中断推断使用。选择本事件表示“断开”还是“恢复”。"),
        )
        infer_form.addRow("中断判定阈值", self.gap)
        infer_form.addRow(
            "",
            hint("仅网络中断推断使用。同一目标地址两次网络探测间隔超过此秒数，判定为中断。"),
        )

        notify_box = QGroupBox("提醒设置")
        notify_form = QFormLayout(notify_box)
        notify_form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        notify_form.setHorizontalSpacing(10)
        notify_form.setVerticalSpacing(4)
        notify_form.addRow("", self.notify)
        notify_form.addRow("提醒内容", self.notify_message)
        notify_form.addRow(
            "",
            hint("留空时显示默认“事件已触发”；支持 {事件}、{次数}、{时间}。"),
        )
        notify_form.addRow("显示时长", self.notify_duration)
        notify_form.addRow("", self.notify_persistent)
        notify_form.addRow(
            "",
            hint("仅实时跟随触发提醒；开放实时日志时生效。常显提醒需手动关闭。"),
        )

        self.preview = QLabel("")
        self.preview.setObjectName("xparamPreview")
        self.preview.setWordWrap(True)
        match_form.addRow("", self.preview)
        self.error_label = QLabel("")
        self.error_label.setObjectName("configError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)

        right_body = QWidget()
        right_layout = QVBoxLayout(right_body)
        right_layout.setContentsMargins(4, 2, 4, 2)
        right_layout.setSpacing(8)
        right_layout.addWidget(match_box)
        right_layout.addWidget(infer_box)
        right_layout.addWidget(notify_box)
        right_layout.addWidget(self.error_label)
        right_layout.addStretch(1)
        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setWidget(right_body)
        self.right_scroll.setFrameShape(QFrame.NoFrame)

        # ---- buttons ----------------------------------------------------
        self.add_btn = QPushButton("新增事件")
        self.del_btn = QPushButton("删除事件")
        self.reset_btn = QPushButton("恢复默认")
        self.import_btn = QPushButton("导入配置")
        self.export_btn = QPushButton("导出配置")
        self.save_btn = QPushButton("保存")
        self.cancel_btn = QPushButton("取消")
        self.save_btn.setDefault(True)

        left_btns = QHBoxLayout()
        for b in (self.add_btn, self.del_btn, self.reset_btn, self.import_btn, self.export_btn):
            left_btns.addWidget(b)
        left_btns.addStretch(1)
        right_btns = QHBoxLayout()
        right_btns.addStretch(1)
        right_btns.addWidget(self.save_btn)
        right_btns.addWidget(self.cancel_btn)
        bottom = QHBoxLayout()
        bottom.addLayout(left_btns, 1)
        bottom.addLayout(right_btns)

        center = QHBoxLayout()
        center.setSpacing(12)
        center.addWidget(left)
        center.addWidget(self.right_scroll, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addLayout(center, 1)
        lay.addLayout(bottom)

        self.add_btn.clicked.connect(self._add)
        self.del_btn.clicked.connect(self._delete)
        self.reset_btn.clicked.connect(self._reset)
        self.import_btn.clicked.connect(self._import)
        self.export_btn.clicked.connect(self._export)
        self.save_btn.clicked.connect(self._save)
        self.cancel_btn.clicked.connect(self.reject)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.notify.toggled.connect(self._update_notify_controls)
        self.notify_persistent.toggled.connect(self._update_notify_controls)
        self.keywords.textChanged.connect(self._update_preview)
        self.params.textChanged.connect(self._update_preview)
        self.title.textChanged.connect(self._update_preview)

        self._reload()
        self._mode_changed()
        self._update_notify_controls()

    # ------------------------------------------------------------------
    def _reload(self, select_row=None):
        self._loading = True
        self.list.clear()
        for e in self.events:
            item = QListWidgetItem(self._item_text(e))
            item.setData(Qt.UserRole, e.id)
            item.setSizeHint(QSize(280, 52))
            item.setToolTip(e.title)
            self.list.addItem(item)
        self._loading = False
        self._last_row = -1
        has_events = bool(self.events)
        self.right_scroll.setEnabled(has_events)
        self.save_btn.setEnabled(has_events)
        self.del_btn.setEnabled(has_events)
        if has_events:
            if select_row is not None:
                target = max(0, min(int(select_row), len(self.events) - 1))
            elif self._initial_event_id:
                target = 0
                for i, event in enumerate(self.events):
                    if event.id == self._initial_event_id:
                        target = i
                        break
                self._initial_event_id = ""
            else:
                target = 0
            self.list.setCurrentRow(target)
            item = self.list.item(target)
            if item is not None:
                self.list.scrollToItem(item)
        else:
            self._clear_form()

    def _clear_form(self):
        self._loading = True
        self.title.clear()
        self.keywords.clear()
        self.params.clear()
        self.mode.setCurrentIndex(0)
        self.kind.setCurrentIndex(0)
        self.gap.setValue(600)
        self.start_keywords.clear()
        self.dedupe.setValue(0)
        self.case.setChecked(False)
        self.enabled.setChecked(True)
        self.notify.setChecked(False)
        self.notify_message.clear()
        self.notify_duration.setValue(8)
        self.notify_persistent.setChecked(False)
        self.preview.clear()
        self.error_label.setVisible(False)
        self._loading = False
        self._update_notify_controls()

    def _item_text(self, e: EventDef) -> str:
        status = "已启用" if e.enabled else "已停用"
        if e.notify_enabled:
            status += " · 提醒开"
        return f"{e.title}\n{mode_label(e.mode)} · {status}"

    def _current(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.events):
            return self.events[i]
        return None

    def _on_list_reordered(self):
        ids = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        by_id = {e.id: e for e in self.events}
        if len(ids) != len(self.events) or any(i not in by_id for i in ids):
            return
        self.events = [by_id[i] for i in ids]
        current_item = self.list.currentItem()
        selected_id = current_item.data(Qt.UserRole) if current_item else None
        if selected_id in by_id:
            row = ids.index(selected_id)
        else:
            row = max(0, self.list.currentRow())
        self._last_row = -1
        self.list.blockSignals(True)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self._load_row(row)

    def _load_row(self, row):
        if self._loading or not (0 <= row < len(self.events)):
            return
        if self._last_row >= 0 and self._last_row != row:
            self._apply_row(self._last_row)
        self._last_row = row
        e = self.events[row]
        self._loading = True
        self.title.setText(e.title)
        self.keywords.setText(" | ".join(e.keywords))
        self.params.setText(",".join(e.params))
        mi = self.mode.findData(e.mode)
        self.mode.setCurrentIndex(mi if mi >= 0 else 0)
        ki = self.kind.findData(e.kind)
        self.kind.setCurrentIndex(ki if ki >= 0 else 0)
        self.gap.setValue(e.gap_seconds)
        self.start_keywords.setText(" | ".join(e.start_keywords))
        self.dedupe.setValue(e.dedupe_seconds)
        self.case.setChecked(e.case_sensitive)
        self.enabled.setChecked(e.enabled)
        self.notify.setChecked(e.notify_enabled)
        self.notify_message.setText(e.notify_message)
        self.notify_duration.setValue(e.notify_duration_s)
        self.notify_persistent.setChecked(e.notify_persistent)
        self._loading = False
        self._mode_changed()
        self._update_notify_controls()
        self._update_preview()

    def _apply_row(self, idx):
        if not (0 <= idx < len(self.events)):
            return
        e = self.events[idx]
        e.title = self.title.text().strip() or e.id
        e.keywords = [x.strip() for x in self.keywords.text().split("|") if x.strip()]
        e.params = [
            x.strip()
            for x in self.params.text().replace("，", ",").split(",")
            if x.strip()
        ]
        e.mode = self.mode.currentData() or "keyword"
        e.kind = self.kind.currentData() or "drop"
        e.gap_seconds = self.gap.value()
        e.start_keywords = [
            x.strip() for x in self.start_keywords.text().split("|") if x.strip()
        ]
        e.dedupe_seconds = self.dedupe.value()
        e.case_sensitive = self.case.isChecked()
        e.enabled = self.enabled.isChecked()
        e.notify_enabled = self.notify.isChecked()
        e.notify_message = self.notify_message.text().strip()
        e.notify_duration_s = self.notify_duration.value()
        e.notify_persistent = self.notify_persistent.isChecked()
        item = self.list.item(idx)
        if item:
            item.setText(self._item_text(e))
            item.setToolTip(e.title)

    def _apply_current(self):
        self._apply_row(self.list.currentRow())

    # ------------------------------------------------------------------
    def _update_notify_controls(self, _checked=None):
        if not hasattr(self, "notify"):
            return
        enabled = self.notify.isChecked()
        persistent = self.notify_persistent.isChecked()
        self.notify_message.setEnabled(enabled)
        self.notify_persistent.setEnabled(enabled)
        self.notify_duration.setEnabled(enabled and not persistent)
        if enabled and persistent:
            self.notify_duration.setToolTip("常显提醒不会自动关闭，忽略显示时长。")
        else:
            self.notify_duration.setToolTip("提醒自动消失的秒数。")

    def _mode_changed(self, _idx=None):
        mode = self.mode.currentData() or "keyword"
        is_run = mode == "run_end"
        is_ping = mode == "ping_gap"
        is_keyword = mode == "keyword"
        self.mode_hint.setText(MODE_HINTS.get(mode, ""))
        self.start_keywords.setEnabled(is_run)
        self.kind.setEnabled(is_ping)
        self.gap.setEnabled(is_ping)
        self.keywords.setEnabled(not is_run)
        self.params.setEnabled(is_keyword)
        self.start_keywords.setToolTip(
            "仅运行结束推断使用" if is_run else "当前模式不使用启动锚点"
        )
        self.kind.setToolTip(
            "仅网络中断推断使用" if is_ping else "当前模式不使用网络中断类型"
        )
        self.gap.setToolTip(
            "仅网络中断推断使用" if is_ping else "当前模式不使用中断判定阈值"
        )
        self.params.setToolTip(
            "关键词里的 xParam 实际值" if is_keyword else "当前模式不使用参数值"
        )
        self._update_preview()

    def _update_preview(self):
        if not hasattr(self, "preview"):
            return
        self.error_label.setVisible(False)
        mode = self.mode.currentData() or "keyword"
        if self._loading:
            return
        if mode == "run_end":
            anchors = self.start_keywords.text().strip()
            self.preview.setText(
                f"推断方式：遇到启动锚点「{anchors or '未填写'}」时，"
                "把上一轮最后一条非空日志记为运行结束。"
            )
            return
        if mode == "ping_gap":
            target = self.keywords.text().strip() or "网络探测日志"
            self.preview.setText(
                f"推断方式：识别「{target}」，同一目标地址的探测间隔超过 "
                f"{self.gap.value()} 秒时，记录为「{kind_label(self.kind.currentData())}」。"
            )
            return
        kws = [x.strip() for x in self.keywords.text().split("|") if x.strip()]
        params = [
            x.strip()
            for x in self.params.text().replace("，", ",").split(",")
            if x.strip()
        ]
        examples = []
        for kw in kws:
            if has_placeholder(kw):
                for p in params[:4]:
                    examples.append(expand_keyword(kw, p))
            elif params:
                examples.append(f"{kw}（同时包含参数 {params[0]}）")
            else:
                examples.append(kw)
        if examples:
            self.preview.setText("实际匹配示例：" + " / ".join(examples[:8]))
        else:
            self.preview.setText("填写关键词后，这里会显示实际匹配示例。")

    # ------------------------------------------------------------------
    def _add(self):
        n = 1
        ids = {e.id for e in self.events}
        while f"custom_{n}" in ids:
            n += 1
        self.events.append(
            EventDef(
                id=f"custom_{n}",
                title=f"自定义事件 {n}",
                keywords=["关键字"],
                builtin=False,
            )
        )
        self._reload(len(self.events) - 1)

    def _delete(self):
        i = self.list.currentRow()
        if not (0 <= i < len(self.events)):
            return
        event = self.events[i]
        if not ConfirmDialog.ask(
            self,
            "删除事件",
            f"确认删除事件「{event.title}」吗？\n删除后需要保存配置才会生效。",
            "删除",
        ):
            return
        self.events.pop(i)
        target = i if i < len(self.events) else len(self.events) - 1
        self._reload(select_row=target)

    def _reset(self):
        self.events = default_events(self.profile)
        self._reload(select_row=0)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入事件配置", "", "事件配置文件 (*.json)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            imported = import_compact(data)
            if imported:
                self.events = imported
                self._reload(select_row=0)
        except Exception as exc:
            self.error_label.setText(f"导入失败：{exc}")
            self.error_label.setVisible(True)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出事件配置", "事件配置.json", "事件配置文件 (*.json)"
        )
        if not path:
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(export_compact(self.events), f, ensure_ascii=False, indent=1)
            QApplication.restoreOverrideCursor()
            self._notice = NoticeDialog(
                "导出成功", f"事件配置已导出。\n文件：{path}", True, self
            )
            self._notice.show()
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self.error_label.setText(f"导出失败：{exc}")
            self.error_label.setVisible(True)
            self._notice = NoticeDialog(
                "导出失败", f"无法写入文件：\n{path}\n\n原因：{exc}", False, self
            )
            self._notice.show()

    def _save(self):
        self._apply_current()
        for i, e in enumerate(self.events):
            err = e.validate()
            if err:
                self.list.setCurrentRow(i)
                self.error_label.setText(f"第 {i + 1} 个事件（{e.title}）：{err}")
                self.error_label.setVisible(True)
                return
        self.accept()

    def result_events(self) -> list[EventDef]:
        self._apply_current()
        return self.events
