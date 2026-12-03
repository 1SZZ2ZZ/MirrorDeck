"""投屏主页面：画布 + 控制条 + 右侧检查器。"""
from __future__ import annotations

import base64
import os
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...constants import hd_summary, label_of, CODECS
from ...core import appicons
from ...settings import CFG
from .. import icons
from ..cinema import CinemaOverlay
from ..player_card import NowPlayingCard
from ..theme import ACCENT, ACCENT_HOVER, BORDER, BORDER2, ERR, OK, TEXT, TEXT2, TEXT3, mono_font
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


# ---------------------------------------------------------------- 看板零件
_CARD_QSS = (
    "QFrame#DashCard { background: #14181F; border: 1px solid #232A33; border-radius: 12px; }"
)


class _DashCard(QFrame):
    """看板卡片容器，只有底色和细边框，内容自己往里装。"""

    def __init__(self, parent=None, pad=(16, 14, 16, 14), spacing: int = 10):
        super().__init__(parent)
        self.setObjectName("DashCard")
        self.setStyleSheet(_CARD_QSS)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*pad)
        self.body.setSpacing(spacing)


class _CardHead(QHBoxLayout):
    """卡片头：左边弱化标题，右边可以挂一个文字链。"""

    def __init__(self, title: str, action: str = "", on_action=None):
        super().__init__()
        self.setSpacing(8)
        t = QLabel(title)
        t.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; font-weight: 600; letter-spacing: .4px;")
        self.addWidget(t)
        self.addStretch(1)
        if action:
            b = QPushButton(action)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {ACCENT};"
                f" font-size: 11px; padding: 0; }}"
                f"QPushButton:hover {{ color: {ACCENT_HOVER}; }}"
            )
            if on_action:
                b.clicked.connect(on_action)
            self.addWidget(b)


