"""首页控件：照参考项目 HomePage.qml 的排法自绘。

参考项目里这些块全部是 QML 的 Card / Button / Toggle，这里用 QPainter 重画，
颜色走本软件自己的深色主题，不改配色体系。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, ACCENT_SOFT, BORDER, CARD, ELEV, TEXT, TEXT2, TEXT3
from .widgets import Chip, ToggleSwitch


def _font(px: float, weight: int = 400) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(int(round(px)))
    f.setWeight(QFont.Weight.DemiBold if weight >= 600 else QFont.Weight.Normal)
    return f


class QuickCard(QAbstractButton):
    """快捷动作卡：图标在左上，文字在左下，和参考项目的 action tile 一样。"""

    def __init__(self, icon_name: str, text: str, parent=None, lock: str = ""):
        super().__init__(parent)
        self.icon_name = icon_name
        self._text = text
        self._lock = lock
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(84)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())
        self.setToolTip(text if not lock else f"{text}（{lock}）")
        self.setFocusPolicy(Qt.NoFocus)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(150, 86)

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor("#2E3846" if self._hover else BORDER), 1))
        p.setBrush(QColor(ELEV if self._hover else CARD))
        p.drawRoundedRect(r, 12, 12)

        col = TEXT if not self._hover else "#FFFFFF"
        pm = icons.pixmap(self.icon_name, 20, ACCENT if self._hover else TEXT2)
        p.drawPixmap(QRectF(16, 14, 20, 20), pm, QRectF(0, 0, pm.width(), pm.height()))

        p.setPen(QColor(col))
        p.setFont(_font(13, 600))
        p.drawText(QRectF(15, self.height() - 34, self.width() - 30, 22),
                   Qt.AlignLeft | Qt.AlignVCenter, self._text)

        if self._lock:
            p.setFont(_font(10))
            p.setPen(QColor(TEXT3))
            p.drawText(QRectF(self.width() - 96, 14, 82, 16),
                       Qt.AlignRight | Qt.AlignVCenter, self._lock)


class ToggleTile(QAbstractButton):
    """手机控制里的小方块：图标 + 名称，选中时琥珀底色。"""

    def __init__(self, icon_name: str, text: str, parent=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self._text = text
        self._on = False
        self._hover = False
        self._locked = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(56, 60)
        self.setCheckable(False)
        self.setFocusPolicy(Qt.NoFocus)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(56, 60)

    def set_on(self, on: bool) -> None:
        if self._on != bool(on):
            self._on = bool(on)
            self.update()

    def is_on(self) -> bool:
        return self._on

    def set_locked(self, locked: bool, tip: str = "") -> None:
        self._locked = locked
        if tip:
            self.setToolTip(tip)
        self.update()

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self._on:
            bg, bd = ACCENT_SOFT, "#4A3B22"
        elif self._hover and not self._locked:
            bg, bd = "#1D2530", "#2E3846"
        else:
            bg, bd = "#141920", "#1F262F"
        p.setPen(QPen(QColor(bd), 1))
        p.setBrush(QColor(bg))
        p.drawRoundedRect(r, 12, 12)

        if self._locked:
            ic, tc = "#4A5462", "#5B6675"
        elif self._on:
            ic, tc = ACCENT, ACCENT
        else:
            ic, tc = TEXT2, TEXT2

        pm = icons.pixmap(self.icon_name, 19, ic)
        p.drawPixmap(QRectF((self.width() - 19) / 2, 11, 19, 19), pm,
                     QRectF(0, 0, pm.width(), pm.height()))
        if self._locked:
            lk = icons.pixmap("lock", 11, "#6B7484")
            p.drawPixmap(QRectF(self.width() - 18, 5, 11, 11), lk,
                         QRectF(0, 0, lk.width(), lk.height()))
        p.setPen(QColor(tc))
        p.setFont(_font(10.5))
        p.drawText(QRectF(2, 36, self.width() - 4, 18), Qt.AlignHCenter | Qt.AlignVCenter, self._text)


class SwitchRow(QWidget):
    """一行开关：图标 + 标题 +（可选）锁 chip + 开关。"""

    def __init__(self, icon_name: str, title: str, checked: bool = False,
                 lock: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon_name, 15, TEXT2 if not lock else "#4A5462"))
        ic.setFixedWidth(18)
        lay.addWidget(ic)

        self.label = QLabel(title)
        self.label.setStyleSheet(
            f"color: {TEXT if not lock else '#5B6675'}; font-size: 12px;"
        )
        lay.addWidget(self.label)
        self.chip = None
        if lock:
            self.chip = Chip(lock, "plain")
            self.chip.setStyleSheet(
                "QLabel { background: #1A1F26; border: 1px solid #262E38; border-radius: 8px;"
                " color: #6B7484; font-size: 10px; padding: 1px 7px; }"
            )
            lay.addWidget(self.chip)
        lay.addStretch(1)

        self.switch = ToggleSwitch(checked=checked)
        self.switch.setEnabled(not bool(lock))
        lay.addWidget(self.switch)
        self.setFixedHeight(32)


class GuideDialog(QDialog):
    """功能指南：讲清每块需要什么，避免点了没反应。"""

    ROWS = (
        ("投屏", "USB 数据线，或扫码/附近的电脑连上同一局域网"),
        ("发送文件", "已连接手机；USB 或无线都行"),
        ("发送剪贴板", "已连接手机，且允许剪贴板同步"),
        ("查找手机", "已连接手机，手机未静音"),
        ("通知", "手机「通知使用权」允许 MirrorDeck"),
        ("勿扰 / Wi-Fi / 蓝牙", "数据线连接（走 ADB），部分机型需要额外权限"),
        ("热点", "需要手机端支持，当前版本未接入"),
        ("手电筒", "需要手机端支持，当前版本未接入"),
        ("接续相机 / 作为摄像头", "已连接手机；手机会在后台采集，电脑上直接出画面"),
        ("在手机上输入", "已连接手机；中文输入需要手机装输入法桥"),
        ("聊天", "已连接手机，并允许读取短信"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("功能指南")
        self.setMinimumWidth(520)
        self.setStyleSheet(
            f"QDialog {{ background: {CARD}; }}"
            f"QLabel {{ color: {TEXT}; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(4)

        title = QLabel("功能指南")
        title.setStyleSheet(f"color: {TEXT}; font-size: 20px; font-weight: 600;")
        lay.addWidget(title)
        sub = QLabel("每项功能需要什么，以及在哪里找到它。")
        sub.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        lay.addWidget(sub)
        lay.addSpacing(10)

        for name, need in self.ROWS:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(12)
            n = QLabel(name)
            n.setFixedWidth(160)
            n.setStyleSheet(f"color: {TEXT}; font-size: 12.5px;")
            rl.addWidget(n)
            d = QLabel(need)
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
            rl.addWidget(d, 1)
            lay.addWidget(row)

        lay.addSpacing(14)
        close = QLabel("知道了")
        close.setAlignment(Qt.AlignCenter)
        close.setFixedHeight(36)
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(
            f"QLabel {{ background: {ACCENT_SOFT}; border-radius: 18px; color: {ACCENT};"
            f" font-size: 12.5px; font-weight: 600; }}"
            f"QLabel:hover {{ background: #4A3A24; }}"
        )
        close.mouseReleaseEvent = lambda _e: self.accept()
        lay.addWidget(close)
