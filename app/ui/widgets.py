"""通用控件：卡片、导航、开关、分段选择器、状态点、Toast 等。"""
from __future__ import annotations

from typing import Callable, Iterable

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import (
    ACCENT,
    ACCENT_HOVER,
    BORDER,
    BORDER2,
    CARD,
    ELEV,
    ERR,
    HOVER,
    INFO,
    OK,
    TEXT,
    TEXT2,
    TEXT3,
    WARN,
    mono_font,
)


def _lerp(c1: str, c2: str, t: float) -> QColor:
    a, b = QColor(c1), QColor(c2)
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
    )


class HLine(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


class VLine(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VDivider")
        self.setFixedWidth(1)


class Card(QFrame):
    """带内边距的内容卡片。"""

    def __init__(self, parent=None, padding: int = 16, spacing: int = 12):
        super().__init__(parent)
        self.setObjectName("Card")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(padding, padding, padding, padding)
        self._lay.setSpacing(spacing)

    def body(self) -> QVBoxLayout:
        return self._lay

    def add(self, w) -> None:
        self._lay.addWidget(w)


class SectionHeader(QWidget):
    """标题 + 说明 + 右侧操作。"""

    def __init__(self, title: str, desc: str = "", right: QWidget | None = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        t = QLabel(title)
        t.setObjectName("H2")
        box.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("Mute")
            d.setWordWrap(True)
            box.addWidget(d)
        lay.addLayout(box, 1)
        if right is not None:
            lay.addWidget(right, 0, Qt.AlignTop)


class ToggleSwitch(QAbstractButton):
    """iOS 风格开关，带 140ms 滑动动画。"""

    def __init__(self, parent=None, checked: bool = False, accent: str = ACCENT):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self._accent = accent
        self.setFixedSize(38, 21)
        self.setCursor(Qt.PointingHandCursor)
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._on_toggled)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, v: float) -> None:
        self._offset = v
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _on_toggled(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def set_accent(self, color: str) -> None:
        self._accent = color
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        track = _lerp("#2B323C", self._accent, self._offset)
        if not self.isEnabled():
            track = _lerp("#232A33", "#3A3527", self._offset)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        knob_r = (self.height() - 5) / 2
        x = 3 + (self.width() - self.height()) * self._offset
        p.setBrush(QColor("#F4F6F9") if self.isEnabled() else QColor("#8B93A1"))
        p.drawEllipse(QRectF(x, 2.5, knob_r * 2, knob_r * 2))


class NavButton(QAbstractButton):
    """左侧导航：图标 + 文字，选中态带铜金色指示条。"""

    def __init__(self, key: str, label: str, icon_name: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.label = label
        self.icon_name = icon_name
        self.setCheckable(True)
        self.setFixedSize(60, 56)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        self._badge = 0
        self._light = False
        self.setToolTip(label)

    def set_light(self, on: bool) -> None:
        """消息页整页是暖白纸感，导航跟着换成浅色，别留一条黑边。"""
        on = bool(on)
        if on == self._light:
            return
        self._light = on
        self.update()

    def set_badge(self, count: int) -> None:
        """右上角未读数；0 表示不显示。"""
        count = max(0, int(count))
        if count == self._badge:
            return
        self._badge = count
        self.update()

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        on = self.isChecked()
        if on or self._hover:
            p.setPen(Qt.NoPen)
            if self._light:
                p.setBrush(QColor("#EFE0C9") if on else QColor("#F7EFE2"))
            else:
                p.setBrush(QColor("#1E242D") if on else QColor(255, 255, 255, 10))
            p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 9, 9)
        if on:
            p.setBrush(QColor("#D6A04A" if self._light else ACCENT))
            p.drawRoundedRect(QRectF(0, 18, 2.6, 20), 1.3, 1.3)
        if self._light:
            color = "#A9762F" if on else ("#6F6658" if self._hover else "#988D7D")
        else:
            color = ACCENT if on else (TEXT2 if self._hover else TEXT3)
        px = icons.pixmap(self.icon_name, 21, color)
        p.drawPixmap(int((self.width() - 21) / 2), 10, px)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(11)
        f.setWeight(QFont.Medium if on else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor("#5C4A32" if self._light and on else ("#8C8376" if self._light else (TEXT if on else TEXT3))))
        p.drawText(QRectF(0, 34, self.width(), 16), Qt.AlignCenter, self.label)
        if self._badge > 0:
            txt = "9+" if self._badge > 9 else str(self._badge)
            fb = QFont("Microsoft YaHei UI")
            fb.setPixelSize(9)
            fb.setWeight(QFont.DemiBold)
            p.setFont(fb)
            w = max(14.0, float(p.fontMetrics().horizontalAdvance(txt)) + 8.0)
            r = QRectF(self.width() - w - 7, 5, w, 14)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ERR))
            p.drawRoundedRect(r, 7, 7)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(r, Qt.AlignCenter, txt)