class _Tile(QFrame):
    """快捷方块：左上图标、右上小箭头、下面标题与说明。"""

    clicked = Signal()

    def __init__(self, icon_name: str, title: str, sub: str = "", parent=None,
                 height: int = 96, icon_size: int = 18):
        super().__init__(parent)
        self.setObjectName("DashTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(height)
        self.setStyleSheet(
            "QFrame#DashTile { background: #14181F; border: 1px solid #232A33; border-radius: 12px; }"
            "QFrame#DashTile:hover { background: #182029; border-color: #2F3947; }"
            "QFrame#DashTile:pressed { background: #10151B; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(0)
        box = QLabel()
        box.setFixedSize(30, 30)
        box.setAlignment(Qt.AlignCenter)
        box.setPixmap(icons.pixmap(icon_name, icon_size, TEXT2))
        box.setStyleSheet("background: #1B212A; border: 1px solid #262E3A; border-radius: 9px;")
        top.addWidget(box)
        top.addStretch(1)
        arrow = QLabel()
        arrow.setPixmap(icons.pixmap("chevron", 12, "#3E4855"))
        top.addWidget(arrow)
        lay.addLayout(top)

        t = QLabel(title)
        t.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 600;")
        lay.addWidget(t)
        self.sub = _mute(sub, 11)
        self.sub.setVisible(bool(sub))
        lay.addWidget(self.sub)
        lay.addStretch(1)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class _ControlTile(QFrame):
    """手机控制里的小方块，支持选中态。"""

    clicked = Signal()

    def __init__(self, icon_name: str, text: str, parent=None, active_color: str = ACCENT):
        super().__init__(parent)
        self.setObjectName("CtrlTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(62)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._icon = icon_name
        self._icon_size = 17
        self._active_color = active_color
        self._active = False
        self.setStyleSheet(self._qss(False))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 9, 4, 9)
        lay.setSpacing(5)
        self.icon_label = QLabel()
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.icon_label.setPixmap(icons.pixmap(icon_name, 17, TEXT2))
        lay.addWidget(self.icon_label)
        self.text = QLabel(text)
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        lay.addWidget(self.text)

    def _qss(self, on: bool) -> str:
        bg, bd = ("#241C12", self._active_color) if on else ("#151A21", "#232B35")
        hover = "#1B222B" if not on else "#2A2016"
        return (
            f"QFrame#CtrlTile {{ background: {bg}; border: 1px solid {bd}; border-radius: 10px; }}"
            f"QFrame#CtrlTile:hover {{ background: {hover}; }}"
        )

    def set_active(self, on: bool) -> None:
        self._active = bool(on)
        self.setStyleSheet(self._qss(self._active))
        self.icon_label.setPixmap(icons.pixmap(self._icon, 17, self._active_color if on else TEXT2))
        self.text.setStyleSheet(f"color: {TEXT if on else TEXT3}; font-size: 10.5px;")

    def set_enabled_look(self, on: bool) -> None:
        self.setEnabled(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.setStyleSheet(self._qss(self._active) + ("" if on else "QFrame#CtrlTile { background: #10141A; border-color: #1B222B; }"))
        self.icon_label.setPixmap(icons.pixmap(self._icon, 17, TEXT2 if on else "#39424F"))

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.isEnabled():
            self.clicked.emit()


class _PhoneArt(QWidget):
    """首页左上角那台手机：参考项目 PhoneFront 1:1（机身/挖孔/状态栏/电量环/手势条）。"""

    SLOT_H = 148
    BEZEL = 3.4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(round(self.SLOT_H * 0.47), self.SLOT_H)
        self._battery = None
        self._online = False

    def set_state(self, online: bool, battery=None) -> None:
        self._online = bool(online)
        self._battery = battery
        self.update()

    def _pct(self) -> int | None:
        if not self._battery:
            return None
        try:
            return max(0, min(100, int(str(self._battery).replace("%", "").strip() or 0)))
        except ValueError:
            return None

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if not self._online:
            p.setOpacity(0.56)

        w, h = float(self.width()), float(self.height())
        bez = self.BEZEL
        inner_w, inner_h = w - bez * 2, h - bez * 2
        r = max(3.0, w * 0.14)
        ink = QColor("#FFFFFF")
        seed = QColor(ACCENT)

        # 连接时手机背后的一圈暖光
        if self._online:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(seed.red(), seed.green(), seed.blue(), 60))
            p.drawRoundedRect(QRectF(-9, -9, w + 18, h + 18), r + 9, r + 9)

        # 1) 机身外框
        p.setPen(QPen(QColor(255, 255, 255, 41), 1.5))
        p.setBrush(seed.darker(320))
        p.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), r, r)

        # 2) 屏幕（上浅下深的同色渐变）
        top = seed.darker(185)
        bottom = seed.darker(255)
        grad = QLinearGradient(bez, bez, w - bez, h - bez)
        grad.setColorAt(0.0, top)
        grad.setColorAt(1.0, bottom)
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(bez, bez, inner_w, inner_h), max(2.0, r - bez), max(2.0, r - bez))

        # 3) 挖孔前摄
        p.setBrush(QColor(0, 0, 0, 184))
        p.setPen(QPen(QColor(255, 255, 255, 41), 0.5))
        p.drawEllipse(QRectF(w / 2 - 2.5, bez + 4, 5, 5))

        # 4) 屏内迷你状态栏（信号 + 5G + Wi-Fi）
        if self._online:
            sb_x, sb_y, sb_h = bez + 5, bez + 1.5, 9.0
            bar_h = 2.3
            x = sb_x
            for i in range(4):
                bh = bar_h + i * 1.4
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 255 if i < 4 else 71))
                p.drawRoundedRect(QRectF(x, sb_y + sb_h - bh, 1.5, bh), 0.75, 0.75)
                x += 2.6
            f = QFont("Microsoft YaHei UI")
            f.setPixelSize(6)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 230))
            p.drawText(QRectF(x + 1, sb_y - 1, 14, sb_h + 2), Qt.AlignLeft | Qt.AlignVCenter, "5G")
            wifi = icons.pixmap("wifi", 9, "#FFFFFF")
            p.drawPixmap(int(w - bez - 5 - 9), int(sb_y + (sb_h - 9) / 2), wifi)

        # 5) 屏幕中央的电量环
        pct = self._pct() if self._online else None
        if pct is not None:
            cx, cy = w / 2, h / 2 + 2
            well = QRectF(cx - 21, cy - 21, 42, 42)
            p.setPen(QPen(QColor(255, 255, 255, 41), 0.75))
            p.setBrush(QColor(0, 0, 0, 71))
            p.drawEllipse(well)

            ring = QRectF(cx - 19.5, cy - 19.5, 39, 39)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 51), 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawEllipse(ring)
            color = ERR if pct <= 20 else "#FFFFFF"
            p.setPen(QPen(QColor(color), 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 90 * 16, -int(360 * 16 * pct / 100))

            f = QFont("Microsoft YaHei UI")
            f.setPixelSize(11)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(QRectF(cx - 21, cy - 21, 42, 42), Qt.AlignCenter, f"{pct}%")

        # 6) 底部手势条
        pw = round(inner_w * 0.36)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 97))
        p.drawRoundedRect(QRectF((w - pw) / 2, h - bez - 4 - 2.5, pw, 2.5), 1.25, 1.25)


