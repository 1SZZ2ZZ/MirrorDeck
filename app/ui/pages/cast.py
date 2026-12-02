"""投屏主页面：画布 + 控制条 + 右侧检查器。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...constants import hd_summary, label_of, CODECS
from ...settings import CFG
from .. import icons
from ..cinema import CinemaOverlay
from ..theme import ACCENT, BORDER, BORDER2, ERR, OK, TEXT, TEXT2, TEXT3, mono_font
from ..video_canvas import VideoCanvas
from ..widgets import Chip, EmptyState, HLine, IconButton, StatCell, StatusDot, ToggleSwitch


def _mono(text: str = "—", size: int = 12, color: str = TEXT2) -> QLabel:
    lb = QLabel(text)
    lb.setFont(mono_font(size))
    lb.setStyleSheet(f"color: {color};")
    return lb


def _mute(text: str, size: int = 12) -> QLabel:
    lb = QLabel(text)
    lb.setStyleSheet(f"color: {TEXT3}; font-size: {size}px;")
    return lb


_TILE_QSS = """
QPushButton#Tile {
    background: #151B23; border: 1px solid #232C38; border-radius: 9px;
    color: #B9C5D4; font-size: 12px; text-align: left; padding-left: 12px;
}
QPushButton#Tile:hover { background: #1A222B; border-color: #2E3846; color: #E8EFF7; }
QPushButton#Tile:pressed { background: #121820; }
"""

_TILE_ON = """
QPushButton#Tile {{
    background: #1C1A14; border: 1px solid #4A3B22; color: {color};
}}
"""


def _panel_button(text: str, obj: str, cb) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(obj)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(cb)
    return b


class _StagePanel(QWidget):
    """连接成功后盖住画面的状态面板。

    画面其实还在底下照常解码（截图/录制取的是画布），这里只放状态与动作，
    免得电脑屏幕上一直挂着手机画面。
    """

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName("StagePanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            "QWidget#StagePanel { background: #0C1016; border: 1px solid #1C242F;"
            " border-radius: 8px; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(30, 26, 30, 26)
        outer.setSpacing(0)
        outer.setAlignment(Qt.AlignCenter)

        box = QWidget()
        box.setMaximumWidth(660)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.dot = StatusDot(OK, box, size=7)
        self.dot.set_color(OK, pulse=True)
        head.addWidget(self.dot)
        chip = QLabel("已连接")
        chip.setStyleSheet("color: #5FC08C; font-size: 12px; font-weight: 600;")
        head.addWidget(chip)
        head.addStretch(1)
        self.uptime = _mono("00:00", 11, TEXT3)
        head.addWidget(self.uptime)
        lay.addLayout(head)

        lay.addSpacing(18)
        self.title = QLabel("连接已建立")
        self.title.setObjectName("H1")
        self.title.setStyleSheet("font-size: 23px; font-weight: 600; letter-spacing: 0.3px;")
        lay.addWidget(self.title)
        lay.addSpacing(8)
        self.meta = QLabel("")
        self.meta.setStyleSheet(f"color: {TEXT2}; font-size: 12.5px;")
        lay.addWidget(self.meta)
        lay.addSpacing(6)
        self.sub = QLabel("声音、反向控制、剪贴板照常同步；手机画面不在这个窗口显示。")
        self.sub.setObjectName("Mute")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)

        lay.addSpacing(16)
        chips = QHBoxLayout()
        chips.setSpacing(7)
        self.chip_audio = Chip("声音 已转发", "ok")
        self.chip_ctl = Chip("反向控制 已开", "ok")
        self.chip_clip = Chip("剪贴板 同步中", "info")
        for c in (self.chip_audio, self.chip_ctl, self.chip_clip):
            chips.addWidget(c)
        chips.addStretch(1)
        lay.addLayout(chips)

        lay.addSpacing(26)
        stats = QHBoxLayout()
        stats.setSpacing(38)
        self.cell_fps = StatCell("帧率", "—")
        self.cell_rate = StatCell("码率", "—")
        self.cell_batt = StatCell("手机电量", "—")
        for c in (self.cell_fps, self.cell_rate, self.cell_batt):
            stats.addWidget(c)
        stats.addStretch(1)
        lay.addLayout(stats)

        lay.addSpacing(24)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #1B222B;")
        lay.addWidget(line)
        lay.addSpacing(18)

        btns = QHBoxLayout()
        btns.setSpacing(9)
        self.btn_shot = _panel_button("截图", "Ghost", lambda: page.app.snapshot())
        self.btn_rec = _panel_button("开始录制", "Ghost", lambda: page.app.toggle_record())
        self.btn_off = _panel_button("断开连接", "Ghost", lambda: page.app.disconnect_device())
        self.btn_off.setStyleSheet(f"QPushButton#Ghost {{ color: {ERR}; }}")
        for b in (self.btn_shot, self.btn_rec, self.btn_off):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        lay.addSpacing(14)
        self.note = QLabel("手机画面在独立的「手机画面」窗口里，关掉那个窗口就会断开连接。")
        self.note.setObjectName("Mute")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

        outer.addWidget(box)

    def set_device(self, name: str, sub: str, kind: str) -> None:
        self.title.setText(name or "连接已建立")
        path = "USB 有线" if kind == "usb" else "无线局域网"
        addr = (sub or "").split(" · ")[0].strip()
        self.meta.setText(f"{path} · {addr}" if addr and addr != "已连接" else path)

    def set_stats(self, fps=None, bitrate=None, battery=None) -> None:
        if fps:
            self.cell_fps.set_value(f"{fps:.0f} fps")
        if bitrate:
            self.cell_rate.set_value(
                f"{bitrate / 1000:.0f} Mbps" if bitrate > 1000 else f"{bitrate} kbps"
            )
        if battery:
            self.cell_batt.set_value(battery)

    def set_flags(self, audio: bool, control: bool, volume: int) -> None:
        self.chip_audio.setText(f"声音 {volume}%" if audio else "声音 已关闭")
        self.chip_audio.set_tone("ok" if audio else "plain")
        self.chip_ctl.setText(f"反向控制 {'已开' if control else '关'}")
        self.chip_ctl.set_tone("ok" if control else "plain")

    def set_uptime(self, seconds: int) -> None:
        h, rem = divmod(max(0, seconds), 3600)
        m, s = divmod(rem, 60)
        body = f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
        self.uptime.setText(f"已投屏 {body}")

    def set_recording(self, on: bool) -> None:
        self.btn_rec.setText("停止录制" if on else "开始录制")


class CastPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._tick_record)
        self._rec_seconds = 0

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(14)

        # ============================================================ 左：画布
        stage = QFrame()
        stage.setObjectName("Card")
        sl = QVBoxLayout(stage)
        sl.setContentsMargins(10, 10, 10, 0)
        sl.setSpacing(0)

        self.canvas = VideoCanvas()
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas.setMouseTracking(True)
        sl.addWidget(self.canvas, 1)
        stage.setMouseTracking(True)

        self.idle = EmptyState(
            "cast",
            "还没有连接设备",
            "用数据线连接手机并允许 USB 调试，或用手机扫描电脑上的二维码走局域网投屏。",
            [("USB 连接", self.app.connect_usb), ("扫码配对", lambda: self.app.set_page("pair"))],
            self.canvas,
            68,
        )
        self.idle.setGeometry(0, 0, 100, 100)
        self.idle.hide()

        # 观影悬浮控件（贴在画布底部，鼠标不动就淡出）
        self.overlay = CinemaOverlay(stage)
        self.overlay.hide()
        self.overlay.play_pause.connect(self.app.cinema_play_pause)
        self.overlay.skip.connect(self.app.cinema_skip)
        self.overlay.volume.connect(self.app.set_volume)
        self.overlay.exit_cinema.connect(self.app.exit_cinema)
        self.overlay.cinema_mode.connect(self.app.toggle_cinema_mode)
        self._overlay_timer = QTimer(self)
        self._overlay_timer.setSingleShot(True)
        self._overlay_timer.timeout.connect(self._fade_overlay)
        self._clean_ui = False
        self._cinema = False


        # 连接成功后的状态面板：主页面不放画面，画面在独立窗口里
        self.stage_panel = _StagePanel(self, stage)
        self.stage_panel.hide()
        self.extra_canvas = None
        # 反向控制：只有从画面内按下才认，拖动时记最后一次有效点，免得抬手落空
        self._ctl_active = False
        self._ctl_last = (0.5, 0.5)
        self._ctl_sent = 0.0
        self._conn_seconds = 0
        self._conn_timer = QTimer(self)
        self._conn_timer.setInterval(1000)
        self._conn_timer.timeout.connect(self._tick_conn)

        # 控制条
        bar = QWidget()
        bar.setFixedHeight(56)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 0, 6, 0)
        bl.setSpacing(6)

        self.state_dot = StatusDot(TEXT3)
        bl.addWidget(self.state_dot)
        self.state_text = QLabel("未连接")
        self.state_text.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        bl.addWidget(self.state_text)
        bl.addSpacing(6)
        self.info_label = QLabel("—")
        self.info_label.setFont(mono_font(11))
        self.info_label.setStyleSheet(f"color: {TEXT3};")
        self.info_label.hide()
        bl.addStretch(1)

        # 常用四个留在条上，其余收进「⋯」
        self.btn_audio = self._bar_button("volume", "音频转发", self.app.toggle_audio)
        self.btn_cinema = self._bar_button("cinema", "追剧优化", self.app.open_cinema_panel)
        self.btn_watch = self._bar_button("expand", "全屏观影 (F)", self.app.toggle_cinema_mode)
        for b in (self.btn_audio, self.btn_cinema, self.btn_watch):
            bl.addWidget(b)

        # 不放进条里、但要跟着状态换图标的按钮
        self.btn_shot = self._bar_button("camera", "快照 (Ctrl+S)", self.app.snapshot)
        self.btn_rec = self._bar_button("record", "录制 (Ctrl+R)", self.app.toggle_record)
        self.btn_wm = self._bar_button("text", "水印", self.app.toggle_watermark)
        self.btn_clean = self._bar_button("eye_off", "隐藏悬浮控件 (Ctrl+H)", self.app.toggle_clean_ui)
        for b in (self.btn_shot, self.btn_rec, self.btn_wm, self.btn_clean):
            b.hide()

        self.btn_more = self._bar_button("more", "更多", self._show_bar_menu)
        bl.addWidget(self.btn_more)

        bl.addStretch(1)
        self.rec_label = QLabel("")
        self.rec_label.setFont(mono_font(11))
        self.rec_label.setStyleSheet(f"color: {ERR};")
        bl.addWidget(self.rec_label)

        self.btn_hd = QPushButton("画质")
        self.btn_hd.setIcon(icons.icon("sliders", 14, TEXT2))
        self.btn_hd.setCursor(Qt.PointingHandCursor)
        self.btn_hd.clicked.connect(self.app.open_hd_panel)
        bl.addWidget(self.btn_hd)

        sl.addWidget(bar)
        self.bar = bar
        root.addWidget(stage, 1)

        # ============================================================ 右：检查器
        side = QScrollArea()
        side.setWidgetResizable(True)
        side.setFixedWidth(268)
        side.setFrameShape(QFrame.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrapper = QWidget()
        wl = QVBoxLayout(wrapper)
        wl.setContentsMargins(0, 0, 4, 0)
        wl.setSpacing(12)

        wl.addWidget(self._build_device_card())
        wl.addWidget(self._build_tools_card())
        wl.addWidget(self._build_keys_card())
        wl.addStretch(1)
        side.setWidget(wrapper)
        root.addWidget(side, 0)
        self.side = side

        self.canvas.installEventFilter(self)
        self.refresh()

    # ------------------------------------------------------------ helpers
    def _bar_button(self, icon_name: str, tip: str, cb) -> QPushButton:
        b = QPushButton()
        b.setIcon(icons.icon(icon_name, 17, TEXT2))
        b.setIconSize(QSize(17, 17))
        b.setToolTip(tip)
        b.setFixedSize(34, 34)
        b.setCursor(Qt.PointingHandCursor)
        b.setObjectName("Ghost")
        b.clicked.connect(cb)
        b.icon_name = icon_name
        return b

    def _show_bar_menu(self) -> None:
        """收拾起来的几个动作：快照 / 录制 / 水印 / 隐藏控件。"""
        m = self._build_bar_menu()
        pt = self.btn_more.mapToGlobal(self.btn_more.rect().topLeft())
        m.exec(pt.x() + 24, pt.y() - 150)

    def _build_bar_menu(self):
        from PySide6.QtWidgets import QMenu

        m = QMenu(self)
        m.addAction(icons.icon("camera", 16, TEXT2), "快照（Ctrl+S）", self.app.snapshot)
        rec = self.app.recorder.running()
        m.addAction(
            icons.icon("stop" if rec else "record", 16, ERR if rec else TEXT2),
            "停止录制" if rec else "开始录制（Ctrl+R）",
            self.app.toggle_record,
        )
        m.addSeparator()
        wm = m.addAction("画面水印")
        wm.setCheckable(True)
        wm.setChecked(CFG.watermark.enabled)
        wm.toggled.connect(lambda on: self.app.toggle_watermark() if on != CFG.watermark.enabled else None)
        clean = m.addAction("隐藏悬浮控件（Ctrl+H）")
        clean.setCheckable(True)
        clean.setChecked(self._clean_ui)
        clean.toggled.connect(lambda on: self.app.toggle_clean_ui() if on != self._clean_ui else None)
        return m

    def _card(self, title: str, right: QWidget | None = None):
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(6)
        t = QLabel(title)
        t.setStyleSheet(f"color: {TEXT}; font-size: 12px; font-weight: 600;")
        head.addWidget(t)
        head.addStretch(1)
        if right is not None:
            head.addWidget(right)
        lay.addLayout(head)
        return card, lay, head

    def _build_device_card(self) -> QFrame:
        """一张卡装完：设备、实时指标、画质、声音、日志开关。"""
        card, lay, head = self._card("设备")
        self.dev_chip = Chip("未连接", "plain")
        head.addWidget(self.dev_chip)

        row = QHBoxLayout()
        row.setSpacing(10)
        avatar = QLabel()
        avatar.setFixedSize(36, 36)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setPixmap(icons.pixmap("phone", 17, TEXT2))
        avatar.setStyleSheet("background: #1B212A; border: 1px solid #262E3A; border-radius: 10px;")
        row.addWidget(avatar)
        box = QVBoxLayout()
        box.setSpacing(1)
        self.dev_name = QLabel("未连接")
        self.dev_name.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        self.dev_sub = _mute("等待设备")
        box.addWidget(self.dev_name)
        box.addWidget(self.dev_sub)
        row.addLayout(box, 1)
        lay.addLayout(row)

        grid = QHBoxLayout()
        grid.setSpacing(8)
        self.stat_fps = StatCell("帧率", "—")
        self.stat_bitrate = StatCell("码率", "—")
        self.stat_latency = StatCell("电池", "—")
        grid.addWidget(self.stat_fps)
        grid.addWidget(self.stat_bitrate)
        grid.addWidget(self.stat_latency)
        lay.addLayout(grid)

        lay.addWidget(HLine())

        # 画质：只留一行摘要，改参数走底部「画质」，不再单独占一张卡
        qrow = QHBoxLayout()
        qrow.setSpacing(8)
        qk = QLabel("画质")
        qk.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        qrow.addWidget(qk)
        self.q_summary = _mono("—", 11, TEXT)
        self.q_summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        qrow.addWidget(self.q_summary, 1)
        lay.addLayout(qrow)
        # 旧的提示行保留字段（refresh 会写），不再占版面
        self.q_hint = _mute("")
        self.q_hint.hide()

        lay.addWidget(HLine())

        # 声音：开关和音量并成两行紧凑排布
        arow = QHBoxLayout()
        arow.setSpacing(8)
        aicon = QLabel()
        aicon.setPixmap(icons.pixmap("volume", 14, TEXT3))
        arow.addWidget(aicon)
        self.sw_audio = ToggleSwitch(checked=CFG.perm("audio"))
        self.sw_audio.setToolTip("在电脑上播放手机声音（手机静音也不影响）")
        self.sw_audio.toggled.connect(self.app.set_audio_permission)
        arow.addWidget(self.sw_audio)
        self.slider_vol = QSlider(Qt.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(CFG.audio_volume)
        self.slider_vol.valueChanged.connect(self.app.set_volume)
        arow.addWidget(self.slider_vol, 1)
        self.vol_value = _mono(f"{CFG.audio_volume}%", 11, TEXT3)
        self.vol_value.setFixedWidth(34)
        self.vol_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        arow.addWidget(self.vol_value)
        lay.addLayout(arow)

        lay.addWidget(HLine())

        # 日志开关和连接/断开并成一行，卡片高度不随连接状态跳动
        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.log_toggle = QPushButton("运行日志  ▸")
        self.log_toggle.setObjectName("Ghost")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setCursor(Qt.PointingHandCursor)
        self.log_toggle.setStyleSheet(f"color: {TEXT3}; font-size: 11px; text-align: left;")
        self.log_toggle.toggled.connect(self._toggle_log)
        foot.addWidget(self.log_toggle)
        foot.addStretch(1)

        self.btn_wifi = QPushButton("转无线")
        self.btn_wifi.setObjectName("Ghost")
        self.btn_wifi.setCursor(Qt.PointingHandCursor)
        self.btn_wifi.setFixedHeight(24)
        self.btn_wifi.setStyleSheet("font-size: 11px; padding: 0 10px;")
        self.btn_wifi.setToolTip("用数据线把无线调试打开，成功后自动切到 Wi-Fi 投屏，之后可以拔线")
        self.btn_wifi.clicked.connect(self.app.enable_wireless_via_usb)
        self.btn_wifi.hide()
        foot.addWidget(self.btn_wifi)

        self.btn_link = QPushButton("连接")
        self.btn_link.setObjectName("Primary")
        self.btn_link.setCursor(Qt.PointingHandCursor)
        self.btn_link.setFixedHeight(24)
        self.btn_link.setStyleSheet("font-size: 11px; padding: 0 12px;")
        self.btn_link.clicked.connect(self.app.connect_usb)
        foot.addWidget(self.btn_link)
        # 未连接时顶栏和画布中央都有入口，这里先不重复
        self.btn_link.hide()
        lay.addLayout(foot)

        lay.addWidget(self._build_log_view())
        return card

    def _build_log_view(self) -> QPlainTextEdit:
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(96)
        self.log_view.setFont(mono_font(11))
        self.log_view.setStyleSheet(
            f"QPlainTextEdit {{ background: #0F1317; border: 1px solid {BORDER}; border-radius: 7px;"
            f" padding: 6px 8px; color: {TEXT3}; }}"
        )
        self.log_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.log_view.setVisible(False)
        return self.log_view

    def _toggle_log(self, on: bool) -> None:
        self.log_view.setVisible(bool(on))
        self.log_toggle.setText("运行日志  ▾" if on else "运行日志  ▸")

    # ------------------------------------------------------------- 快捷操作
    def _tile(self, icon_name: str, text: str, cb, tip: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setIcon(icons.icon(icon_name, 16, TEXT2))
        b.setIconSize(QSize(16, 16))
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip or text)
        b.setMinimumHeight(42)
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        b.setObjectName("Tile")
        b.tile_icon = icon_name
        b.setStyleSheet(_TILE_QSS)
        b.clicked.connect(cb)
        return b

    def _paint_tile(self, btn: QPushButton, active: bool, color: str = ACCENT) -> None:
        on = bool(active)
        btn.setIcon(icons.icon(btn.tile_icon, 16, color if on else TEXT2))
        btn.setStyleSheet(_TILE_QSS + (_TILE_ON.format(color=color) if on else ""))

    def _build_tools_card(self) -> QFrame:
        """占住右下角：常用动作做成方块，别再留一片黑。"""
        card, lay, _ = self._card("快捷操作")
        grid = QGridLayout()
        grid.setSpacing(8)
        self.tile_shot = self._tile("camera", "快照", self.app.snapshot, "截一张当前画面（Ctrl+S）")
        self.tile_rec = self._tile("record", "录制", self.app.toggle_record, "把投屏录成视频（Ctrl+R）")
        self.tile_wm = self._tile("text", "水印", self.app.toggle_watermark, "在画面与录制里叠加水印")
        self.tile_clean = self._tile(
            "eye_off", "隐藏控件", self.app.toggle_clean_ui, "画面上只留画面本身（Ctrl+H）"
        )
        grid.addWidget(self.tile_shot, 0, 0)
        grid.addWidget(self.tile_rec, 0, 1)
        grid.addWidget(self.tile_wm, 1, 0)
        grid.addWidget(self.tile_clean, 1, 1)
        lay.addLayout(grid)
        lay.addStretch(1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_open_pic = QPushButton("截图文件夹")
        self.btn_open_rec = QPushButton("录像文件夹")
        for b, key in ((self.btn_open_pic, "picture_dir"), (self.btn_open_rec, "record_dir")):
            b.setObjectName("Ghost")
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
            b.clicked.connect(lambda _=False, k=key: self._open_dir(k))
            foot.addWidget(b, 1)
        lay.addLayout(foot)
        return card

    def _build_keys_card(self) -> QFrame:
        """快捷键常驻一块，看片时不用记。"""
        card, lay, _ = self._card("快捷键")
        lay.setSpacing(6)
        rows = (
            ("空格", "播放 / 暂停（手机上的视频）"),
            ("← →", "快退 / 快进 10 秒"),
            ("F", "全屏观影（Esc 退出）"),
            ("Ctrl+J", "追剧优化"),
            ("Ctrl+S", "快照"),
        )
        for key, desc in rows:
            row = QHBoxLayout()
            row.setSpacing(8)
            chip = QLabel(key)
            chip.setFont(mono_font(10))
            chip.setStyleSheet(
                "color: #9FB0C4; background: #171D25; border: 1px solid #26303C;"
                " border-radius: 5px; padding: 1px 6px;"
            )
            chip.setFixedWidth(52)
            chip.setAlignment(Qt.AlignCenter)
            row.addWidget(chip)
            d = _mute(desc, 11)
            row.addWidget(d, 1)
            lay.addLayout(row)
        return card

    def _open_dir(self, key: str) -> None:
        from ...core import tools

        path = CFG.picture_dir if key == "picture_dir" else CFG.record_dir
        try:
            os.makedirs(path, exist_ok=True)
        except Exception:
            pass
        tools.open_url(path)


    # ------------------------------------------------------------- refresh
    # ------------------------------------------------------------- 悬浮控件
    def _reposition_overlay(self) -> None:
        c = self.canvas
        w = int(min(780, max(430, c.width() - 60)))
        x = c.x() + (c.width() - w) // 2
        y = c.y() + c.height() - 52 - 24
        self.overlay.setGeometry(x, y, w, 52)

    def poke_overlay(self) -> None:
        """鼠标动了一下：把控件亮出来，并重新计时淡出。"""
        if self._clean_ui:
            return
        if not self.app.engine:
            self.overlay.hide()
            return
        self._reposition_overlay()
        if not self.overlay.isVisible():
            self.overlay.show()
        self.overlay.raise_()
        self.overlay.sync_volume(CFG.audio_volume)
        if self._cinema:
            self.canvas.unsetCursor()
        if CFG.cinema.overlay_autohide:
            self._overlay_timer.start(max(1, CFG.cinema.autohide_seconds) * 1000)
        else:
            self._overlay_timer.stop()

    def _fade_overlay(self) -> None:
        if CFG.cinema.overlay_autohide:
            self.overlay.hide()
            if self._cinema:
                self.canvas.setCursor(Qt.BlankCursor)

    def set_clean_ui(self, on: bool) -> None:
        """一键隐藏全部悬浮控件：画面上只剩画面本身。"""
        self._clean_ui = on
        self.overlay.set_clean(on)
        if on:
            self._overlay_timer.stop()
            self.overlay.hide()
            self.canvas.setCursor(Qt.BlankCursor)
        else:
            self.canvas.unsetCursor()
            self.poke_overlay()

    def update_media(self, playing: bool, position: int, duration: int, available: bool) -> None:
        self.overlay.set_media(playing, position, duration, available)

    def append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line[-160:])
        doc = self.log_view.document()
        while doc.blockCount() > 200:
            cursor = self.log_view.textCursor()
            cursor.movePosition(cursor.Start)
            cursor.select(cursor.LineUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def refresh(self) -> None:
        cfg = CFG
        self.canvas.set_fill(cfg.cinema.fill_mode, cfg.cinema.subtitle_safe)
        summary = hd_summary(cfg.hd.to_dict())
        # 卡片里只放最短的一截，完整描述留给底部状态条
        res = {"native": "原生", "custom": f"{cfg.hd.custom_side}p"}.get(
            cfg.hd.resolution, cfg.hd.resolution
        )
        self.q_summary.setText(f"{res} · {cfg.hd.fps}fps · {cfg.hd.bitrate_mbps}M")
        self.q_summary.setToolTip(summary)
        side = max(0, {"native": 0, "1080p": 1920, "720p": 1280, "480p": 854}.get(cfg.hd.resolution, cfg.hd.custom_side))
        self.q_hint.setText(
            f"长边 {side}px" if side else "原生分辨率"
        )
        self.info_label.setText(f"{summary}")
        self.slider_vol.setValue(cfg.audio_volume)
        self.vol_value.setText(f"{cfg.audio_volume}%")
        self.sw_audio.blockSignals(True)
        self.sw_audio.setChecked(cfg.perm("audio"))
        self.sw_audio.blockSignals(False)
        self.stage_panel.set_flags(cfg.perm("audio"), cfg.perm("control"), cfg.audio_volume)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        audio_on = CFG.perm("audio")
        self.btn_audio.setIcon(icons.icon("volume" if audio_on else "volume_off", 17, TEXT2 if audio_on else TEXT3))
        wm_on = CFG.watermark.enabled
        self.btn_wm.setIcon(icons.icon("text", 17, ACCENT if wm_on else TEXT2))
        cinema_on = CFG.cinema.color_boost or CFG.cinema.denoise != "off" or CFG.cinema.hdr
        self.btn_cinema.setIcon(icons.icon("cinema", 17, ACCENT if cinema_on else TEXT2))
        self.btn_clean.setIcon(icons.icon("eye" if self._clean_ui else "eye_off", 17, ACCENT if self._clean_ui else TEXT2))
        self.canvas.set_watermark(CFG.watermark.to_dict())
        recording = self.app.recorder.running()
        self.btn_rec.setIcon(icons.icon("stop" if recording else "record", 17, ERR if recording else TEXT2))
        self.stage_panel.set_recording(recording)
        if not recording:
            self.rec_label.setText("")
        # USB / ADB 通道的声音由 scrcpy 直接输出，音量跟随系统音量
        adb_mode = self.app.engine == "adb"
        self.slider_vol.setEnabled(not adb_mode)
        self.slider_vol.setToolTip(
            "USB 通道的声音由系统混音器控制，请用系统音量调节" if adb_mode else "电脑端播放手机声音的音量"
        )
        self.vol_value.setText("跟随系统" if adb_mode else f"{CFG.audio_volume}%")
        # 快捷方块的选中态跟着状态走
        self._paint_tile(self.tile_wm, CFG.watermark.enabled)
        self._paint_tile(self.tile_clean, self._clean_ui)
        self._paint_tile(self.tile_rec, recording, ERR)
        self.tile_rec.setText("停止" if recording else "录制")

    def set_connected(self, connected: bool, name: str = "", sub: str = "", kind: str = "usb") -> None:
        if connected:
            self.state_dot.set_color(OK, pulse=True)
            self.state_text.setText("正在投屏")
            self.dev_name.setText(name or "手机")
            self.dev_sub.setText(sub or "已连接")
            self.dev_chip.setText("有线" if kind == "usb" else "无线")
            self.dev_chip.set_tone("ok" if kind == "usb" else "info")
            self.btn_link.setText("断开")
            self.btn_link.setObjectName("Danger")
            self.btn_link.style().unpolish(self.btn_link)
            self.btn_link.style().polish(self.btn_link)
            self.btn_link.show()
            try:
                self.btn_link.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.btn_link.clicked.connect(self.app.disconnect_device)
            # 只有数据线连着的时候才有"转无线"这回事
            self.btn_wifi.setVisible(kind == "usb")
            self.idle.hide()
            # 连接成功：主页面只留状态面板
            self.stage_panel.set_device(name, sub, kind)
            self._conn_seconds = 0
            self.stage_panel.set_uptime(0)
            self._conn_timer.start()
            self.show_stage()
        else:
            self.state_dot.set_color(TEXT3)
            self.state_text.setText("未连接")
            self.dev_name.setText("未连接")
            self.dev_sub.setText("等待设备")
            self.dev_chip.setText("未连接")
            self.dev_chip.set_tone("plain")
            self.btn_link.setText("连接")
            self.btn_link.setObjectName("Primary")
            self.btn_link.style().unpolish(self.btn_link)
            self.btn_link.style().polish(self.btn_link)
            try:
                self.btn_link.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.btn_link.clicked.connect(self.app.connect_usb)
            # 未连接时顶栏与画布中央都已有“连接”入口，这里不再重复
            self.btn_link.hide()
            self.btn_wifi.hide()
            self.canvas.set_idle()
            self._show_idle(True)
            self.overlay.hide()
            self._overlay_timer.stop()
            self.stage_panel.hide()
            self._conn_timer.stop()
            self.stat_fps.set_value("—")
            self.stat_bitrate.set_value("—")
            self.stat_latency.set_value("—")
        self._sync_buttons()

    # ------------------------------------------------------------ 状态面板
    def _show_idle(self, visible: bool) -> None:
        if visible:
            self.idle.setGeometry(self.canvas.rect())
            self.idle.show()
            self.idle.raise_()
        else:
            self.idle.hide()

    # ------------------------------------------------------------ 状态面板
    def show_stage(self) -> None:
        """主页面永远只显示状态，画面在独立窗口里。"""
        self.stage_panel.setGeometry(self.canvas.geometry())
        self.stage_panel.show()
        self.stage_panel.raise_()

    def _tick_conn(self) -> None:
        self._conn_seconds += 1
        self.stage_panel.set_uptime(self._conn_seconds)

    def set_stats(self, fps: float | None = None, bitrate: int | None = None, battery: str | None = None) -> None:
        if fps is not None:
            self.stat_fps.set_value(f"{fps:.0f}")
        if bitrate is not None:
            self.stat_bitrate.set_value(f"{bitrate / 1000:.0f} M" if bitrate > 1000 else f"{bitrate} k")
        if battery:
            self.stat_latency.set_value(f"{battery}%")
        self.stage_panel.set_stats(fps, bitrate, battery)

    def set_compact(self, compact: bool) -> None:
        self.side.setVisible(not compact)
        self._reposition_overlay()

    def set_control_bar_visible(self, visible: bool) -> None:
        """全屏观影时把底部那条控制条也收起来，画面上只留视频与悬浮控件。"""
        self.bar.setVisible(visible)
        self._reposition_overlay()

    def set_cinema_look(self, on: bool) -> None:
        """观影模式的外观：画布去掉圆角边框，鼠标静止后连指针一起藏起来。"""
        self._cinema = on
        self.canvas.set_bare(on)
        if not on:
            self.canvas.unsetCursor()

    # -------------------------------------------------------------- record
    def start_record_ui(self) -> None:
        self._rec_seconds = 0
        self.rec_label.setText("● REC 00:00")
        self._rec_timer.start()
        self._sync_buttons()

    def stop_record_ui(self) -> None:
        self._rec_timer.stop()
        self.rec_label.setText("")
        self._sync_buttons()

    def _tick_record(self) -> None:
        self._rec_seconds += 1
        self.rec_label.setText(f"● REC {self._rec_seconds // 60:02d}:{self._rec_seconds % 60:02d}")

    # --------------------------------------------------------------- events
    def _is_canvas(self, obj) -> bool:
        return obj is self.canvas or (
            self.extra_canvas is not None and obj is self.extra_canvas
        )

    def eventFilter(self, obj, event) -> bool:
        if not self._is_canvas(obj):
            return super().eventFilter(obj, event)
        if obj is self.canvas and self.app.engine == "companion":
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.RightButton:
                self.app.send_key("back")
                return True
        if self.app.engine == "companion" and CFG.perm("control"):
            et = event.type()
            if et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                point = obj.screen_ratio(event.position())
                if point:
                    self._ctl_active = True
                    self._ctl_last = point
                    self._ctl_sent = 0.0
                    self.app.send_touch("down", *point)
                return False
            if et == QEvent.MouseMove and self._ctl_active and (event.buttons() & Qt.LeftButton):
                point = obj.screen_ratio(event.position(), clamp=True)
                if point:
                    # 每个像素都发会把 TCP 打满，手机端也没必要收这个密度
                    now = time.monotonic()
                    if now - self._ctl_sent >= 0.012:
                        self._ctl_sent = now
                        self._ctl_last = point
                        self.app.send_touch("move", *point)
                return False
            if et == QEvent.MouseButtonRelease and self._ctl_active:
                self._ctl_active = False
                point = obj.screen_ratio(event.position(), clamp=True) or self._ctl_last
                if point:
                    self.app.send_touch("up", *point)
                return False
        if obj is self.canvas and event.type() == QEvent.MouseMove:
            self.poke_overlay()
        if event.type() == QEvent.Resize:
            if obj is self.canvas:
                # 不管当前是不是显示中都要跟上尺寸：窗口一显示就布局完成，
                # 晚一步再 show 的浮层才不会被钉在旧的小矩形里（首帧偏左上）。
                self.idle.setGeometry(self.canvas.rect())
                self.stage_panel.setGeometry(self.canvas.geometry())
                self._reposition_overlay()
            self.app.on_canvas_resize(obj.host)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 页面尺寸变化时把两块浮层重新贴到画布上，避免切换页面后错位
        if getattr(self, "idle", None) is None:
            return
        self.idle.setGeometry(self.canvas.rect())
        self.stage_panel.setGeometry(self.canvas.geometry())
        if self.idle.isVisible():
            self.idle.raise_()
        if self.stage_panel.isVisible():
            self.stage_panel.raise_()