class StatusDot(QWidget):
    """连接状态点，带外发光圈。"""

    def __init__(self, color: str = TEXT3, parent=None, size: int = 10, glow: bool = True):
        super().__init__(parent)
        self._color = color
        self._glow = glow
        self.setFixedSize(size + 8, size + 8)
        self._pulse = False
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._t = (self._t + 0.045) % 1.0
        self.update()

    def set_color(self, color: str, pulse: bool = False) -> None:
        self._color = color
        self._pulse = pulse
        if pulse:
            self._timer.start()
        else:
            self._timer.stop()
            self._t = 0.0
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = QColor(self._color)
        cx, cy = self.width() / 2, self.height() / 2
        if self._pulse and self._glow:
            g = QColor(c)
            g.setAlphaF(0.22 * (1 - self._t))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            r = 3.4 + 3.0 * self._t
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        if self._glow:
            g = QColor(c)
            g.setAlphaF(0.18)
            p.setBrush(g)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(cx - 5.2, cy - 5.2, 10.4, 10.4))
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - 3.2, cy - 3.2, 6.4, 6.4))


class Chip(QLabel):
    TONES = {
        "accent": ("#2E2618", ACCENT),
        "ok": ("#16281F", OK),
        "warn": ("#2A2517", WARN),
        "err": ("#2A1A1B", ERR),
        "info": ("#17202E", INFO),
        "plain": ("#1F252E", TEXT2),
    }

    def __init__(self, text: str = "", tone: str = "plain", parent=None):
        super().__init__(text, parent)
        self.set_tone(tone)
        self.setAlignment(Qt.AlignCenter)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(11)
        self.setFont(f)
        self.setFixedHeight(20)

    def set_tone(self, tone: str) -> None:
        bg, fg = self.TONES.get(tone, self.TONES["plain"])
        self.setStyleSheet(
            f"QLabel {{ background: {bg}; color: {fg}; border-radius: 5px;"
            f" padding: 1px 8px; border: 1px solid rgba(255,255,255,0.04); }}"
        )


class Segmented(QFrame):
    """分段选择器，选项可带禁用与悬浮说明。"""

    changed = Signal(object)

    def __init__(self, options: Iterable, current=None, parent=None, min_width: int = 0):
        super().__init__(parent)
        self.setObjectName("SegBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[object, QPushButton] = {}
        self._value = current
        for opt in options:
            value = opt.value if hasattr(opt, "value") else opt
            label = opt.label if hasattr(opt, "label") else str(opt)
            desc = getattr(opt, "desc", "")
            btn = QPushButton(label)
            btn.setObjectName("Seg")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            if min_width:
                btn.setMinimumWidth(min_width)
            if desc:
                btn.setToolTip(desc)
            btn.clicked.connect(lambda _=False, v=value: self.set_value(v, emit=True))
            self._group.addButton(btn)
            self._buttons[value] = btn
            lay.addWidget(btn)
        if current is not None:
            self.set_value(current)
        elif self._buttons:
            first = next(iter(self._buttons))
            self.set_value(first)

    def value(self):
        return self._value

    def set_value(self, value, emit: bool = False) -> None:
        if value not in self._buttons:
            return
        self._buttons[value].setChecked(True)
        changed = value != self._value
        self._value = value
        if emit and changed:
            self.changed.emit(value)

    def set_option_enabled(self, value, enabled: bool, tip: str = "") -> None:
        btn = self._buttons.get(value)
        if btn is None:
            return
        btn.setEnabled(enabled)
        if tip:
            btn.setToolTip(tip)


class IconButton(QPushButton):
    def __init__(self, icon_name: str, tip: str = "", size: int = 30, icon_size: int = 17, parent=None):
        super().__init__(parent)
        self.setIcon(icons.icon(icon_name, icon_size, TEXT2))
        self.setIconSize(QSize(icon_size, icon_size))
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.icon_name = icon_name
        self.icon_size = icon_size
        self.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 7px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.07); }"
            "QPushButton:pressed { background: rgba(255,255,255,0.03); }"
        )

    def set_tint(self, color: str) -> None:
        self.setIcon(icons.icon(self.icon_name, self.icon_size, color))


class StatCell(QWidget):
    def __init__(self, label: str, value: str = "—", parent=None, width: int = 0):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.value = QLabel(value)
        f = QFont("Cascadia Mono")
        f.setPixelSize(14)
        f.setWeight(QFont.Medium)
        self.value.setFont(f)
        self.value.setStyleSheet(f"color: {TEXT};")
        self.caption = QLabel(label)
        self.caption.setObjectName("Mute")
        lay.addWidget(self.value)
        lay.addWidget(self.caption)
        if width:
            self.setFixedWidth(width)

    def set_value(self, text: str, color: str = TEXT) -> None:
        self.value.setText(text)
        self.value.setStyleSheet(f"color: {color};")