_NOTIF_COLORS = ("#3B6EF6", "#E0574A", "#2F9E6B", "#C77B2C", "#7D5BE0", "#1E93A8", "#C2547E")


def _app_color(pkg: str) -> str:
    """同一个包名永远同一个颜色，认应用不用读字。"""
    total = 0
    for ch in (pkg or "?"):
        total = (total * 131 + ord(ch)) & 0xFFFFFF
    return _NOTIF_COLORS[total % len(_NOTIF_COLORS)]


class _NotifRow(QFrame):
    """一条通知：左边应用色块，右边应用·时间、标题、正文，悬停出现清除。"""

    def __init__(self, item: dict, on_dismiss, icon: QPixmap | None = None, parent=None):
        super().__init__(parent)
        self.key = str(item.get("key") or "")
        self.pkg = str(item.get("pkg") or "")
        self.setObjectName("NotifRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(
            "QFrame#NotifRow { background: transparent; border: none; border-radius: 9px; }"
            "QFrame#NotifRow:hover { background: #171C24; }"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 7, 6, 7)
        row.setSpacing(10)

        app = str(item.get("app") or "通知")
        self.badge = QLabel()
        self.badge.setFixedSize(26, 26)
        self.badge.setAlignment(Qt.AlignCenter)
        row.addWidget(self.badge, 0, Qt.AlignTop)
        self._set_badge(icon, app)

        col = QVBoxLayout()
        col.setSpacing(2)
        top = QLabel(f"{app} · {_clock(item.get('ts'))}")
        top.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        top.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        col.addWidget(top)

        title = str(item.get("title") or "").strip() or app
        lab_title = QLabel(title if len(title) <= 40 else title[:39] + "…")
        lab_title.setStyleSheet(f"color: {TEXT}; font-size: 12.5px;")
        lab_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lab_title.setToolTip(title)
        col.addWidget(lab_title)

        body = " ".join(str(item.get("text") or "").split())
        if body:
            lab_body = QLabel(body if len(body) <= 72 else body[:71] + "…")
            lab_body.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px;")
            lab_body.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            lab_body.setToolTip(body)
            col.addWidget(lab_body)
        row.addLayout(col, 1)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(18, 18)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip("从电脑上移除这条通知")
        self.btn_close.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3}; font-size: 11px; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.btn_close.clicked.connect(lambda: on_dismiss(self.key))
        self.btn_close.hide()
        row.addWidget(self.btn_close, 0, Qt.AlignTop)

    def _set_badge(self, icon: QPixmap | None, app: str) -> None:
        """有真图标就画图标，没有就退回应用色块 + 首字。"""
        if icon is not None and not icon.isNull():
            self.badge.setPixmap(icon)
            self.badge.setStyleSheet("background: transparent; border-radius: 7px;")
            return
        self.badge.setText(app[:1])
        self.badge.setStyleSheet(
            f"background: {_app_color(self.pkg or app)}; border-radius: 8px;"
            " color: #FFFFFF; font-size: 12px; font-weight: 700;"
        )

    def set_icon(self, icon: QPixmap | None, app: str) -> None:
        self._set_badge(icon, app)

    def enterEvent(self, e) -> None:  # noqa: N802
        self.btn_close.show()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self.btn_close.hide()
        super().leaveEvent(e)


def _round_icon(pm: QPixmap, size: int = 26) -> QPixmap:
    """把方图标裁成和色块一致的圆角小方块。"""
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), 7, 7)
    p.setClipPath(path)
    scaled = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    p.drawPixmap(0, 0, scaled)
    p.end()
    return out


