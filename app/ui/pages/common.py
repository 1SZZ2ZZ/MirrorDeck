"""页面通用构件：卡片外壳、说明文字、键值行、页面标题。"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import icons
from ..theme import ACCENT, BG, TEXT, TEXT2, TEXT3, mono_font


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
    f.setPixelSize(20)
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


class _Ring(QWidget):
    """参考项目 Spinner：270° 琥珀弧，900ms 转一圈。"""

    def __init__(self, size: int = 24, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._step)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _step(self) -> None:
        self._angle = (self._angle - 12) % 360
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(ACCENT))
        pen.setWidthF(2.4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        p.drawArc(r, int(self._angle * 16), int(-270 * 16))
        p.end()


class LoadingOverlay(QWidget):
    """页面加载时盖住旧内容，避免先闪一帧空白/旧数据。"""

    def __init__(self, parent: QWidget, text: str = "正在加载…", top_inset: int = 0):
        super().__init__(parent)
        self._top_inset = max(0, int(top_inset))
        self.setObjectName("LoadingOverlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#LoadingOverlay {{ background: {BG}; border: none; }}")
        self.setFocusPolicy(Qt.NoFocus)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addStretch(1)
        self._ring = _Ring(24, self)
        lay.addWidget(self._ring, 0, Qt.AlignHCenter)
        lay.addSpacing(10)
        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(f"color: {TEXT3}; font-size: 12px; background: transparent;")
        lay.addWidget(label, 0, Qt.AlignHCenter)
        lay.addStretch(1)

        parent.installEventFilter(self)
        self._shown_at = 0.0
        self._seq = 0
        self._sync_geometry()
        self.hide()

    def _sync_geometry(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        r = parent.rect()
        self.setGeometry(r.x(), r.y() + self._top_inset, r.width(), max(0, r.height() - self._top_inset))

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self._sync_geometry()
        return super().eventFilter(obj, event)

    def show_overlay(self) -> None:
        self._seq += 1
        self._shown_at = time.monotonic()
        self._sync_geometry()
        self.raise_()
        self.show()
        self._ring.start()

    def hide_overlay(self, min_ms: int = 320) -> None:
        """至少显示一小会儿，否则几十毫秒的本地读取会变成一次闪烁。"""
        seq = self._seq
        delay = min_ms - int((time.monotonic() - self._shown_at) * 1000)
        if delay > 0:
            QTimer.singleShot(delay, lambda: self._hide_if(seq))
        else:
            self._hide_if(seq)

    def _hide_if(self, seq: int) -> None:
        if seq != self._seq:
            return
        self._ring.stop()
        self.hide()