class ElidedLabel(QLabel):
    """单行文本，超出宽度自动省略中间部分，悬浮显示全文。"""

    def __init__(self, text: str = "", parent=None, color: str = TEXT2, size: int = 11, mono: bool = True):
        super().__init__(text, parent)
        self._full = text
        self.setToolTip(text)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if mono:
            self.setFont(mono_font(size))
        else:
            f = QFont("Microsoft YaHei UI")
            f.setPixelSize(size)
            self.setFont(f)
        self.setStyleSheet(f"color: {color};")
        self.setMinimumWidth(40)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._refresh()

    def _refresh(self) -> None:
        metrics = self.fontMetrics()
        avail = max(20, self.width() - 2)
        QLabel.setText(self, metrics.elidedText(self._full, Qt.ElideMiddle, avail))


class Toast(QWidget):
    """浮层提示，3 秒后淡出。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._label = QLabel("", self)
        self._label.setStyleSheet(
            f"background: {ELEV}; color: {TEXT}; border: 1px solid {BORDER2};"
            " border-radius: 8px; padding: 9px 16px; font-size: 13px;"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._label)
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(220)

    def show_message(self, text: str, ms: int = 2600, tone: str = "plain") -> None:
        colors = {"ok": OK, "err": ERR, "warn": WARN, "plain": TEXT}
        c = colors.get(tone, TEXT)
        self._label.setStyleSheet(
            f"background: {ELEV}; color: {c}; border: 1px solid {BORDER2};"
            " border-radius: 8px; padding: 9px 16px; font-size: 13px;"
        )
        self._label.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent:
            x = (parent.width() - self.width()) // 2
            y = parent.height() - self.height() - 28
            self.move(max(12, x), max(12, y))
        self._fx.setOpacity(1.0)
        self.show()
        self.raise_()
        self._timer.start(ms)

    def _fade_out(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self._on_faded)
        self._anim.start()

    def _on_faded(self) -> None:
        try:
            self._anim.finished.disconnect(self._on_faded)
        except (RuntimeError, TypeError):
            pass
        self.hide()


class EmptyState(QWidget):
    """空状态：图标圆、主标题、说明、操作按钮。"""

    def __init__(
        self,
        icon_name: str,
        title: str,
        desc: str = "",
        actions: list[tuple[str, Callable]] | None = None,
        parent=None,
        circle: int = 64,
    ):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignCenter)

        holder = QWidget()
        holder.setFixedSize(circle, circle)
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        badge = QLabel(holder)
        badge.setFixedSize(circle, circle)
        badge.setAlignment(Qt.AlignCenter)
        badge.setPixmap(icons.pixmap(icon_name, int(circle * 0.42), TEXT3))
        badge.setStyleSheet("border: 1px solid #262D38; border-radius: %dpx; background: #14181D;" % (circle // 2))
        hl.addWidget(badge)
        lay.addWidget(holder, 0, Qt.AlignHCenter)

        t = QLabel(title)
        t.setObjectName("H2")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t, 0, Qt.AlignHCenter)
        if desc:
            d = QLabel(desc)
            d.setObjectName("Mute")
            d.setAlignment(Qt.AlignCenter)
            d.setWordWrap(True)
            d.setFixedWidth(520)
            need = d.fontMetrics().boundingRect(QRect(0, 0, 520, 2000), Qt.TextWordWrap, desc)
            d.setMinimumHeight(need.height() + 2)
            lay.addWidget(d, 0, Qt.AlignHCenter)
        if actions:
            row = QHBoxLayout()
            row.setSpacing(10)
            row.setContentsMargins(0, 6, 0, 0)
            row.addStretch(1)
            for i, (text, cb) in enumerate(actions):
                b = QPushButton(text)
                if i == 0:
                    b.setObjectName("Primary")
                    b.setStyleSheet(
                        f"QPushButton {{ background: {ACCENT}; border: 1px solid {ACCENT};"
                        " border-radius: 9px; color: #211708; font-size: 12px;"
                        " font-weight: 600; padding: 7px 17px; }"
                        f"QPushButton:hover {{ background: {ACCENT_HOVER};"
                        f" border-color: {ACCENT_HOVER}; }}"
                        "QPushButton:pressed { background: #CE8F45; border-color: #CE8F45; }"
                    )
                else:
                    b.setStyleSheet(
                        "QPushButton { background: transparent; border: 1px solid #2E3845;"
                        " border-radius: 9px; color: #C7D0DC; font-size: 12px;"
                        " padding: 7px 17px; }"
                        "QPushButton:hover { background: #171E27; border-color: #414D5E;"
                        " color: #EEF2F7; }"
                        "QPushButton:pressed { background: #10161D; }"
                    )
                b.setMinimumHeight(30)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(cb)
                row.addWidget(b)
            row.addStretch(1)
            lay.addLayout(row)


def scroll_container() -> tuple[QWidget, QVBoxLayout]:
    """返回可放进 QScrollArea 的内容容器与其布局。"""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(14)
    return w, lay


def set_margins(layout: QLayout, l: int, t: int, r: int, b: int) -> None:
    layout.setContentsMargins(l, t, r, b)


def caption(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("Mute")
    lb.setWordWrap(True)
    return lb


def pen_border(color: str = BORDER, width: float = 1.0) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    return pen


def rounded_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path