def _clock(ts) -> str:
    try:
        value = float(ts)
    except (TypeError, ValueError):
        value = 0.0
    if value > 1e11:  # 毫秒时间戳
        value /= 1000.0
    if value <= 0:
        value = time.time()
    return time.strftime("%H:%M", time.localtime(value))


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

        # ============================================================ 画布（后台保留，不上面）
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
            [("USB 连接", self.app.connect_usb), ("扫码配对", self.app.open_pairing)],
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
        self._connected = False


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

        # 画面已经搬到独立窗口，主界面这块画布只留给逻辑用（截图/内嵌兜底），不进布局
        stage.setParent(self)
        stage.hide()

        # ============================================================ 首页看板
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        board_host = QWidget()
        board_host.setObjectName("HomeBoard")
        board_host.setStyleSheet("QWidget#HomeBoard { background: transparent; }")
        scroll.setWidget(board_host)

        board = QHBoxLayout(board_host)
        board.setContentsMargins(18, 14, 18, 16)
        board.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(14)
        left.addWidget(self._build_hero())
        left.addLayout(self._build_quick_row())
        left.addWidget(self._build_notif_card(), 1)
        left.addStretch(0)

        side_box = QWidget()
        side_box.setFixedWidth(344)
        right = QVBoxLayout(side_box)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(14)
        right.addWidget(self._build_control_card())
        right.addWidget(self._build_tools_card())
        right.addWidget(self._build_keys_card())
        right.addWidget(self._build_timeline_card())
        right.addStretch(1)

        board.addLayout(left, 1)
        board.addWidget(side_box, 0)
        self.side = side_box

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

    # ------------------------------------------------------------ 首页各块
    def _build_hero(self) -> QFrame:
        """顶部大卡：手机、身份、画质/电量、右侧媒体控制。"""
        card = QFrame()
        self.hero_card = card
        card.setObjectName("HeroCard")
        card.setMinimumHeight(176)
        card.setMaximumHeight(196)
        card.setStyleSheet(
            "QFrame#HeroCard {"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1A2029, stop:1 #12161C);"
            " border: 1px solid #242D38; border-radius: 14px; }"
        )
        row = QHBoxLayout(card)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(18)

        self.phone_art = _PhoneArt(card)
        row.addWidget(self.phone_art, 0, Qt.AlignVCenter)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)

        self.dev_name = QLabel("未连接")
        self.dev_name.setStyleSheet(
            f"color: {TEXT}; font-size: 26px; font-weight: 600; letter-spacing: .2px;"
        )
        col.addWidget(self.dev_name)

        self.dev_sub = QLabel("等待设备")
        self.dev_sub.setStyleSheet(f"color: {TEXT2}; font-size: 12.5px;")
        col.addWidget(self.dev_sub)

        col.addSpacing(2)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.dev_chip = Chip("未连接", "plain")
        chips.addWidget(self.dev_chip)
        self.q_summary = Chip("—", "plain")
        chips.addWidget(self.q_summary)
        self.batt_chip = Chip("电量 —", "plain")
        self.batt_chip.hide()
        chips.addWidget(self.batt_chip)
        chips.addStretch(1)

        self.btn_link = QPushButton("连接")
        self.btn_link.setObjectName("Primary")
        self.btn_link.setCursor(Qt.PointingHandCursor)
        self.btn_link.setFixedHeight(22)
        self.btn_link.setStyleSheet("font-size: 11px; padding: 0 12px;")
        self.btn_link.clicked.connect(self.app.connect_usb)
        self.btn_link.hide()
        chips.addWidget(self.btn_link)

        self._battery = None
        col.addLayout(chips)

        col.addStretch(1)

        meta = QHBoxLayout()
        meta.setSpacing(18)
        self.stat_fps = StatCell("帧率", "—")
        self.stat_bitrate = StatCell("码率", "—")
        self.stat_latency = StatCell("电池", "—")
        for c in (self.stat_fps, self.stat_bitrate, self.stat_latency):
            meta.addWidget(c)
        meta.addStretch(1)
        col.addLayout(meta)

        row.addLayout(col, 1)
        row.addWidget(self._build_media_box(card), 0)

        # 兼容旧逻辑：这两处 refresh 会写，但不再占版面
        self.q_hint = _mute("")
        self.q_hint.hide()
        return card

    def _build_media_box(self, parent=None) -> QFrame:
        # 参考项目的 NowPlaying 1:1 搬过来（app/ui/player_card.py）
        self.player = NowPlayingCard(self.app, parent)
        self.player.expandedChanged.connect(self._on_player_expanded)
        return self.player

    def _on_player_expanded(self, on: bool) -> None:
        """播放器展开时把顶卡放高一点，不然展开的音量条会被裁掉。"""
        card = getattr(self, "hero_card", None)
        if card is None:
            return
        extra = 124 if on else 0
        card.setMaximumHeight(196 + extra)
        card.setMinimumHeight(176 + extra)

    def _build_quick_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)
        self.qt_cast = _Tile("cast", "投屏画面", "打开手机画面窗口")
        self.qt_pair = _Tile("qr", "无线配对", "扫码或从「附近的电脑」连接")
        self.qt_files = _Tile("transfer", "文件传输", "电脑与手机互传")
        self.qt_sms = _Tile("chat", "短信", "在电脑上查看回复")
        self.qt_cast.clicked.connect(self._on_quick_cast)
        self.qt_pair.clicked.connect(self.app.open_pairing)
        self.qt_files.clicked.connect(lambda: self.app.set_page("transfer"))
        self.qt_sms.clicked.connect(lambda: self.app.set_page("sms"))
        for t in (self.qt_cast, self.qt_pair, self.qt_files, self.qt_sms):
            row.addWidget(t, 1)
        return row

    def _on_quick_cast(self) -> None:
        if self.app.engine:
            self.app.show_float_view()
        else:
            self.app.connect_usb()

    def _build_notif_card(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 14), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("通知")
        t.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; font-weight: 600; letter-spacing: .4px;")
        head.addWidget(t)
        self.notif_count = _mute("", 11)
        head.addWidget(self.notif_count)
        head.addStretch(1)
        self.btn_clear_notifs = QPushButton("全部清除")
        self.btn_clear_notifs.setCursor(Qt.PointingHandCursor)
        self.btn_clear_notifs.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            f" font-size: 11px; padding: 0; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.btn_clear_notifs.clicked.connect(self._clear_notifs)
        head.addWidget(self.btn_clear_notifs)
        card.body.addLayout(head)

        self.notif_empty = QWidget()
        empty = QVBoxLayout(self.notif_empty)
        empty.setContentsMargins(0, 0, 0, 0)
        empty.setSpacing(8)
        empty.addStretch(1)
        empty_icon = QLabel()
        empty_icon.setPixmap(icons.pixmap("bell", 24, "#3C4653"))
        empty_icon.setAlignment(Qt.AlignCenter)
        empty.addWidget(empty_icon)
        empty_title = QLabel("还没有收到手机通知")
        empty_title.setAlignment(Qt.AlignCenter)
        empty_title.setStyleSheet(f"color: {TEXT2}; font-size: 12.5px;")
        empty.addWidget(empty_title)
        empty_sub = _mute(
            "手机上开着「MirrorDeck 通知使用权」，微信、短信、外卖的推送就会实时出现在这里",
            11,
        )
        empty_sub.setWordWrap(True)
        empty_sub.setAlignment(Qt.AlignCenter)
        empty.addWidget(empty_sub)
        empty.addStretch(1)
        card.body.addWidget(self.notif_empty, 1)

        self.notif_host = QWidget()
        self.notif_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.notif_col = QVBoxLayout(self.notif_host)
        self.notif_col.setContentsMargins(0, 0, 0, 0)
        self.notif_col.setSpacing(2)
        self.notif_col.setAlignment(Qt.AlignTop)
        card.body.addWidget(self.notif_host, 0)
        card.body.addStretch(1)
        self.notif_host.hide()

        # 日志照常收，只是不再摆到首页；要看就点「打开日志文件」
        self.log_view = self._build_log_view()
        self.log_view.setParent(self)
        self.log_view.hide()

        self._notifs: list[dict] = []
        self._notif_rows: list[_NotifRow] = []
        self._notif_sig: list[tuple] = []
        # 本地点过 ✕ 的那几条：USB 通道没法真的清掉手机通知，
        # 不然 4 秒后它又会长回来
        self._notif_hidden: set[str] = set()
        # 应用图标：伴侣通道随消息带过来，USB 通道另外让手机生成再拉回来
        self._icons: dict[str, QPixmap] = {}
        self._icon_pending: set[str] = set()
        return card

    # ------------------------------------------------------------ 通知数据
    def on_notification(self, msg: dict) -> None:
        """手机端推送过来的一条通知（伴侣通道）。"""
        key = str(msg.get("key") or "")
        if not key:
            return
        if msg.get("t") == "notif-removed" or msg.get("removed"):
            self.remove_notification(key)
            return
        item = {
            "key": key,
            "pkg": str(msg.get("pkg") or ""),
            "app": str(msg.get("app") or "通知"),
            "title": str(msg.get("title") or ""),
            "text": str(msg.get("text") or ""),
            "ts": msg.get("ts") or msg.get("time") or 0,
        }
        self._take_icon(item["pkg"], msg.get("icon"))
        self._notif_hidden.discard(key)
        self._notifs = [n for n in self._notifs if n["key"] != key]
        self._notifs.insert(0, item)
        del self._notifs[5:]
        self._notif_sig = []
        self._render_notifs()

    def sync_notifications(self, items: list[dict]) -> None:
        """USB 通道：整表快照，变了才重画，免得每秒都在闪。"""
        clean = [n for n in items if n.get("key")]
        alive = {n["key"] for n in clean}
        # 手机上真的没了，就把它从"我点过 ✕"里忘掉，下次同 key 再来还能显示
        self._notif_hidden &= alive
        shown = [n for n in clean if n["key"] not in self._notif_hidden][:5]
        sig = [(n["key"], n.get("title", ""), n.get("text", "")) for n in shown]
        if sig == self._notif_sig:
            return
        self._notif_sig = sig
        self._notifs = shown
        self._render_notifs()

    def remove_notification(self, key: str) -> None:
        before = len(self._notifs)
        self._notifs = [n for n in self._notifs if n["key"] != key]
        if len(self._notifs) != before:
            self._notif_sig = []
            self._render_notifs()

    # ------------------------------------------------------------ 应用图标
    def _take_icon(self, pkg: str, raw) -> None:
        """伴侣通道把图标 base64 一起推过来了。"""
        if not pkg or pkg in self._icons or not raw:
            return
        try:
            data = base64.b64decode(str(raw), validate=False)
        except Exception:
            return
        pm = QPixmap()
        if not data or not pm.loadFromData(data, "PNG"):
            return
        self._icons[pkg] = _round_icon(pm)
        # 顺手存一份，Windows 通知要按文件路径引用应用图标
        if "/" not in pkg and ".." not in pkg:
            try:
                cached = appicons.cache_dir() / f"{pkg}.png"
                if not cached.exists():
                    cached.write_bytes(data)
            except OSError:
                pass

    def _icon_for(self, pkg: str) -> QPixmap | None:
        pm = self._icons.get(pkg)
        if pm is not None:
            return pm
        path = appicons.cached(pkg)
        if path is None:
            return None
        pm = QPixmap(str(path))
        if pm.isNull():
            return None
        pm = _round_icon(pm)
        self._icons[pkg] = pm
        return pm

    def set_icons(self, mapping: dict) -> None:
        """USB 通道：手机把图标写成文件后由主窗口拉回来。"""
        changed = False
        for pkg, path in (mapping or {}).items():
            self._icon_pending.discard(pkg)
            if pkg in self._icons:
                continue
            pm = QPixmap(str(path))
            if pm.isNull():
                continue
            self._icons[pkg] = _round_icon(pm)
            changed = True
        if changed:
            for row in self._notif_rows:
                if isinstance(row, _NotifRow):
                    icon = self._icons.get(row.pkg)
                    if icon is not None and row.badge.pixmap().isNull():
                        row.set_icon(icon, "")
            if not any(isinstance(r, _NotifRow) for r in self._notif_rows):
                self._render_notifs()

    def _ensure_icons(self, pkgs) -> None:
        if getattr(self.app, "engine", "") != "adb":
            return  # 伴侣通道的图标是随消息来的，不用问
        missing = [p for p in dict.fromkeys(pkgs) if p and p not in self._icons
                   and p not in self._icon_pending]
        if not missing:
            return
        hook = getattr(self.app, "request_notification_icons", None)
        if hook is None:
            return
        self._icon_pending.update(missing)
        hook(missing)

    def clear_icon_pending(self, pkgs) -> None:
        for pkg in pkgs or []:
            self._icon_pending.discard(pkg)

    def _render_notifs(self) -> None:
        for row in self._notif_rows:
            row.setParent(None)
            row.deleteLater()
        self._notif_rows = []
        for i, item in enumerate(self._notifs):
            if i:
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: #1E252E; border: none;")
                self.notif_col.addWidget(sep)
                self._notif_rows.append(sep)
            icon = self._icon_for(str(item.get("pkg") or ""))
            row = _NotifRow(item, self._dismiss_notif, icon)
            self.notif_col.addWidget(row)
            self._notif_rows.append(row)
        n = len(self._notifs)
        self.notif_count.setText(f"· {n}" if n else "")
        self.notif_empty.setVisible(n == 0)
        self.notif_host.setVisible(n > 0)
        self.btn_clear_notifs.setVisible(n > 0)
        if self._notifs:
            self._ensure_icons([str(it.get("pkg") or "") for it in self._notifs])

    def _dismiss_notif(self, key: str) -> None:
        self._notif_hidden.add(key)
        self.remove_notification(key)
        hook = getattr(self.app, "dismiss_notification", None)
        if hook:
            hook(key)

    def _clear_notifs(self) -> None:
        if not self._notifs:
            return
        self._notif_hidden |= {n["key"] for n in self._notifs}
        self._notifs = []
        self._notif_sig = []
        self._render_notifs()
        hook = getattr(self.app, "dismiss_all_notifications", None)
        if hook:
            hook()

    def _open_log_file(self) -> None:
        from ...core import tools
        from ...paths import log_path

        try:
            tools.open_url(str(log_path().parent))
        except Exception:
            pass

    def _build_control_card(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 14), spacing=10)
        card.body.addLayout(_CardHead("手机控制", "画质与输出", self.app.open_hd_panel))

        row = QHBoxLayout()
        row.setSpacing(6)
        self.ctrl_vol_down = _ControlTile("volume", "音量 −")
        self.ctrl_vol_up = _ControlTile("volume", "音量 +")
        self.ctrl_mute = _ControlTile("volume_off", "静音")
        self.ctrl_full = _ControlTile("expand", "全屏")
        self.ctrl_link = _ControlTile("power", "断开", active_color=ERR)
        self.ctrl_vol_down.clicked.connect(lambda: self._bump_volume(-5))
        self.ctrl_vol_up.clicked.connect(lambda: self._bump_volume(5))
        self.ctrl_mute.clicked.connect(self._mute_phone)
        self.ctrl_full.clicked.connect(self.app.toggle_cinema_mode)
        self.ctrl_link.clicked.connect(self.app.disconnect_device)
        for t in (self.ctrl_vol_down, self.ctrl_vol_up, self.ctrl_mute, self.ctrl_full, self.ctrl_link):
            row.addWidget(t, 1)
        card.body.addLayout(row)

        card.body.addWidget(HLine())

        speak = QHBoxLayout()
        speak.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("volume", 15, TEXT2))
        speak.addWidget(ic)
        label = QLabel("手机当扬声器")
        label.setStyleSheet(f"color: {TEXT}; font-size: 12.5px;")
        speak.addWidget(label)
        speak.addStretch(1)
        self.sw_audio = ToggleSwitch(checked=CFG.perm("audio"))
        self.sw_audio.setToolTip("在电脑上播放手机声音（手机静音也不影响）")
        self.sw_audio.toggled.connect(self.app.set_audio_permission)
        speak.addWidget(self.sw_audio)
        card.body.addLayout(speak)

        vol = QHBoxLayout()
        vol.setSpacing(8)
        vol.addSpacing(23)
        self.slider_vol = QSlider(Qt.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(CFG.audio_volume)
        self.slider_vol.valueChanged.connect(self.app.set_volume)
        vol.addWidget(self.slider_vol, 1)
        self.vol_value = _mono(f"{CFG.audio_volume}%", 11, TEXT3)
        self.vol_value.setFixedWidth(46)
        self.vol_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        vol.addWidget(self.vol_value)
        card.body.addLayout(vol)
        return card

    def _bump_volume(self, delta: int) -> None:
        # 数据线/无线 ADB 通道放的是手机自己的声音，调电脑那边没用，直接按手机音量键
        if getattr(self.app, "engine", "") == "adb":
            self.app.phone_volume(delta)
            return
        self.app.set_volume(max(0, min(100, int(CFG.audio_volume) + delta)))

    def _mute_phone(self) -> None:
        if getattr(self.app, "engine", "") == "adb":
            self.app.mute_phone()
            return
        self.app.set_volume(0)

    def _build_timeline_card(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 14), spacing=8)
        card.body.addLayout(_CardHead("时间线", "查看全部", self._open_log_file))
        self.tl_rows = []
        self.tl_hint = _mute("还没有操作记录，连上手机后这里会显示连接、截图、录制等动作", 11)
        self.tl_hint.setWordWrap(True)
        card.body.addWidget(self.tl_hint)
        for _ in range(4):
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            ic = QLabel()
            ic.setPixmap(icons.pixmap("dot", 14, "#3E4855"))
            ic.setFixedWidth(16)
            row.addWidget(ic, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(1)
            title = QLabel("—")
            title.setStyleSheet(f"color: {TEXT2}; font-size: 11.5px;")
            col.addWidget(title)
            sub = _mute("", 10.5)
            col.addWidget(sub)
            row.addLayout(col, 1)
            card.body.addWidget(holder)
            holder.hide()
            self.tl_rows.append((holder, ic, title, sub))
        self._events = []
        return card

    def _push_event(self, title: str, sub: str = "", icon: str = "dot") -> None:
        rows = getattr(self, "tl_rows", None)
        if not rows:
            return
        self._events.insert(0, (title, sub, icon))
        del self._events[4:]
        self.tl_hint.setVisible(not self._events)
        for i, (holder, ic, t, s) in enumerate(rows):
            if i < len(self._events):
                ti, si, ii = self._events[i]
                holder.show()
                ic.setPixmap(icons.pixmap(ii, 14, TEXT3))
                t.setText(ti)
                t.setToolTip(ti)
                t.setStyleSheet(f"color: {TEXT2}; font-size: 11.5px;")
                s.setText(si)
                s.setVisible(bool(si))
            else:
                holder.hide()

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

    def update_media(
        self,
        playing: bool,
        position: int,
        duration: int,
        available: bool,
        title: str = "",
        artist: str = "",
        app_name: str = "",
        volume: int = -1,
        muted: bool = False,
    ) -> None:
        self.overlay.set_media(playing, position, duration, available)
        card = getattr(self, "player", None)
        if card is None:
            return
        card.update_media(
            playing, position, duration, available, title, artist, app_name, volume, muted
        )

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
        # 时间线：去掉日期与 [模块] 前缀，只留时刻 + 一句人话
        stamp, body = "", line
        try:
            if len(line) > 19 and line[4] == "-" and line[13] == ":":
                stamp, body = line[11:19], line[19:]
        except IndexError:
            pass
        body = body.strip()
        if "]" in body:
            body = body.split("]", 1)[1].strip()
        if len(body) > 30:
            body = body[:29] + "…"
        if body:
            self._push_event(body, stamp, "dot")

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
        # 手机控制方块：没连接就灰掉，别让人点了没反应
        connected = getattr(self, "_connected", False)
        for tile in (self.ctrl_vol_down, self.ctrl_vol_up, self.ctrl_mute, self.ctrl_full, self.ctrl_link):
            tile.set_enabled_look(connected)
        if hasattr(self, "phone_art"):
            self.phone_art.set_state(connected, self._battery)

    def set_connected(self, connected: bool, name: str = "", sub: str = "", kind: str = "usb") -> None:
        self._connected = bool(connected)
        if connected:
            self.state_dot.set_color(OK, pulse=True)
            self.state_text.setText("正在投屏")
            self.dev_name.setText(name or "手机")
            self.dev_sub.setText(sub or "已连接")
            self.dev_chip.setText("有线" if kind == "usb" else "无线")
            self.dev_chip.set_tone("ok" if kind == "usb" else "info")
            self.phone_art.set_state(True, self._battery)
            self.qt_cast.sub.setText("打开手机画面窗口")
            self._push_event(f"已连接 {name or '手机'}", sub or ("有线" if kind == "usb" else "无线"), "link")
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
            self.phone_art.set_state(False)
            self.qt_cast.sub.setText("连接手机后打开画面")
            self.batt_chip.hide()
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
            text = str(battery).strip()
            if not text.endswith("%"):
                text += "%"
            self.stat_latency.set_value(text)
            self._battery = text
            self.batt_chip.setText(f"电量 {text}")
            self.batt_chip.show()
            self.phone_art.set_state(getattr(self, "_connected", False), text)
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
