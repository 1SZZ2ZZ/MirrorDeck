"""配对页：按参考项目 PairingPanel 的结构 1:1 排。

一块居中的面板：大标题、216 的二维码、码下三步、刷新倒计时、两颗按钮；
「改用附近的电脑」把面板换成发现视图；连接中显示转圈 + 正在连接谁。
日志仍然留在面板下面，那是我们自己的东西。
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core import logbook
from ...core.pairing import lan_ip
from ...paths import VERSION, project_root
from ...settings import CFG
from .. import icons
from ..qr import qr_pixmap
from ..theme import ACCENT, BORDER, TEXT, TEXT2, TEXT3, WARN, mono_font
from .common import card, mono


class _Spinner(QWidget):
    """参考项目里那颗转圈：一段 100° 的弧，转一圈一秒多点。"""

    def __init__(self, size: int = 18, parent=None):
        super().__init__(parent)
        self._angle = 0
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _step(self) -> None:
        self._angle = (self._angle - 9) % 360
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(TEXT2))
        pen.setWidthF(2.0)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        p.drawArc(r, int(self._angle * 16), int(-100 * 16))
        p.end()


def _step_badge(n: int) -> QLabel:
    lab = QLabel(str(n))
    lab.setFixedSize(20, 20)
    lab.setAlignment(Qt.AlignCenter)
    lab.setStyleSheet(
        "background: #2A313C; color: #A7B0BD; border-radius: 10px;"
        " font-size: 10px; font-weight: 700;"
    )
    return lab


class PairPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._left = 0
        self._nearby = False
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        center = QHBoxLayout()
        center.addStretch(1)
        self.panel = QFrame()
        self.panel.setObjectName("PairPanel")
        self.panel.setFixedWidth(460)
        self.panel.setStyleSheet(
            "QFrame#PairPanel { background: #151A21; border: 1px solid #232B36; border-radius: 16px; }"
        )
        col = QVBoxLayout(self.panel)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(12)

        # ------------------------------------------------------ 标题
        self.title = QLabel("用手机扫一下")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(True)
        self.title.setStyleSheet(
            f"color: {TEXT}; font-size: 24px; font-weight: 600; background: transparent;"
        )
        col.addWidget(self.title)
        col.addSpacing(2)

        # ------------------------------------------------------ 二维码
        self.qr_tile = QFrame()
        self.qr_tile.setObjectName("QrTile")
        self.qr_tile.setFixedSize(216, 216)
        self.qr_tile.setStyleSheet("QFrame#QrTile { background: #FFFFFF; border-radius: 16px; }")
        ql = QVBoxLayout(self.qr_tile)
        ql.setContentsMargins(6, 6, 6, 6)
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(204, 204)
        self.qr_label.setAlignment(Qt.AlignCenter)
        ql.addWidget(self.qr_label)
        self.qr_holder = QHBoxLayout()
        self.qr_holder.addStretch(1)
        self.qr_holder.addWidget(self.qr_tile)
        self.qr_holder.addStretch(1)
        col.addLayout(self.qr_holder)

        # ------------------------------------------------------ 三步
        self.steps = QWidget()
        self.steps.setStyleSheet("background: transparent;")
        sl = QHBoxLayout(self.steps)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(14)
        sl.addStretch(1)
        for i, text in enumerate(("安装 MirrorDeck", "点「扫码配对」", "对准此码")):
            group = QHBoxLayout()
            group.setSpacing(6)
            group.addWidget(_step_badge(i + 1), 0, Qt.AlignVCenter)
            lab = QLabel(text)
            lab.setStyleSheet(f"color: {TEXT3}; font-size: 12px; background: transparent;")
            group.addWidget(lab, 0, Qt.AlignVCenter)
            sl.addLayout(group)
        sl.addStretch(1)
        col.addWidget(self.steps)

        # ------------------------------------------------------ 倒计时
        self.countdown = QLabel("二维码 2:00 后刷新 · 只在本局域网内有效")
        self.countdown.setAlignment(Qt.AlignCenter)
        self.countdown.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; background: transparent;")
        col.addWidget(self.countdown)

        # ------------------------------------------------------ 按钮
        self.near_btn = QPushButton("改用附近的电脑")
        self.near_btn.setCursor(Qt.PointingHandCursor)
        self.near_btn.setFixedHeight(32)
        self.near_btn.setIcon(icons.icon("wifi", 13, ACCENT))
        self.near_btn.setStyleSheet(
            "QPushButton { background: #2B2317; color: #E8B878; border: 1px solid #40321F;"
            " border-radius: 8px; padding: 0 14px; font-size: 12px; }"
            "QPushButton:hover { background: #352A1A; }"
        )
        self.near_btn.clicked.connect(lambda: self._show_near(True))
        row1 = QHBoxLayout()
        row1.addStretch(1)
        row1.addWidget(self.near_btn)
        row1.addStretch(1)
        col.addLayout(row1)
        self.near_row1 = row1
        self.btn_row = row1

        self.install_btn = QPushButton("手机还没装 App？打开安装包")
        self.install_btn.setCursor(Qt.PointingHandCursor)
        self.install_btn.setFixedHeight(28)
        self.install_btn.setIcon(icons.icon("usb", 13, TEXT3))
        self.install_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #8C95A3; border: none;"
            " font-size: 12px; padding: 0 6px; }"
            "QPushButton:hover { color: #C6CDD8; }"
        )
        self.install_btn.clicked.connect(self._install_help)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        row2.addWidget(self.install_btn)
        row2.addStretch(1)
        col.addLayout(row2)
        self.install_row = row2

        # ------------------------------------------------------ 附近的电脑
        self.near_box = QWidget()
        self.near_box.setStyleSheet("background: transparent;")
        nb = QVBoxLayout(self.near_box)
        nb.setContentsMargins(0, 0, 0, 0)
        nb.setSpacing(12)
        tip = QLabel(
            "在手机上打开 MirrorDeck，点「附近的电脑」，这台电脑就会出现在列表里；"
            "要点另一台电脑，就在那台电脑上也打开这一页。"
        )
        tip.setAlignment(Qt.AlignCenter)
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color: {TEXT3}; font-size: 12.5px; background: transparent;")
        nb.addWidget(tip)

        self.near_row = QWidget()
        self.near_row.setStyleSheet("background: transparent;")
        nr = QHBoxLayout(self.near_row)
        nr.setContentsMargins(0, 0, 0, 0)
        nr.setSpacing(8)
        nr.addStretch(1)
        self.near_spin = _Spinner(16)
        self.near_spin.start()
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
        row3 = QHBoxLayout()
        row3.addStretch(1)
        row3.addWidget(self.back_btn)
        row3.addStretch(1)
        nb.addLayout(row3)
        self.near_wrap = QWidget()
        self.near_wrap.setStyleSheet("background: transparent;")
        nw = QVBoxLayout(self.near_wrap)
        nw.setContentsMargins(0, 0, 0, 0)
        nw.addStretch(1)
        nw.addWidget(self.near_box)
        nw.addStretch(1)
        col.addWidget(self.near_wrap, 1)
        self.near_wrap.hide()

        # ------------------------------------------------------ 连接中
        self.working = QWidget()
        self.working.setStyleSheet("background: transparent;")
        wl = QHBoxLayout(self.working)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(10)
        wl.addStretch(1)
        self.work_spin = _Spinner(18)
        wl.addWidget(self.work_spin)
        self.work_text = QLabel("正在连接…")
        self.work_text.setStyleSheet(f"color: {TEXT2}; font-size: 13px;")
        wl.addWidget(self.work_text)
        wl.addStretch(1)
        col.addWidget(self.working)
        self.working.hide()
        col.addStretch(1)

        center.addStretch(1)
        body = QWidget()
        body.setFixedWidth(640)
        self.body_col = QVBoxLayout(body)
        self.body_col.setContentsMargins(0, 0, 0, 0)
        self.body_col.setSpacing(12)
        panel_row = QHBoxLayout()
        panel_row.addStretch(1)
        panel_row.addWidget(self.panel)
        panel_row.addStretch(1)
        self.body_col.addLayout(panel_row)
        center.addWidget(body)
        center.addStretch(1)
        root.addLayout(center, 1)

        # ------------------------------------------------------ 日志
        log_card, ll, _ = card("连接日志", padding=(16, 12, 16, 12), spacing=8)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono_font(11))
        self.log_view.setStyleSheet(
            f"QPlainTextEdit {{ background: #0F1317; border: 1px solid {BORDER}; border-radius: 7px;"
            f" padding: 7px 9px; color: {TEXT3}; }}"
        )
        self.log_view.setMinimumHeight(80)
        ll.addWidget(self.log_view, 1)
        lrow = QHBoxLayout()
        lrow.setSpacing(8)
        self.copy_log_btn = QPushButton("复制日志")
        self.copy_log_btn.setCursor(Qt.PointingHandCursor)
        self.copy_log_btn.clicked.connect(self._copy_log)
        self.open_log_btn = QPushButton("打开日志文件")
        self.open_log_btn.setCursor(Qt.PointingHandCursor)
        self.open_log_btn.clicked.connect(self._open_log)
        lrow.addWidget(self.copy_log_btn)
        lrow.addWidget(self.open_log_btn)
        lrow.addStretch(1)
        self.addr_label = mono("", 11, TEXT3)
        lrow.addWidget(self.addr_label)
        ll.addLayout(lrow)
        self.body_col.addWidget(log_card, 1)

        self.app.server.client_connected.connect(self._on_connected)
        self.app.server.client_disconnected.connect(self._on_disconnected)
        self.app.server.log.connect(self.append_log)
        self.reload()

    # ------------------------------------------------------------- 视图切换
    def _show_near(self, on: bool) -> None:
        self._nearby = on
        self.title.setText("改用附近的电脑" if on else "用手机扫一下")
        for w in (self.qr_tile, self.steps, self.countdown, self.near_btn, self.install_btn):
            w.setVisible(not on)
        self.near_wrap.setVisible(on)
        if on:
            self.near_spin.start()
            if not self.app.server._running:
                self.regenerate(keep_connected=True)
            self._refresh_radio()

    def _refresh_radio(self) -> None:
        srv = self.app.server
        up = bool(srv._running and srv._udp)
        self.near_name.setText(
            "正在查找设备…（这台电脑在广播，等手机来点）" if up else "配对服务没起来，稍后自动重试"
        )
        if up:
            self.near_spin.start()
            self.near_name.setStyleSheet(f"color: {TEXT3}; font-size: 12px; background: transparent;")
        else:
            self.near_spin.stop()
            self.near_name.setStyleSheet(f"color: {WARN}; font-size: 12px; background: transparent;")

    # ------------------------------------------------------------- 日志/地址
    def _copy_log(self) -> None:
        text = self.log_view.toPlainText().strip() or logbook.read_tail()
        QGuiApplication.clipboard().setText(text)
        self.app.toast("连接日志已复制")

    def _open_log(self) -> None:
        try:
            os.startfile(logbook.path_str())  # noqa: S606
        except Exception:
            self.app.toast("日志位置：" + logbook.path_str())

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

    # ------------------------------------------------------------- 二维码
    def reload(self) -> None:
        self.addr_label.setText(f"{lan_ip()}:{CFG.server_port}")
        self.regenerate(keep_connected=True)
        self._refresh_radio()

    def regenerate(self, keep_connected: bool = False) -> None:
        if not self.app.server._running:
            ok, err = self.app.server.start(CFG.server_port)
            if not ok:
                self.countdown.setText(err)
                return
        if not keep_connected:
            self.app.server.rotate_token()
        self.qr_label.setPixmap(qr_pixmap(self.app.server.qr_payload(), 204))
        self._left = 120
        self._timer.start()
        self._set_qr_dim(False)
        if not self.app.server.is_connected():
            self.countdown.setText("二维码 2:00 后刷新 · 只在本局域网内有效")

    def _tick(self) -> None:
        self._left -= 1
        if self._left <= 0:
            # 参考项目没有刷新按钮：到点自己换一张码，界面上不出现"过期"这种死路
            self._timer.stop()
            self.regenerate()
            self.append_log("二维码到期，已自动换新")
        else:
            if not self.app.server.is_connected():
                self.countdown.setText(
                    f"二维码 {self._left // 60}:{self._left % 60:02d} 后刷新 · 只在本局域网内有效"
                )

    def _set_qr_dim(self, dim: bool) -> None:
        if dim:
            fx = QGraphicsOpacityEffect(self.qr_label)
            fx.setOpacity(0.22)
            self.qr_label.setGraphicsEffect(fx)
        else:
            self.qr_label.setGraphicsEffect(None)

    # ------------------------------------------------------------- 连接事件
    def _on_connected(self, info) -> None:
        self._timer.stop()
        self._set_qr_dim(True)
        self.countdown.setText(f"{info.name} 已连接，画面马上出来")
        self.working.show()
        self.work_spin.start()
        self.work_text.setText(f"正在连接 {info.name}…")
        self.append_log(f"已连接 {info.name} · {info.address} · {info.width}×{info.height}")

    def _on_disconnected(self) -> None:
        self.working.hide()
        self.work_spin.stop()
        self._set_qr_dim(False)
        if not self.app.server.is_connected():
            self.countdown.setText("已断开，可以重新扫码；二维码仍然有效")
            if self._left <= 0:
                self._left = 120
                self._timer.start()

    def append_log(self, line: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"{ts}  {line}")
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())
