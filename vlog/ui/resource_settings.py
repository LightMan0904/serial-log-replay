"""Keyword/alias settings for generic CPU and memory resource parsing."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..resource_metrics import (
    CPU_ALIASES_DEFAULT,
    MEM_ALIASES_DEFAULT,
    ResourceConfig,
    resource_config_path,
    save_resource_config,
)

CPU_FIELDS = [
    ("user", "用户态 USER"),
    ("sys", "系统态 SYS"),
    ("wait", "等待 WAIT"),
    ("idle", "空闲 IDLE"),
    ("sirq", "软中断 SIRQ"),
    ("softirq", "软中断 SOFTIRQ"),
    ("irq", "硬中断 IRQ"),
    ("nice", "NICE"),
    ("steal", "STEAL"),
]
MEM_FIELDS = [
    ("total", "总量 TOTAL"),
    ("free", "空闲 FREE"),
    ("available", "可用 AVAILABLE"),
    ("buffers", "BUFFERS"),
    ("cache", "CACHE"),
    ("used", "已用 USED"),
]


def _split_aliases(text: str) -> list[str]:
    raw = text.replace("，", ",").split(",")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        value = item.strip()
        if value and value.lower() not in seen:
            seen.add(value.lower())
            out.append(value)
    return out


class ResourceSettingsDialog(QDialog):
    def __init__(self, config: ResourceConfig, path: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("资源解析设置")
        self.setObjectName("resourceSettingsDialog")
        self.resize(760, 620)
        self._path = path or resource_config_path()
        self._config = config
        self.cpu_fields: dict[str, QLineEdit] = {}
        self.mem_fields: dict[str, QLineEdit] = {}

        title = QLabel("自定义 CPU / 内存资源关键词")
        title.setObjectName("sectionTitle")
        hint = QLabel(
            "每行填写逗号分隔的别名，大小写、空格和下划线会自动归一化；"
            "修改后立即重新分析当前日志。"
        )
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)

        tabs = QTabWidget()
        tabs.addTab(self._make_cpu_tab(), "CPU")
        tabs.addTab(self._make_mem_tab(), "内存")
        tabs.addTab(self._make_extra_tab(), "其他")

        path_label = QLabel(f"配置文件：{self._path}")
        path_label.setObjectName("fieldHint")
        path_label.setWordWrap(True)
        restore = QPushButton("恢复默认")
        cancel = QPushButton("取消")
        save = QPushButton("保存并重新分析")
        save.setDefault(True)
        restore.clicked.connect(self._restore_defaults)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._save)
        buttons = QHBoxLayout()
        buttons.addWidget(restore)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(hint)
        lay.addWidget(tabs, 1)
        lay.addWidget(path_label)
        lay.addLayout(buttons)
        self._load_config(config)

    def _make_scroll(self, body: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(body)
        return area

    def _make_cpu_tab(self) -> QWidget:
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(8, 8, 8, 8)
        for key, label in CPU_FIELDS:
            edit = QLineEdit()
            edit.setPlaceholderText("例如 USER, USR, 用户")
            self.cpu_fields[key] = edit
            form.addRow(f"{label} 别名", edit)
        self.cpu_direct = QLineEdit()
        self.cpu_direct.setPlaceholderText("例如 CPU, CPU_USAGE, CPU使用率")
        form.addRow("CPU 使用率直接关键词", self.cpu_direct)
        return self._make_scroll(body)

    def _make_mem_tab(self) -> QWidget:
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(8, 8, 8, 8)
        for key, label in MEM_FIELDS:
            edit = QLineEdit()
            edit.setPlaceholderText("例如 FREE, MEMFREE, 空闲内存")
            self.mem_fields[key] = edit
            form.addRow(f"{label} 别名", edit)
        self.mem_direct = QLineEdit()
        self.mem_direct.setPlaceholderText("例如 MEM, MEMORY, 内存使用率")
        form.addRow("内存使用率直接关键词", self.mem_direct)
        return self._make_scroll(body)

    def _make_extra_tab(self) -> QWidget:
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(8, 8, 8, 8)
        self.extra_anchors = QLineEdit()
        self.extra_anchors.setPlaceholderText("例如 cpu:, mem:, 内存")
        form.addRow("额外候选行关键词", self.extra_anchors)
        note = QLabel(
            "用于增加资源候选行扫描范围。字段别名通常会自动加入候选关键词，"
            "只有特殊行首标记才需要放在这里。"
        )
        note.setObjectName("fieldHint")
        note.setWordWrap(True)
        form.addRow("", note)
        return self._make_scroll(body)

    def _load_config(self, config: ResourceConfig):
        self._config = config
        for key, edit in self.cpu_fields.items():
            edit.setText(", ".join(config.cpu_aliases.get(key, [])))
        for key, edit in self.mem_fields.items():
            edit.setText(", ".join(config.mem_aliases.get(key, [])))
        self.cpu_direct.setText(", ".join(config.cpu_direct_aliases))
        self.mem_direct.setText(", ".join(config.memory_direct_aliases))
        self.extra_anchors.setText(", ".join(config.extra_anchors))

    def _restore_defaults(self):
        self._load_config(ResourceConfig())

    def build_config(self) -> ResourceConfig:
        cfg = ResourceConfig()
        cfg.cpu_aliases = {
            key: _split_aliases(edit.text()) for key, edit in self.cpu_fields.items()
        }
        cfg.mem_aliases = {
            key: _split_aliases(edit.text()) for key, edit in self.mem_fields.items()
        }
        cfg.cpu_direct_aliases = _split_aliases(self.cpu_direct.text())
        cfg.memory_direct_aliases = _split_aliases(self.mem_direct.text())
        cfg.extra_anchors = _split_aliases(self.extra_anchors.text())
        return cfg

    def save(self) -> bool:
        cfg = self.build_config()
        try:
            save_resource_config(cfg, self._path)
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", f"无法写入资源配置：\n{exc}")
            return False
        self._config = cfg
        return True

    def _save(self):
        if self.save():
            self.accept()
