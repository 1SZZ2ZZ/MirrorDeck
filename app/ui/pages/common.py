"""页面通用构件：卡片外壳、说明文字、键值行、页面标题。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import icons
from ..theme import TEXT, TEXT2, TEXT3, mono_font


def mono(text: str = "", size: int = 12, color: str = TEXT2) -> QLabel:
    lb = QLabel(text)
    lb.setFont(mono_font(size))
    lb.setStyleSheet(f"color: {color};")
    return lb


def mute(text: str = "", size: int = 12, color: str = TEXT3) -> QLabel:
    lb = QLabel(text)
    lb.setStyleSheet(f"color: {color}; font-size: {size}px;")
    lb.setWordWrap(True)
    return lb


def body(text: str = "", size: int = 13, color: str = TEXT) -> QLabel:
    lb = QLabel(text)
    lb.setStyleSheet(f"color: {color}; font-size: {size}px;")
    lb.setWordWrap(True)
    return lb


def h3(text: str) -> QLabel:
    lb = QLabel(text)
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(13)
    f.setWeight(QFont.DemiBold)
    lb.setFont(f)
    lb.setStyleSheet(f"color: {TEXT};")
    return lb


def icon_label(name: str, size: int = 16, color: str = TEXT3) -> QLabel:
    lb = QLabel()
    lb.setPixmap(icons.pixmap(name, size, color))
    lb.setFixedSize(size + 4, size + 4)
    lb.setAlignment(Qt.AlignCenter)
    return lb


def card(title: str | None = None, right: QWidget | None = None, padding=(14, 12, 14, 12), spacing: int = 10):
    frame = QFrame()
    frame.setObjectName("Card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(*padding)
    lay.setSpacing(spacing)
    head = QHBoxLayout()
    head.setSpacing(6)
    if title:
        head.addWidget(h3(title))
    head.addStretch(1)
    if right is not None:
        head.addWidget(right)
    if title or right is not None:
        lay.addLayout(head)
    return frame, lay, head


def kv_row(label: str, value_widget: QWidget, gap: int = 8) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(gap)
    lb = QLabel(label)
    lb.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
    lb.setFixedWidth(64)
    row.addWidget(lb)
    row.addWidget(value_widget, 1)
    return row


def page_header(title: str, desc: str, right: QWidget | None = None) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(12)
    box = QVBoxLayout()
    box.setSpacing(3)
    t = QLabel(title)
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(17)
    f.setWeight(QFont.DemiBold)
    t.setFont(f)
    box.addWidget(t)
    d = QLabel(desc)
    d.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
    box.addWidget(d)
    lay.addLayout(box, 1)
    if right is not None:
        lay.addWidget(right, 0, Qt.AlignVCenter)
    return w
