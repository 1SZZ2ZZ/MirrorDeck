"""配对弹窗：参考项目首页那颗「+」点出来的二次弹窗。

一层压暗的背景，中间一块 460 宽的圆角卡：标题、二维码、三步、倒计时、
「改用就近配对」、「手机上还没有应用？通过 USB 安装」，最下面一行「取消」。
点背景、按 Esc、点取消都能关掉；连上手机后自己收起来。
"""
from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..paths import VERSION, project_root
from ..settings import CFG
from . import icons
from .pages.wireless import _Spinner, _step_badge
from .qr import qr_pixmap
from .theme import ACCENT, ACCENT_HOVER, ACCENT_SOFT, BORDER, CARD, TEXT, TEXT2, TEXT3, WARN


class _Card(QFrame):
    """卡片自己吃掉鼠标事件，免得点到卡片空白处被当成「点了背景」而关掉。"""

    def mousePressEvent(self, e) -> None:  # noqa: N802
        e.accept()


def _ui_font(px: int, bold: bool = False) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(px)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


class _TonalPill(QAbstractButton):
    """参考项目那颗淡色胶囊：图标 + 文字，圆角整个半高，无描边。"""

    def __init__(self, text: str, icon: str, parent=None):
        super().__init__(parent)
        self._text = text
        self._icon = icon
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(38)
        self.setFont(_ui_font(13, True))

    def sizeHint(self):  # noqa: N802
        w = QFontMetrics(self.font()).horizontalAdvance(self._text)
        return QSize(w + 22 * 2 + 15 + 8, 38)

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4A3A24" if self._hover else ACCENT_SOFT))
        r = QRectF(self.rect())
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        icon = icons.pixmap(self._icon, 15, ACCENT)
        dpr = icon.devicePixelRatio() or 1.0
        iw, ih = icon.width() / dpr, icon.height() / dpr
        tw = QFontMetrics(self.font()).horizontalAdvance(self._text)
        gap = 8
        total = iw + gap + tw
        x = (self.width() - total) / 2
        p.drawPixmap(
            QRectF(x, (self.height() - ih) / 2, iw, ih), icon, QRectF(icon.rect())
        )
        p.setPen(QColor(ACCENT_HOVER))
        p.setFont(self.font())
        p.drawText(
            QRectF(x + iw + gap, 0, tw + 2, self.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            self._text,
        )
        p.end()


class _LinkRow(QAbstractButton):
    """「手机上还没有应用？通过 USB 安装」：小图标 + 灰字，悬停提亮，无背景。"""

    def __init__(self, text: str, icon: str, parent=None):
        super().__init__(parent)
        self._text = text
        self._icon = icon
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(30)
        self.setFont(_ui_font(13))

    def sizeHint(self):  # noqa: N802
        w = QFontMetrics(self.font()).horizontalAdvance(self._text)
        return QSize(w + 15 + 8 + 10, 30)

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        color = QColor("#D2D8E2" if self._hover else "#98A2B0")
        icon = icons.pixmap(self._icon, 15, color.name())
        dpr = icon.devicePixelRatio() or 1.0
        iw, ih = icon.width() / dpr, icon.height() / dpr
        tw = QFontMetrics(self.font()).horizontalAdvance(self._text)
        gap = 8
        total = iw + gap + tw
        x = (self.width() - total) / 2
        p.drawPixmap(
            QRectF(x, (self.height() - ih) / 2, iw, ih), icon, QRectF(icon.rect())
        )
        p.setPen(color)
        p.setFont(self.font())
        p.drawText(
            QRectF(x + iw + gap, 0, tw + 2, self.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            self._text,
        )
        p.end()


class PairSheet(QWidget):
    closed = Signal()

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._left = 120
        self._nearby = False
        self.setFocusPolicy(Qt.StrongFocus)
        esc = QShortcut(QKeySequence(Qt.Key_Escape), self)
        esc.setContext(Qt.WidgetWithChildrenShortcut)
        esc.activated.connect(self.close_sheet)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.card = _Card()
        self.card.setObjectName("PairSheetCard")
        self.card.setFixedWidth(460)
        self.card.setStyleSheet(
            f"QFrame#PairSheetCard {{ background: {CARD}; border: 1px solid {BORDER};"
            " border-radius: 22px; }"
        )
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(60)
        shadow.setOffset(0, 18)
        shadow.setColor(QColor(0, 0, 0, 170))
        self.card.setGraphicsEffect(shadow)

        col = QVBoxLayout(self.card)
        col.setContentsMargins(28, 26, 28, 20)
        col.setSpacing(13)

        # ------------------------------------------------------------ 标题
        self.title = QLabel("用手机扫描")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet(
            f"color: {TEXT}; font-size: 24px; font-weight: 700; background: transparent;"
        )
        col.addWidget(self.title)
        col.addSpacing(4)

        # ------------------------------------------------------------ 二维码
        self.qr_tile = QFrame()
        self.qr_tile.setObjectName("SheetQr")
        self.qr_tile.setFixedSize(208, 208)
        self.qr_tile.setStyleSheet("QFrame#SheetQr { background: #FFFFFF; border-radius: 14px; }")
        ql = QVBoxLayout(self.qr_tile)
        ql.setContentsMargins(6, 6, 6, 6)
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(196, 196)
        self.qr_label.setAlignment(Qt.AlignCenter)
        ql.addWidget(self.qr_label)
        qr_row = QHBoxLayout()
        qr_row.addStretch(1)
        qr_row.addWidget(self.qr_tile)
        qr_row.addStretch(1)
        col.addLayout(qr_row)

        # ------------------------------------------------------------ 三步
        self.steps = QWidget()
        self.steps.setStyleSheet("background: transparent;")
        sl = QHBoxLayout(self.steps)
        sl.setContentsMargins(0, 2, 0, 0)
        sl.setSpacing(12)
        sl.addStretch(1)
        for i, text in enumerate(("安装 MirrorDeck", "点「扫码配对」", "扫描此二维码")):
            g = QHBoxLayout()
            g.setSpacing(6)
            g.addWidget(_step_badge(i + 1), 0, Qt.AlignVCenter)
            lab = QLabel(text)
            lab.setStyleSheet(f"color: {TEXT3}; font-size: 12px; background: transparent;")
            g.addWidget(lab, 0, Qt.AlignVCenter)
            sl.addLayout(g)
        sl.addStretch(1)
        col.addWidget(self.steps)

        # ------------------------------------------------------------ 倒计时
        self.countdown = QLabel("配对码将在 2:00 后刷新 · 仅本局域网内有效")
        self.countdown.setAlignment(Qt.AlignCenter)
        self.countdown.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; background: transparent;")
        col.addWidget(self.countdown)

        # ------------------------------------------------------------ 改用就近配对
        self.near_btn = _TonalPill("改用就近配对", "wifi")
        self.near_btn.clicked.connect(lambda: self._show_near(True))
        r1 = QHBoxLayout()
        r1.addStretch(1)
        r1.addWidget(self.near_btn)
        r1.addStretch(1)
        col.addLayout(r1)

        # ------------------------------------------------------------ USB 安装
        self.install_btn = _LinkRow("手机上还没有应用？通过 USB 安装", "usb")
        self.install_btn.clicked.connect(self._install_help)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        r2.addWidget(self.install_btn)
        r2.addStretch(1)
        col.addLayout(r2)

        # ------------------------------------------------------------ 附近的电脑
        self.near_box = QWidget()
        self.near_box.setStyleSheet("background: transparent;")
        nb = QVBoxLayout(self.near_box)
        nb.setContentsMargins(0, 8, 0, 8)
        nb.setSpacing(14)
        self.near_tip = QLabel(
            "在手机上打开 MirrorDeck，点「附近的电脑」，这台电脑就会出现在列表里。"
        )
        self.near_tip.setAlignment(Qt.AlignCenter)
        self.near_tip.setWordWrap(True)
        self.near_tip.setStyleSheet(f"color: {TEXT3}; font-size: 12.5px; background: transparent;")
        nb.addWidget(self.near_tip)
        self.near_row = QWidget()
        self.near_row.setStyleSheet("background: transparent;")
        nr = QHBoxLayout(self.near_row)
        nr.setContentsMargins(0, 0, 0, 0)
        nr.setSpacing(8)
        nr.addStretch(1)
        self.near_spin = _Spinner(16)
        nr.addWidget(self.near_spin)
        self.near_name = QLabel("正在查找设备…")
        self.near_name.setStyleSheet(f"color: {TEXT3}; font-size: 12px; background: transparent;")
        nr.addWidget(self.near_name)
        nr.addStretch(1)
        nb.addWidget(self.near_row)
        self.back_btn = QPushButton("显示二维码")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFixedHeight(28)
        self.back_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #8C95A3; border: none; font-size: 12px; }"
            "QPushButton:hover { color: #C6CDD8; }"
        )
        self.back_btn.clicked.connect(lambda: self._show_near(False))
        r3 = QHBoxLayout()
        r3.addStretch(1)
        r3.addWidget(self.back_btn)
        r3.addStretch(1)
        nb.addLayout(r3)
        col.addWidget(self.near_box)
        self.near_box.hide()

        # ------------------------------------------------------------ 取消
        col.addSpacing(10)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setFixedHeight(32)
        self.cancel_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {TEXT2}; border: none;"
            " font-size: 13px; }"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.cancel_btn.clicked.connect(self.close_sheet)
        rc = QHBoxLayout()
        rc.addStretch(1)
        rc.addWidget(self.cancel_btn)
        rc.addStretch(1)
        col.addLayout(rc)

        row.addWidget(self.card)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)

        self.app.server.client_connected.connect(self._on_connected)
        self.app.server.client_disconnected.connect(self._on_disconnected)

    # ------------------------------------------------------------------ 开合
    def open_sheet(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self._show_near(False)
        self.regenerate()
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)
        self._fade_in()

    def _fade_in(self) -> None:
        fx = QGraphicsOpacityEffect(self)
        fx.setOpacity(0.0)
        self.setGraphicsEffect(fx)
        steps = 6

        def bump(i: int = 0) -> None:
            if i > steps or not self.isVisible():
                self.setGraphicsEffect(None)
                return
            fx.setOpacity(i / steps)
            QTimer.singleShot(18, lambda: bump(i + 1))

        bump(0)

    def close_sheet(self) -> None:
        self._timer.stop()
        self.near_spin.stop()
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
            parent.setFocus()
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.parentWidget() and ev.type() in (QEvent.Resize, QEvent.Show):
            self.setGeometry(obj.rect())
        return False

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.close_sheet()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self.close_sheet()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(6, 7, 9, 158))
        p.end()

    # ------------------------------------------------------------------ 视图
    def _show_near(self, on: bool) -> None:
        self._nearby = on
        self.title.setText("改用就近配对" if on else "用手机扫描")
        for w in (self.qr_tile, self.steps, self.countdown, self.near_btn, self.install_btn):
            w.setVisible(not on)
        self.near_box.setVisible(on)
        if on:
            self.near_spin.start()
            if not self.app.server._running:
                self.regenerate(keep_connected=True)
            self._refresh_radio()
        else:
            self.near_spin.stop()

    def _refresh_radio(self) -> None:
        srv = self.app.server
        up = bool(srv._running and srv._udp)
        self.near_name.setText("正在查找设备…（这台电脑正在广播）" if up else "配对服务没起来，稍后自动重试")
        self.near_name.setStyleSheet(
            f"color: {TEXT3 if up else WARN}; font-size: 12px; background: transparent;"
        )
        if up:
            self.near_spin.start()
        else:
            self.near_spin.stop()

    # ------------------------------------------------------------------ 二维码
    def regenerate(self, keep_connected: bool = False) -> None:
        if not self.app.server._running:
            ok, err = self.app.server.start(CFG.server_port)
            if not ok:
                self.countdown.setText(err)
                return
        if not keep_connected:
            self.app.server.rotate_token()
        self.qr_label.setPixmap(qr_pixmap(self.app.server.qr_payload(), 196))
        self._left = 120
        self._timer.start()
        self._set_qr_dim(False)
        if not self.app.server.is_connected():
            self.countdown.setText("配对码将在 2:00 后刷新 · 仅本局域网内有效")

    def _tick(self) -> None:
        self._left -= 1
        if self._left <= 0:
            self._timer.stop()
            self.regenerate()
        elif not self.app.server.is_connected():
            self.countdown.setText(
                f"配对码将在 {self._left // 60}:{self._left % 60:02d} 后刷新 · 仅本局域网内有效"
            )

    def _set_qr_dim(self, dim: bool) -> None:
        if dim:
            fx = QGraphicsOpacityEffect(self.qr_label)
            fx.setOpacity(0.22)
            self.qr_label.setGraphicsEffect(fx)
        else:
            self.qr_label.setGraphicsEffect(None)

    def _install_help(self) -> None:
        apk = project_root() / "dist" / f"MirrorDeck-v{VERSION}.apk"
        if apk.exists():
            try:
                os.system(f'explorer /select,"{apk}"')
                self.app.toast("已定位到 APK，拷到手机安装即可", "ok")
                return
            except Exception:
                pass
        self.app.toast(f"手机端安装包：Releases 页下载 MirrorDeck-v{VERSION}.apk", "warn")

    # ------------------------------------------------------------------ 连接
    def _on_connected(self, info) -> None:
        # 手机一连上就把这层收掉，露出首页的设备卡与画面
        self._timer.stop()
        self.close_sheet()

    def _on_disconnected(self) -> None:
        if not self.isVisible():
            return
        self._set_qr_dim(False)
        if not self.app.server.is_connected():
            self.countdown.setText("已断开，可以重新扫码；二维码仍然有效")
            if self._left <= 0:
                self._left = 120
                self._timer.start()
