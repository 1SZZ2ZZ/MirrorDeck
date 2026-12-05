"""首页控件：照参考项目 HomePage.qml 的排法自绘。

参考项目里这些块全部是 QML 的 Card / Button / Toggle，这里用 QPainter 重画，
颜色走本软件自己的深色主题，不改配色体系。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, ACCENT_HOVER, ACCENT_SOFT, BORDER, CARD, ELEV, TEXT, TEXT2, TEXT3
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
            f = _font(11, 600)
            p.setFont(f)
            fm = QFontMetrics(f)
            bw = fm.horizontalAdvance(self._lock) + 20
            bh = 22
            pill = QRectF(self.width() - 14 - bw, 12, bw, bh)
            fill = QColor(ACCENT)
            fill.setAlpha(48)
            p.setBrush(fill)
            edge = QColor(ACCENT)
            edge.setAlpha(180)
            p.setPen(QPen(edge, 1))
            p.drawRoundedRect(pill, bh / 2, bh / 2)
            p.setPen(QColor(ACCENT))
            p.drawText(pill, Qt.AlignCenter, self._lock)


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

    SECTIONS = (
        ("投屏与文件", (
            ("cast", "投屏", "USB 数据线，或扫码 / 附近设备连上同一局域网", "USB / 局域网", "neutral"),
            ("send", "发送文件", "连接手机后，走 USB 或无线通道", "连接后", "neutral"),
            ("clipboard", "发送剪贴板", "连接手机，并允许剪贴板同步", "需权限", "warn"),
        )),
        ("手机控制", (
            ("ring", "查找手机", "连接手机，手机未静音", "连接后", "neutral"),
            ("bell", "通知", "手机「通知使用权」允许 MirrorDeck", "需权限", "warn"),
            ("wifi", "勿扰 / Wi-Fi / 蓝牙", "需数据线连接（ADB），部分机型额外授权", "需数据线", "warn"),
            ("globe", "热点", "等待手机端支持，当前版本未接入", "未接入", "off"),
            ("flashlight", "手电筒", "等待手机端支持，当前版本未接入", "未接入", "off"),
        )),
        ("相机与输入", (
            ("camera", "接续相机 / 作为摄像头", "手机 App 打开后，电脑一键切到手机相机页；「手机作为摄像头」目前是电脑窗口预览，系统虚拟摄像头开发中", "需 App 已打开", "neutral"),
            ("keyboard", "在手机上输入", "连接手机；中文输入需安装输入法桥", "需输入法桥", "warn"),
        )),
        ("消息同步", (
            ("chat", "聊天", "连接手机，并允许读取短信", "需权限", "warn"),
        )),
    )

    BADGES = {
        "neutral": (TEXT2, "#1D232C", "#29323E"),
        "warn": (ACCENT, "#2F261A", "#5A4526"),
        "off": ("#5F6876", "#15191F", "#232A33"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("功能指南")
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(680, 700)

        shell = QVBoxLayout(self)
        shell.setContentsMargins(18, 18, 18, 18)
        shell.setSpacing(0)

        card = QFrame()
        card.setObjectName("GuideCard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)
        shell.addWidget(card)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(38)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 170))
        card.setGraphicsEffect(shadow)

        self.setStyleSheet(
            f"""
            QDialog {{ background: transparent; }}
            QFrame#GuideCard {{
                background: {CARD};
                border: 1px solid #2B3542;
                border-radius: 16px;
            }}
            QWidget#GuideHeader, QWidget#GuideFooter {{ background: transparent; }}
            QLabel#GuideTitle {{ color: {TEXT}; font-size: 18px; font-weight: 600; }}
            QLabel#GuideSub {{ color: {TEXT3}; font-size: 11.5px; }}
            QFrame#GuideDivider {{ background: #242C36; border: none; max-height: 1px; }}
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{
                background: transparent; width: 8px; margin: 4px 0 4px 0;
            }}
            QScrollBar::handle:vertical {{
                background: #3A4452; border-radius: 4px; min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{ background: #4A5666; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QLabel#GuideSection {{
                color: {TEXT3}; font-size: 10.5px; font-weight: 600;
                padding: 12px 10px 5px 10px;
            }}
            QFrame#GuideRow {{
                background: transparent;
                border: none;
                border-radius: 9px;
            }}
            QFrame#GuideRow:hover {{ background: #1C222B; }}
            """
        )

        # ---------------------------------------------------------- 标题栏
        header = QWidget()
        header.setObjectName("GuideHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(22, 18, 16, 14)
        hl.setSpacing(12)

        mark = QLabel()
        mark.setFixedSize(38, 38)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            f"background: {ACCENT_SOFT}; border: 1px solid #5A4526; border-radius: 11px;"
        )
        mark.setPixmap(icons.pixmap("sparkle", 18, ACCENT))
        hl.addWidget(mark)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("功能指南")
        title.setObjectName("GuideTitle")
        sub = QLabel("11 项功能的连接条件与权限说明。")
        sub.setObjectName("GuideSub")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        hl.addLayout(title_col, 1)

        close = QPushButton("×")
        close.setFixedSize(30, 30)
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: #7C8797;"
            f" font-size: 20px; padding: 0; }}"
            f"QPushButton:hover {{ background: #232A34; color: {TEXT}; border-radius: 8px; }}"
        )
        close.clicked.connect(self.reject)
        hl.addWidget(close, 0, Qt.AlignTop)
        card_lay.addWidget(header)

        line = QFrame()
        line.setObjectName("GuideDivider")
        line.setFixedHeight(1)
        card_lay.addWidget(line)

        # ---------------------------------------------------------- 列表
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(16, 4, 12, 12)
        body_lay.setSpacing(2)

        for section, rows in self.SECTIONS:
            sec = QLabel(section)
            sec.setObjectName("GuideSection")
            body_lay.addWidget(sec)
            for icon_name, name, need, badge, kind in rows:
                body_lay.addWidget(self._make_row(icon_name, name, need, badge, kind))

        body_lay.addStretch(1)
        scroll.setWidget(body)
        card_lay.addWidget(scroll, 1)

        line2 = QFrame()
        line2.setObjectName("GuideDivider")
        line2.setFixedHeight(1)
        card_lay.addWidget(line2)

        # ---------------------------------------------------------- 底栏
        footer = QWidget()
        footer.setObjectName("GuideFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(22, 12, 18, 15)
        hint = QLabel("滚动查看全部 · Esc 关闭")
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        fl.addWidget(hint)
        fl.addStretch(1)

        ok = QPushButton("知道了")
        ok.setFixedSize(88, 32)
        ok.setCursor(Qt.PointingHandCursor)
        ok.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; border: 1px solid {ACCENT};"
            f" border-radius: 8px; color: #1C1305; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}"
        )
        ok.clicked.connect(self.accept)
        fl.addWidget(ok)
        card_lay.addWidget(footer)

    def _make_row(self, icon_name: str, name: str, need: str, badge: str, kind: str) -> QFrame:
        fg, bg, border = self.BADGES.get(kind, self.BADGES["neutral"])
        row = QFrame()
        row.setObjectName("GuideRow")
        row.setAttribute(Qt.WA_StyledBackground, True)
        row.setFixedHeight(56)
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(12)

        tile = QLabel()
        tile.setFixedSize(32, 32)
        tile.setAlignment(Qt.AlignCenter)
        tile.setStyleSheet(
            f"background: #1D232C; border: 1px solid #2A3340; border-radius: 9px;"
        )
        tile.setPixmap(icons.pixmap(icon_name, 16, fg if kind == "warn" else TEXT2))
        h.addWidget(tile)

        texts = QVBoxLayout()
        texts.setSpacing(1)
        n = QLabel(name)
        n.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 500;")
        d = QLabel(need)
        d.setStyleSheet(f"color: {TEXT2}; font-size: 11.5px;")
        texts.addWidget(n)
        texts.addWidget(d)
        h.addLayout(texts, 1)

        chip = QLabel(badge)
        chip.setFixedHeight(21)
        chip.setStyleSheet(
            f"QLabel {{ background: {bg}; border: 1px solid {border}; border-radius: 10px;"
            f" color: {fg}; font-size: 10px; font-weight: 500; padding: 0 8px; }}"
        )
        h.addWidget(chip)
        return row

    def showEvent(self, event) -> None:
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.window().frameGeometry()
            self.move(geo.center() - self.rect().center())

