"""无线配对页：二维码、配对码、备选方案与连接日志。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.pairing import lan_ip
from ...core import logbook
from ...settings import CFG
from .. import icons
from ..qr import qr_pixmap
from ..theme import ACCENT, BORDER, OK, TEXT, TEXT2, TEXT3, WARN, mono_font
from ..widgets import Chip, HLine, IconButton, StatusDot
from .common import body, card, h3, icon_label, mono, mute


class StepItem(QWidget):
    def __init__(self, index: int, title: str, desc: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        num = QLabel(str(index))
        num.setFixedSize(22, 22)
        num.setAlignment(Qt.AlignCenter)
        num.setStyleSheet(
            f"background: #222A34; color: {ACCENT}; border-radius: 11px;"
            " font-size: 11px; font-weight: 600;"
        )
        lay.addWidget(num, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(body(title, 13))
        box.addWidget(mute(desc, 12))
        lay.addLayout(box, 1)


class PairPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._left = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        # ------------------------------------------------------- 左：扫码卡
        left, ll, _ = card(padding=(18, 16, 18, 16), spacing=12)
        left.setFixedWidth(346)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(icon_label("qr", 16, TEXT2))
        head.addWidget(h3("扫码连接"))
        head.addStretch(1)
        self.state_chip = Chip("等待扫码", "plain")
        head.addWidget(self.state_chip)
        ll.addLayout(head)

        qr_wrap = QFrame()
        qr_wrap.setStyleSheet("background: #FFFFFF; border-radius: 10px;")
        ql = QVBoxLayout(qr_wrap)
        ql.setContentsMargins(12, 12, 12, 12)
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(216, 216)
        self.qr_label.setAlignment(Qt.AlignCenter)
        ql.addWidget(self.qr_label)
        ll.addWidget(qr_wrap, 0, Qt.AlignHCenter)

        self.qr_state = QLabel("二维码 2 分钟内有效，过期自动刷新")
        self.qr_state.setAlignment(Qt.AlignCenter)
        self.qr_state.setWordWrap(True)
        self.qr_state.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        ll.addWidget(self.qr_state)

        code_row = QHBoxLayout()
        code_row.setSpacing(8)
        cap = QLabel("配对码")
        cap.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        code_row.addWidget(cap)
        self.code_label = QLabel("------")
        f = QFont("Cascadia Mono")
        f.setPixelSize(20)
        f.setWeight(QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        self.code_label.setFont(f)
        self.code_label.setStyleSheet(f"color: {TEXT};")
        code_row.addWidget(self.code_label)
        self.code_new_btn = QPushButton()
        self.code_new_btn.setIcon(icons.icon("refresh", 13, TEXT3))
        self.code_new_btn.setFixedSize(22, 22)
        self.code_new_btn.setObjectName("Ghost")
        self.code_new_btn.setCursor(Qt.PointingHandCursor)
        self.code_new_btn.setToolTip("换一个配对码")
        self.code_new_btn.clicked.connect(self._rotate_code)
        code_row.addWidget(self.code_new_btn)
        code_row.addStretch(1)
        ll.addLayout(code_row)

        ll.addWidget(
            mute("手机端也可以不扫码：点「输入配对码」，敲上面这 6 位数字即可找到这台电脑。", 12)
        )

        ll.addWidget(HLine())

        addr_row = QHBoxLayout()
        addr_row.setSpacing(8)
        addr_cap = QLabel("本机地址")
        addr_cap.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        addr_row.addWidget(addr_cap)
        self.addr_label = mono("—", 12, TEXT)
        addr_row.addWidget(self.addr_label)
        addr_row.addStretch(1)
        cp = QPushButton()
        cp.setIcon(icons.icon("copy", 13, TEXT3))
        cp.setFixedSize(22, 22)
        cp.setToolTip("复制地址")
        cp.setCursor(Qt.PointingHandCursor)
        cp.setObjectName("Ghost")
        cp.clicked.connect(self._copy_addr)
        addr_row.addWidget(cp)
        ll.addLayout(addr_row)

        self.refresh_btn = QPushButton("刷新二维码")
        self.refresh_btn.setIcon(icons.icon("refresh", 13, TEXT2))
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setFixedHeight(32)
        self.refresh_btn.clicked.connect(self.regenerate)
        ll.addWidget(self.refresh_btn)

        ll.addWidget(
            mute(
                "二维码只在本次会话有效，手机连上后自动失效，画面与声音全部走局域网直连，"
                "不经过任何中转服务器。",
                11,
            )
        )
        ll.addStretch(1)
        root.addWidget(left, 0)

        # ------------------------------------------------------- 右：步骤与备选
        right = QVBoxLayout()
        right.setSpacing(12)

        step_card, sl, _ = card("三步完成无线投屏", Chip("局域网直连", "info"))
        for i, (t, d) in enumerate(
            (
                (
                    "在手机上打开「MirrorDeck」App",
                    "Android 端安装包见项目 android 目录，或直接用系统扫描。",
                ),
                (
                    "扫描左侧二维码",
                    "电脑与手机需在同一个 Wi-Fi 下，扫码后手机自动填写地址与配对码。",
                ),
                (
                    "在手机弹窗点「开始投屏」",
                    "系统会弹出录屏授权，允许后电脑端即刻出现画面，音频同步过来。",
                ),
            ),
            start=1,
        ):
            sl.addWidget(StepItem(i, t, d))
        right.addWidget(step_card)

        usb_card, ul, _ = card("已有数据线？一次配对即可无线", Chip("推荐", "ok"))
        ul.addWidget(
            mute(
                "先用 USB 连上电脑，点下面的按钮，工具会自动打开手机的无线调试端口，"
                "把地址记进已配对历史。之后拔掉数据线，也能点一下就连接回来。",
                12,
            )
        )
        self.usb_btn = QPushButton("用 USB 开启无线投屏")
        self.usb_btn.setCursor(Qt.PointingHandCursor)
        self.usb_btn.setFixedHeight(32)
        self.usb_btn.clicked.connect(self.app.enable_wireless_via_usb)
        ul.addWidget(self.usb_btn, 0, Qt.AlignLeft)
        right.addWidget(usb_card)

        disc_card, dcl, _ = card("局域网发现", Chip("自动广播", "info"))
        drow = QHBoxLayout()
        drow.setSpacing(8)
        self.radio_dot = StatusDot(OK, self, size=8)
        drow.addWidget(self.radio_dot)
        self.radio_state = QLabel("正在广播")
        self.radio_state.setStyleSheet(f"color: {TEXT2};")
        drow.addWidget(self.radio_state)
        drow.addStretch(1)
        dcl.addLayout(drow)
        self.radio_name = mono("—", 11, TEXT3)
        dcl.addWidget(self.radio_name)
        self.disc_switch = QCheckBox("允许附近的手机点一下就连接")
        self.disc_switch.setCursor(Qt.PointingHandCursor)
        self.disc_switch.setChecked(bool(self.app.server.discoverable))
        self.disc_switch.toggled.connect(self._toggle_discoverable)
        dcl.addWidget(self.disc_switch)
        dcl.addWidget(
            mute(
                "手机打开「MirrorDeck」→ 首页 → 「附近的电脑」，列表里会出现这台电脑，"
                "点它一下弹出确认，再点开始投屏即可，不用输配对码。同一 Wi-Fi 下有几台电脑就列几条，"
                "互不干扰。",
                12,
            )
        )
        right.addWidget(disc_card)

        log_card, cl, _ = card("连接日志")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono_font(11))
        self.log_view.setStyleSheet(
            f"QPlainTextEdit {{ background: #0F1317; border: 1px solid {BORDER}; border-radius: 7px;"
            f" padding: 7px 9px; color: {TEXT3}; }}"
        )
        self.log_view.setMinimumHeight(120)
        cl.addWidget(self.log_view, 1)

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
        cl.addLayout(lrow)
        right.addWidget(log_card, 1)

        root.addLayout(right, 1)

        self.app.server.client_connected.connect(self._on_connected)
        self.app.server.client_disconnected.connect(self._on_disconnected)
        self.app.server.log.connect(self.append_log)
        self.reload()

    # ------------------------------------------------------------- actions
    def _toggle_discoverable(self, on: bool) -> None:
        self.app.server.discoverable = bool(on)
        self.append_log(
            "局域网发现：已允许附近手机一键连接" if on else "局域网发现：已关闭一键连接，手机需输配对码"
        )
        self._refresh_radio()

    def _refresh_radio(self) -> None:
        srv = self.app.server
        up = bool(srv._running and srv._udp)
        self.radio_dot.set_color(OK if up else WARN, pulse=up)
        self.radio_state.setText(
            "正在广播 · 每 3 秒一次 · UDP 8789" if up else "未广播 · 配对服务没起来"
        )
        self.radio_name.setText(f"{srv.display_name} · {lan_ip()}:{srv.port} · id {srv.device_id}")

    def _copy_log(self) -> None:
        text = self.log_view.toPlainText().strip() or logbook.read_tail()
        QGuiApplication.clipboard().setText(text)
        self.app.toast("连接日志已复制")

    def _open_log(self) -> None:
        try:
            os.startfile(logbook.path_str())  # noqa: S606  (Windows 上直接用默认程序打开)
        except Exception:
            self.app.toast("日志位置：" + logbook.path_str())

    def reload(self) -> None:
        self.addr_label.setText(f"{lan_ip()}:{CFG.server_port}")
        self.regenerate(keep_connected=True)
        self._refresh_radio()

    def regenerate(self, keep_connected: bool = False) -> None:
        if not self.app.server._running:
            ok, err = self.app.server.start(CFG.server_port)
            if not ok:
                self.qr_state.setText(err)
                self.state_chip.setText("端口占用")
                self.state_chip.set_tone("err")
                return
        if not keep_connected:
            self.app.server.rotate_token()
        self.code_label.setText(_pretty_code(self.app.server.code))
        pm = qr_pixmap(self.app.server.qr_payload(), 216)
        self.qr_label.setPixmap(pm)
        self._left = 120
        self._timer.start()
        self._set_qr_dim(False)
        if not self.app.server.is_connected():
            self.state_chip.setText("等待扫码")
            self.state_chip.set_tone("plain")
            self.qr_state.setText("二维码 2 分钟内有效，过期自动刷新")

    def _tick(self) -> None:
        self._left -= 1
        if self._left <= 0:
            self._timer.stop()
            # 过期就真的作废旧码，界面上那张变灰的二维码确实不能再用了
            self.app.server.rotate_token()
            self.code_label.setText(_pretty_code(self.app.server.code))
            self._set_qr_dim(True)
            self.qr_state.setText("二维码已过期，点上方按钮刷新")
            self.state_chip.setText("已过期")
            self.state_chip.set_tone("warn")
        else:
            if not self.app.server.is_connected():
                self.qr_state.setText(f"二维码 {self._left // 60:02d}:{self._left % 60:02d} 内有效")

    def _set_qr_dim(self, dim: bool) -> None:
        if dim:
            fx = QGraphicsOpacityEffect(self.qr_label)
            fx.setOpacity(0.22)
            self.qr_label.setGraphicsEffect(fx)
        else:
            self.qr_label.setGraphicsEffect(None)

    def _rotate_code(self) -> None:
        if not self.app.server._running:
            ok, err = self.app.server.start(CFG.server_port)
            if not ok:
                self.app.toast(err, "err")
                return
        self.app.server.rotate_token(new_code=True)
        self.code_label.setText(_pretty_code(self.app.server.code))
        self.app.toast("已换一个新配对码", "ok")

    def _copy_addr(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(f"{lan_ip()}:{CFG.server_port}")
        self.app.toast("地址已复制", "ok")

    def _on_connected(self, info) -> None:
        self._timer.stop()
        self._set_qr_dim(True)
        self.state_chip.setText("已连接")
        self.state_chip.set_tone("ok")
        self.qr_state.setText(f"{info.name} 已扫码连接")
        self.append_log(f"已连接 {info.name} · {info.address} · {info.width}×{info.height}")

    def _on_disconnected(self) -> None:
        self.state_chip.setText("已断开")
        self.state_chip.set_tone("plain")
        self._set_qr_dim(False)
        # 不能在这里换码：手机端断线后会自动拿同一个码重连，
        # 一换码它就变成"配对码已过期"（这个坑真机上踩过）。
        if not self.app.server.is_connected():
            self.qr_state.setText("已断开，可以重新扫码；二维码仍然有效")
            if self._left <= 0:
                self._left = 120
                self._timer.start()

    def append_log(self, line: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"{ts}  {line}")
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())


def _pretty_code(code: str) -> str:
    code = str(code)
    if len(code) == 6:
        return f"{code[:3]} {code[3:]}"
    return code
