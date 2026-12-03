"""Search-line editor and a beginner-friendly regular-expression builder."""
from __future__ import annotations

import re

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class SearchLineEdit(QLineEdit):
    regex_builder_requested = Signal()

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        action = menu.addAction("快速生成正则表达式…")
        action.triggered.connect(self.regex_builder_requested)
        menu.exec(event.globalPos())


MODE_ITEMS = [
    ("contains", "包含文字"),
    ("starts", "以…开头"),
    ("ends", "以…结尾"),
    ("any", "多个关键词任一"),
    ("exclude", "排除包含"),
    ("number", "数字范围"),
    ("ip", "IP 地址"),
    ("time", "时间格式"),
    ("keyvalue", "键值对"),
    ("level", "日志级别"),
    ("custom", "自定义正则"),
]

IP_PATTERN = (
    r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
)
TIME_PATTERN = r"\b\d{2}:\d{2}:\d{2}(?:[.:]\d{1,3})?\b"
LEVEL_PATTERN = r"\b(?:ERROR|WARN|INFO|DEBUG)\b"


def _escape(value: str) -> str:
    return re.escape(value.strip())


def _any_words(value: str) -> str:
    words = [
        x.strip()
        for x in re.split(r"[|\n,，]+", value)
        if x.strip()
    ]
    if not words:
        return ""
    return "(?:" + "|".join(_escape(x) for x in words) + ")"


def _number_range(minimum: int, maximum: int) -> str:
    lo, hi = sorted((int(minimum), int(maximum)))
    if hi - lo <= 80:
        return r"(?<!\d)(?:" + "|".join(str(x) for x in range(lo, hi + 1)) + r")(?!\d)"
    # For a wide range keep the expression simple and explain that it is a
    # bounded digit-count approximation rather than enumerating thousands.
    low_digits = len(str(max(0, lo)))
    high_digits = len(str(max(0, hi)))
    if low_digits == high_digits:
        return rf"(?<!\d)\d{{{low_digits}}}(?!\d)"
    return rf"(?<!\d)\d{{{low_digits},{high_digits}}}(?!\d)"


def generate_pattern(mode: str, value1: str = "", value2: str = "") -> str:
    mode = mode or "contains"
    if mode == "contains":
        return _escape(value1)
    if mode == "starts":
        return "^" + _escape(value1)
    if mode == "ends":
        return _escape(value1) + "$"
    if mode == "any":
        return _any_words(value1)
    if mode == "exclude":
        text = _escape(value1)
        return r"^(?!.*" + text + r").*$" if text else ""
    if mode == "number":
        try:
            return _number_range(int(value1 or 0), int(value2 or 0))
        except (TypeError, ValueError):
            return ""
    if mode == "ip":
        return IP_PATTERN
    if mode == "time":
        return TIME_PATTERN
    if mode == "keyvalue":
        return _escape(value1) + r"\s*=\s*" + _escape(value2) if value1 or value2 else ""
    if mode == "level":
        return LEVEL_PATTERN
    if mode == "custom":
        return value1.strip()
    return ""


class RegexBuilderDialog(QDialog):
    insert_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("快速生成正则表达式")
        self.setObjectName("regexBuilderDialog")
        self.resize(900, 640)
        self.setMinimumSize(760, 560)
        self._updating = False

        mode_box = QGroupBox("生成方式")
        mode_box.setObjectName("regexBuilderGroup")
        mode_form = QFormLayout(mode_box)
        self.mode = QComboBox()
        for key, label in MODE_ITEMS:
            self.mode.addItem(label, key)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        mode_form.addRow("模式", self.mode)
        self.mode_hint = QLabel("")
        self.mode_hint.setObjectName("fieldHint")
        self.mode_hint.setWordWrap(True)
        mode_form.addRow("", self.mode_hint)

        self.value1_label = QLabel("文字")
        self.value1 = QLineEdit()
        self.value1.setPlaceholderText("输入普通文字；正则特殊字符会自动转义")
        self.value2_label = QLabel("")
        self.value2 = QLineEdit()
        self.value2.setPlaceholderText("第二个值")
        self.min_label = QLabel("最小值")
        self.min_spin = QSpinBox()
        self.min_spin.setRange(0, 999999)
        self.max_label = QLabel("最大值")
        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 999999)
        self.max_spin.setValue(100)

        value_box = QGroupBox("输入内容")
        value_box.setObjectName("regexBuilderGroup")
        value_form = QFormLayout(value_box)
        value_form.addRow(self.value1_label, self.value1)
        value_form.addRow(self.value2_label, self.value2)
        value_form.addRow(self.min_label, self.min_spin)
        value_form.addRow(self.max_label, self.max_spin)

        self.pattern = QPlainTextEdit()
        self.pattern.setObjectName("regexPattern")
        self.pattern.setPlaceholderText("这里会生成正则；也可以直接修改")
        self.pattern.setMaximumHeight(90)
        self.pattern.textChanged.connect(self._pattern_edited)

        self.sample = QTextEdit()
        self.sample.setObjectName("regexSample")
        self.sample.setPlaceholderText("粘贴一段日志，实时检查匹配情况")
        self.sample.setPlainText(
            "2026-12-03 22:40:01 INFO  : [100][2000] Main ready\n"
            "2026-12-03 22:40:02 ERROR : [101][2001] connect failed\n"
            "2026-12-03 22:40:03 WARN  : [102][2002] 192.0.2.10 timeout"
        )
        self.sample.textChanged.connect(self._validate)

        self.match_info = QLabel("等待生成表达式")
        self.match_info.setObjectName("fieldHint")
        self.match_info.setWordWrap(True)
        self.error = QLabel("")
        self.error.setObjectName("regexError")
        self.error.setWordWrap(True)

        cheat = QLabel(
            r"入门提示：\d 数字　\w 字母/数字/下划线　.* 任意字符　"
            r"| 或者　( ) 分组　[ ] 字符集合　^ 行首　$ 行尾"
        )
        cheat.setObjectName("regexCheat")
        cheat.setWordWrap(True)

        token_row = QHBoxLayout()
        token_row.addWidget(QLabel("常用符号"))
        for token in (r"\d", r"\w", r"\s", r".*", "()", "[]", "|", "^", "$"):
            btn = QPushButton(token)
            btn.setFixedWidth(44)
            btn.clicked.connect(lambda _checked=False, t=token: self._insert_token(t))
            token_row.addWidget(btn)
        token_row.addStretch(1)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        rl.addWidget(QLabel("正则表达式（可修改）"))
        rl.addWidget(self.pattern)
        rl.addWidget(self.match_info)
        rl.addWidget(self.error)
        rl.addWidget(QLabel("示例日志与匹配预览"))
        rl.addWidget(self.sample, 1)
        rl.addWidget(cheat)
        rl.addLayout(token_row)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        ll.addWidget(mode_box)
        ll.addWidget(value_box)
        ll.addStretch(1)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(left, 0)
        body.addWidget(right, 1)

        self.insert_btn = QPushButton("插入到过滤框")
        self.copy_btn = QPushButton("复制")
        self.regen_btn = QPushButton("重新生成")
        self.close_btn = QPushButton("关闭")
        self.insert_btn.setEnabled(False)
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(self.regen_btn)
        btn_row.addWidget(self.copy_btn)
        btn_row.addWidget(self.insert_btn)
        btn_row.addWidget(self.close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addLayout(body, 1)
        lay.addLayout(btn_row)

        self.regen_btn.clicked.connect(self._regenerate)
        self.copy_btn.clicked.connect(self._copy)
        self.insert_btn.clicked.connect(self._insert)
        self.close_btn.clicked.connect(self.reject)
        self.value1.textChanged.connect(self._regenerate)
        self.value2.textChanged.connect(self._regenerate)
        self.min_spin.valueChanged.connect(self._regenerate)
        self.max_spin.valueChanged.connect(self._regenerate)
        self._mode_changed()

    def _mode_changed(self, _idx=None):
        mode = self.mode.currentData() or "contains"
        self.value2.show()
        self.value2_label.show()
        self.min_spin.hide()
        self.min_label.hide()
        self.max_spin.hide()
        self.max_label.hide()
        hints = {
            "contains": "匹配包含指定普通文字的日志行。",
            "starts": "匹配从指定文字开始的行。",
            "ends": "匹配以指定文字结束的行。",
            "any": "多个关键词任意一个出现即可；用 |、逗号或换行分隔。",
            "exclude": "匹配不包含指定文字的行。",
            "number": "生成数字范围匹配；范围很大时使用位数近似。",
            "ip": "匹配常见 IPv4 地址。",
            "time": "匹配 HH:MM:SS 或带毫秒的时间。",
            "keyvalue": "生成 key = value 形式的匹配；敏感字符会自动转义。",
            "level": "匹配 ERROR / WARN / INFO / DEBUG。",
            "custom": "直接编辑正则表达式；适合已经入门的用户。",
        }
        self.mode_hint.setText(hints.get(mode, ""))
        if mode in ("contains", "starts", "ends", "any", "exclude"):
            self.value1_label.setText("文字")
            self.value1.setPlaceholderText("输入普通文字；特殊字符会自动转义")
        elif mode == "keyvalue":
            self.value1_label.setText("键")
            self.value1.setPlaceholderText("例如 level")
            self.value2_label.setText("值")
            self.value2.setPlaceholderText("例如 ERROR")
        elif mode == "custom":
            self.value1_label.setText("正则")
            self.value1.setPlaceholderText(r"例如 \bERROR\b")
        else:
            self.value1_label.setText("文字")
        if mode in ("ip", "time", "level"):
            self.value1.hide()
            self.value1_label.hide()
            self.value2.hide()
            self.value2_label.hide()
        elif mode == "number":
            self.value1.hide()
            self.value1_label.hide()
            self.value2.hide()
            self.value2_label.hide()
            self.min_spin.show()
            self.min_label.show()
            self.max_spin.show()
            self.max_label.show()
        elif mode != "keyvalue":
            self.value2.hide()
            self.value2_label.hide()
        self._regenerate()

    def _regenerate(self, *_):
        if self._updating:
            return
        mode = self.mode.currentData() or "contains"
        if mode == "number":
            raw = generate_pattern(mode, str(self.min_spin.value()), str(self.max_spin.value()))
        else:
            raw = generate_pattern(mode, self.value1.text(), self.value2.text())
        self._updating = True
        self.pattern.setPlainText(raw)
        self._updating = False
        self._validate()

    def _pattern_edited(self):
        if not self._updating:
            self._validate()

    def _insert_token(self, token):
        cursor = self.pattern.textCursor()
        cursor.insertText(token)
        self.pattern.setTextCursor(cursor)

    def _validate(self):
        pattern = self.pattern.toPlainText().strip()
        self.error.setText("")
        self._clear_highlight()
        if not pattern:
            self.insert_btn.setEnabled(False)
            self.match_info.setText("等待生成表达式")
            return
        try:
            rx = re.compile(pattern)
        except re.error as exc:
            self.insert_btn.setEnabled(False)
            self.match_info.setText("表达式无效")
            self.error.setText(f"正则错误：{exc}")
            return
        sample = self.sample.toPlainText()
        matches = list(rx.finditer(sample))
        self.insert_btn.setEnabled(True)
        self.match_info.setText(f"示例中匹配 {len(matches)} 处。")
        self._highlight(matches)

    def _clear_highlight(self):
        self.sample.setExtraSelections([])

    def _highlight(self, matches):
        selections = []
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#4c9aff"))
        fmt.setForeground(QColor("#ffffff"))
        for m in matches[:500]:
            sel = QTextEdit.ExtraSelection()
            cursor = self.sample.textCursor()
            cursor.setPosition(m.start())
            cursor.setPosition(m.end(), QTextCursor.KeepAnchor)
            sel.cursor = cursor
            sel.format = fmt
            selections.append(sel)
        self.sample.setExtraSelections(selections)

    def _insert(self):
        pattern = self.pattern.toPlainText().strip()
        if not pattern:
            return
        try:
            re.compile(pattern)
        except re.error:
            return
        self.insert_requested.emit(pattern)
        self.accept()

    def _copy(self):
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.pattern.toPlainText())
