"""投屏主页面：画布 + 控制条 + 右侧检查器。"""
from __future__ import annotations

import base64
import os
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QInputMethodEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
from ..home_widgets import GuideDialog, QuickCard, SwitchRow, ToggleTile
from ..notif_history import NotifHistoryDialog
from ..notif_options import NotificationOptionsDialog
from ..theme import ACCENT, ACCENT_HOVER, ACCENT_SOFT, BORDER, ERR, OK, TEXT, TEXT2, TEXT3, mono_font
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


class _RemoteLineEdit(QLineEdit):
    """把本地文本的增删拆成“插入 / 删除”事件，交给手机端增量写入。

    不用把整段文本反复 setText：那样手机端只能全选覆盖，光标和已有内容都会被破坏。
    """

    delta = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last = ""
        self._muted = False
        self._mute_delta = False
        self.textChanged.connect(self._emit_delta)

    def inputMethodEvent(self, event) -> None:
        # 输入法事件里只把“已上屏”的 commitString 同步过去；
        # 拼音候选阶段的 preedit 不能发，否则手机会先收到一串拼音字母。
        commit = event.commitString() if isinstance(event, QInputMethodEvent) else ""
        self._mute_delta = True
        try:
            super().inputMethodEvent(event)
        finally:
            self._mute_delta = False
        if commit:
            self._emit_delta()

    def reset_text(self) -> None:
        self._muted = True
        self.clear()
        self._last = ""
        self._muted = False

    def _emit_delta(self) -> None:
        if self._muted or self._mute_delta:
            return
        new = self.text()
        old = self._last
        prefix = 0
        limit = min(len(old), len(new))
        while prefix < limit and old[prefix] == new[prefix]:
            prefix += 1
        suffix = 0
        while (
            suffix < len(old) - prefix
            and suffix < len(new) - prefix
            and old[len(old) - 1 - suffix] == new[len(new) - 1 - suffix]
        ):
            suffix += 1
        removed = len(old) - prefix - suffix
        inserted = new[prefix:len(new) - suffix if suffix else len(new)]
        self._last = new
        if removed > 0:
            self.delta.emit("delete", str(removed))
        if inserted:
            self.delta.emit("text", inserted)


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
    """一条通知：左边应用色块，右边应用·时间、标题、正文，右侧复制/选项/清除。"""

    def __init__(self, item: dict, on_dismiss, on_copy, on_options, icon: QPixmap | None = None, parent=None):
        super().__init__(parent)
        self.key = str(item.get("key") or "")
        self.pkg = str(item.get("pkg") or "")
        self.setObjectName("NotifRow")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(
            "QFrame#NotifRow { background: transparent; border: none; border-radius: 9px; }"
            "QFrame#NotifRow:hover { background: #171C24; }"
            "QFrame#NotifRow QLabel { background: transparent; border: none; }"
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

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(1)
        self.btn_copy = self._action("copy", "复制通知内容")
        self.btn_options = self._action("more", "这个应用的通知选项")
        self.btn_close = self._action("close", "从电脑上移除这条通知")
        self.btn_copy.clicked.connect(lambda: on_copy(item))
        self.btn_options.clicked.connect(lambda: on_options(item))
        self.btn_close.clicked.connect(lambda: on_dismiss(self.key))
        for b in (self.btn_copy, self.btn_options, self.btn_close):
            actions.addWidget(b)
        row.addLayout(actions, 0)
        row.setAlignment(actions, Qt.AlignTop)

    def _action(self, name: str, tip: str) -> QPushButton:
        b = QPushButton()
        b.setFixedSize(24, 24)
        b.setCursor(Qt.PointingHandCursor)
        b.setIcon(icons.icon(name, 14, TEXT3))
        b.setIconSize(QSize(14, 14))
        b.setToolTip(tip)
        b.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background: #232B36; }"
            "QPushButton:pressed { background: #2C3542; }"
        )
        return b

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
        self.note = QLabel("手机画面在独立的「手机画面」窗口里，关掉只是收起画面，投屏不会断。")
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
    notificationsChanged = Signal()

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
        # 电脑输入：IME 是否已接管；mode 决定输入框里的占位提示
        self._ime_ready = False
        self._ime_mode = "fallback"
        self._ime_retry_pending = False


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

        # 手机权限/开关状态：连着的时候定期问一次，授权后锁会自动消失
        self._phone_timer = QTimer(self)
        self._phone_timer.setInterval(7000)
        self._phone_timer.timeout.connect(self._poll_phone_state)
        self._phone_timer.start()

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
            b.setParent(bar)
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
        self.banner = self._build_guide_banner()
        left.addWidget(self.banner)
        left.addWidget(self._build_hero())
        left.addLayout(self._build_quick_row())
        left.addWidget(self._build_notif_card(), 0)
        left.addStretch(1)

        side_box = QWidget()
        side_box.setFixedWidth(344)
        right = QVBoxLayout(side_box)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(14)

        # 旧侧栏不再上版面，但 refresh() / set_connected() 还会写它们的状态，
        # 所以照样建出来，只是不挂进布局。
        self._legacy_cards = [
            self._build_control_card(),
            self._build_tools_card(),
            self._build_keys_card(),
            self._build_timeline_card(),
        ]
        # 这些卡片没有进布局，如果不给父控件，Qt 会把它们当成顶层窗口；
        # 其中任何一个子控件被 show() 时，Windows 上就可能闪出一个空白窗口。
        for _card in self._legacy_cards:
            _card.setParent(self)
            _card.hide()

        right.addWidget(self._build_phone_card())
        right.addLayout(self._build_camera_row())
        right.addWidget(self._build_type_card())
        right.addWidget(self._build_chat_card(), 1)
        right.addStretch(0)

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
        # 断开按钮贴着电量放，和参考图的箭头位置一致
        meta.addSpacing(10)
        meta.addWidget(self.btn_link, 0, Qt.AlignVCenter)
        meta.addStretch(1)
        col.addLayout(meta)

        row.addLayout(col, 1)

        # 兼容旧逻辑：这两处 refresh 会写，但不再占版面
        self.q_hint = _mute("")
        self.q_hint.setParent(self)
        self.q_hint.hide()
        return card

    def _build_quick_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)
        self.qc_cast = QuickCard("mirror", "投屏")
        self.qc_files = QuickCard("send", "发送文件")
        self.qc_clip = QuickCard("clipboard", "发送剪贴板")
        self.qc_find = QuickCard("ring", "查找手机")
        self.qc_cast.clicked.connect(self._on_quick_cast)
        self.qc_files.clicked.connect(lambda: self.app.set_page("transfer"))
        self.qc_clip.clicked.connect(self._send_clipboard)
        self.qc_find.clicked.connect(self._find_phone)
        for card in (self.qc_cast, self.qc_files, self.qc_clip, self.qc_find):
            row.addWidget(card, 1)
        return row

    def _on_quick_cast(self) -> None:
        if self.app.engine:
            pic = getattr(self.app, "picture", None)
            if pic is not None and not pic.isVisible():
                # 刚才把画面窗口收起来了：点「投屏」先把它叫回来
                pic.open_for()
            else:
                self.app.show_float_view()
        else:
            self.app.connect_usb()

    def _build_notif_card(self) -> QFrame:
        # 参考项目首页的「通知」卡：标题在左，暂停/历史在右，没消息时只留
        # 一行「没有通知」。不再用居中的大图标和说明，卡片也不会被拉伸。
        card = _DashCard(pad=(16, 14, 16, 14), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("通知")
        t.setStyleSheet(f"color: {TEXT2}; font-size: 12.5px; font-weight: 600; letter-spacing: .3px;")
        head.addWidget(t)
        self.notif_count = _mute("", 11)
        head.addWidget(self.notif_count)
        head.addStretch(1)

        self.btn_notif_page = QPushButton("查看全部")
        self.btn_notif_page.setCursor(Qt.PointingHandCursor)
        self.btn_notif_page.setIcon(icons.icon("chevron", 12, TEXT3))
        self.btn_notif_page.setIconSize(QSize(12, 12))
        self.btn_notif_page.setToolTip("打开通知页")
        self.btn_notif_page.clicked.connect(lambda: self.app.set_page("notif"))
        self.btn_notif_page.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            f" font-size: 11px; padding: 0 2px; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        head.addWidget(self.btn_notif_page)

        self.btn_pause = QPushButton("暂停弹窗")
        self.btn_pause.setCursor(Qt.PointingHandCursor)
        self.btn_pause.setIconSize(QSize(14, 14))
        self.btn_pause.setToolTip("暂停后，手机新通知只在列表里出现，不再弹 Windows 通知")
        self.btn_pause.clicked.connect(self._toggle_notify_pause)
        head.addWidget(self.btn_pause)

        self.btn_history = QPushButton("历史记录")
        self.btn_history.setCursor(Qt.PointingHandCursor)
        self.btn_history.setIcon(icons.icon("history", 14, TEXT2))
        self.btn_history.setIconSize(QSize(14, 14))
        self.btn_history.setToolTip("最近收到的通知")
        self.btn_history.clicked.connect(self._show_notif_history)
        self.btn_history.hide()
        head.addWidget(self.btn_history)

        self.btn_clear_notifs = QPushButton("全部清除")
        self.btn_clear_notifs.setCursor(Qt.PointingHandCursor)
        self.btn_clear_notifs.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            f" font-size: 11px; padding: 0; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.btn_clear_notifs.clicked.connect(self._clear_notifs)
        self.btn_clear_notifs.hide()
        head.addWidget(self.btn_clear_notifs)
        card.body.addLayout(head)

        self.notif_empty = QWidget()
        empty = QHBoxLayout(self.notif_empty)
        empty.setContentsMargins(0, 0, 0, 0)
        empty.setSpacing(0)
        empty_title = QLabel("没有通知")
        empty_title.setStyleSheet(f"color: {TEXT2}; font-size: 12.5px;")
        empty.addWidget(empty_title, 0, Qt.AlignLeft)
        empty.addStretch(1)
        card.body.addWidget(self.notif_empty, 0)

        self.notif_host = QWidget()
        self.notif_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.notif_col = QVBoxLayout(self.notif_host)
        self.notif_col.setContentsMargins(0, 0, 0, 0)
        self.notif_col.setSpacing(2)
        self.notif_col.setAlignment(Qt.AlignTop)
        card.body.addWidget(self.notif_host, 0)
        self.notif_host.hide()
        self._notif_history: list[dict] = []
        self._sync_notify_pause()

        # 日志照常收，只是不再摆到首页；要看就点「打开日志文件」
        self.log_view = self._build_log_view()
        self.log_view.setParent(self)
        self.log_view.hide()

        card.setMinimumHeight(96)
        self._notifs: list[dict] = []
        self._all_notifs: list[dict] = []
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
        if self._notify_rule(item["pkg"]) == "hidden":
            return
        self._take_icon(item["pkg"], msg.get("icon"))
        self._remember_notif(item)
        self._notif_hidden.discard(key)
        self._all_notifs = [n for n in self._all_notifs if n["key"] != key]
        self._all_notifs.insert(0, item)
        del self._all_notifs[60:]
        self._notifs = [n for n in self._all_notifs if n["key"] not in self._notif_hidden][:5]
        self._notif_sig = []
        self._render_notifs()

    def sync_notifications(self, items: list[dict]) -> None:
        """USB 通道：整表快照，变了才重画，免得每秒都在闪。"""
        clean = [
            n for n in items
            if n.get("key") and self._notify_rule(str(n.get("pkg") or "")) != "hidden"
        ]
        alive = {n["key"] for n in clean}
        # 手机上真的没了，就把它从"我点过 ✕"里忘掉，下次同 key 再来还能显示
        self._notif_hidden &= alive
        self._all_notifs = clean[:60]
        visible = [n for n in self._all_notifs if n["key"] not in self._notif_hidden]
        shown = visible[:5]
        sig = [(n["key"], n.get("title", ""), n.get("text", "")) for n in visible]
        if sig == self._notif_sig:
            return
        self._notif_sig = sig
        self._notifs = shown
        for n in visible:
            self._remember_notif(n)
        self._render_notifs()

    def remove_notification(self, key: str) -> None:
        before_all = len(self._all_notifs)
        before = len(self._notifs)
        self._all_notifs = [n for n in self._all_notifs if n["key"] != key]
        self._notifs = [n for n in self._notifs if n["key"] != key]
        if len(self._all_notifs) != before_all or len(self._notifs) != before:
            self._notif_sig = []
            self._render_notifs()

    # ------------------------------------------------------------ 应用图标
    def _remember_notif(self, item: dict) -> None:
        key = str(item.get("key") or "")
        if not key:
            return
        if self._notify_rule(str(item.get("pkg") or "")) == "hidden":
            return
        history = getattr(self, "_notif_history", None)
        if history is None:
            self._notif_history = history = []
        if any(str(h.get("key") or "") == key for h in history):
            return
        history.insert(0, dict(item))
        del history[40:]
        self._sync_history_button()

    def _sync_history_button(self) -> None:
        """有历史才显示入口；清空后消失，下一条通知来了再出现。"""
        btn = getattr(self, "btn_history", None)
        if btn is not None:
            btn.setVisible(bool(getattr(self, "_notif_history", [])))

    def _clear_notif_history(self) -> None:
        getattr(self, "_notif_history", []).clear()
        self._sync_history_button()

    def _notify_rule(self, pkg: str) -> str:
        return str(getattr(CFG, "notify_rules", {}).get(pkg or "", "show") or "show")

    def _set_notify_rule(self, pkg: str, rule: str) -> None:
        if rule not in ("show", "quiet", "hidden"):
            rule = "show"
        if not hasattr(CFG, "notify_rules"):
            CFG.notify_rules = {}
        if pkg:
            CFG.notify_rules[pkg] = rule
        else:
            CFG.notify_rules.pop("", None)
        CFG.save()
        if rule == "hidden":
            self._all_notifs = [
                n for n in self._all_notifs if str(n.get("pkg") or "") != pkg
            ]
            self._notifs = [n for n in self._notifs if str(n.get("pkg") or "") != pkg]
            self._notif_history = [
                n for n in getattr(self, "_notif_history", []) if str(n.get("pkg") or "") != pkg
            ]
            self._notif_sig = []
            self._render_notifs()
            self._sync_history_button()
        self.notificationsChanged.emit()

    def _copy_notif(self, item: dict, mode: str = "all") -> None:
        title = str(item.get("title") or "").strip()
        text = str(item.get("text") or "").strip()
        parts = [text] if mode == "text" else [title, text]
        data = "\n".join(p for p in parts if p).strip()
        if not data:
            return
        QGuiApplication.clipboard().setText(data)
        self.app.toast("已复制", "ok")

    def _show_notif_options(self, item: dict) -> None:
        old = getattr(self, "_notif_options_dialog", None)
        if old is not None:
            old.close()
        pkg = str(item.get("pkg") or "")
        dlg = NotificationOptionsDialog(
            self,
            item,
            self._notify_rule(pkg),
            on_rule=lambda rule: self._set_notify_rule(pkg, rule),
            on_copy=lambda mode: self._copy_notif(item, mode),
        )
        self._notif_options_dialog = dlg
        dlg.finished.connect(lambda _=0: setattr(self, "_notif_options_dialog", None))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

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
            else:
                self.notificationsChanged.emit()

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
            # 先 hide 再断开父子：直接 setParent(None) 会把一个还可见的子控件
            # 短暂变成顶层窗口，Windows 上就是一闪而过的白框。
            row.hide()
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
            row = _NotifRow(item, self._dismiss_notif, self._copy_notif, self._show_notif_options, icon)
            self.notif_col.addWidget(row)
            self._notif_rows.append(row)
        n = len(self._notifs)
        self.notif_count.setText(f"· {n}" if n else "")
        self.notif_empty.setVisible(n == 0)
        self.notif_host.setVisible(n > 0)
        self.btn_clear_notifs.setVisible(n > 0)
        if self._all_notifs:
            self._ensure_icons([str(it.get("pkg") or "") for it in self._all_notifs])
        self.notificationsChanged.emit()

    def _dismiss_notif(self, key: str) -> None:
        self._notif_hidden.add(key)
        self.remove_notification(key)
        hook = getattr(self.app, "dismiss_notification", None)
        if hook:
            hook(key)

    def _clear_notifs(self) -> None:
        if not self._all_notifs and not self._notifs:
            return
        self._notif_hidden |= {n["key"] for n in self._all_notifs}
        self._all_notifs = []
        self._notifs = []
        self._notif_sig = []
        self._render_notifs()
        hook = getattr(self.app, "dismiss_all_notifications", None)
        if hook:
            hook()

    def all_notifications(self) -> list[dict]:
        """通知页用的完整快照；首页卡片仍只展示最新 5 条。"""
        return [n for n in self._all_notifs if n["key"] not in self._notif_hidden]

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

    # ------------------------------------------------- 参考项目 HomePage 的块
    def _build_guide_banner(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 12), spacing=8)
        row = QHBoxLayout()
        row.setSpacing(12)

        col = QVBoxLayout()
        col.setSpacing(3)
        title = QLabel("新增：功能指南")
        title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        col.addWidget(title)
        sub = _mute("了解每项功能需要什么，以及在哪里找到它。", 11.5)
        col.addWidget(sub)
        row.addLayout(col, 1)

        btn_skip = QPushButton("忽略")
        btn_skip.setCursor(Qt.PointingHandCursor)
        btn_skip.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT2};"
            f" font-size: 11.5px; padding: 4px 8px; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        btn_skip.clicked.connect(lambda: self.banner.hide())
        row.addWidget(btn_skip)

        btn_open = QPushButton("  打开功能指南")
        btn_open.setIcon(icons.icon("text", 13, ACCENT))
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setFixedHeight(28)
        btn_open.setStyleSheet(
            f"QPushButton {{ background: {ACCENT_SOFT}; border: none; border-radius: 14px;"
            f" color: {ACCENT}; font-size: 11.5px; font-weight: 600; padding: 0 12px; }}"
            f"QPushButton:hover {{ background: #4A3A24; color: {ACCENT_HOVER}; }}"
        )
        btn_open.clicked.connect(self._open_guide)
        row.addWidget(btn_open)

        card.body.addLayout(row)
        return card

    def _open_guide(self) -> None:
        dlg = GuideDialog(self)
        dlg.exec()

    def _set_notify_pause(self, on: bool) -> None:
        CFG.notify_toast = bool(on)
        CFG.save()
        self._sync_notify_pause()

    def _sync_notify_pause(self) -> None:
        btn = getattr(self, "btn_pause", None)
        if btn is None:
            return
        paused = not bool(CFG.notify_toast)
        btn.setText("恢复弹窗" if paused else "暂停弹窗")
        btn.setIcon(icons.icon("bell", 14, ACCENT if paused else TEXT2))
        btn.setStyleSheet(
            "QPushButton {"
            f" background: {ACCENT_SOFT if paused else 'transparent'};"
            f" border: none; border-radius: 8px; color: {ACCENT if paused else TEXT2};"
            " font-size: 11.5px; padding: 3px 7px; }"
            f"QPushButton:hover {{ color: {TEXT if not paused else ACCENT_HOVER};"
            f" background: {ACCENT_SOFT if paused else 'transparent'}; }}"
        )
        hist = getattr(self, "btn_history", None)
        if hist is not None:
            hist.setStyleSheet(
                "QPushButton {"
                f" background: transparent; border: none; color: {TEXT2};"
                " font-size: 11.5px; padding: 3px 5px; }"
                f"QPushButton:hover {{ color: {TEXT}; }}"
            )

    def _toggle_notify_pause(self) -> None:
        CFG.notify_toast = not bool(CFG.notify_toast)
        CFG.save()
        self._sync_notify_pause()
        self.app.toast("弹窗已暂停" if not CFG.notify_toast else "弹窗已恢复", "ok")

    def _show_notif_history(self) -> None:
        """参考项目的历史 Sheet：标题、搜索、列表、清空、完成。"""
        items = list(getattr(self, "_notif_history", []))
        dlg = NotifHistoryDialog(
            self,
            items,
            icon_for=self._icon_for,
            on_clear=self._clear_notif_history,
        )
        self._notif_dialog = dlg
        dlg.finished.connect(lambda _=0: setattr(self, "_notif_dialog", None))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_notif_settings(self) -> None:
        if not self._adb_ok():
            self._phone("settings", panel="notif")
            self.app.toast("已在手机上打开「通知使用权」设置")
            return
        self._shell(
            "am start -a android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS",
            lambda _o: self.app.toast("已在手机上打开「通知使用权」设置"),
        )

    # ---- 手机控制
    def _serial(self) -> str:
        dev = getattr(self.app, "device", None)
        return getattr(dev, "serial", "") or ""

    def _adb_ok(self) -> bool:
        """只有真正走数据线（engine=adb）时才用 adb shell。

        无线伴侣模式下 device.serial 可能还留着上一次的串号，直接调 adb
        会打到不存在的设备上，严重时整个进程被 COM 异常带崩。
        """
        return getattr(self.app, "engine", "") == "adb" and bool(self._serial())

    def _shell(self, cmd: str, done=None) -> None:
        if not self._adb_ok():
            self.app.toast("这条指令需要数据线连接", "err")
            return
        serial = self._serial()
        bridge = getattr(self.app, "bridge", None)
        if bridge is None:
            return
        bridge.call(
            lambda: self.app.adb.shell(serial, cmd, timeout=8),
            done or (lambda _o: None),
            lambda m: self.app.toast(f"操作失败：{m}", "err"),
        )

    def _phone(self, act: str, done=None, quiet: bool = False, **kw) -> None:
        """走伴侣通道让手机端做事（手电筒/勿扰/响铃/跳设置/打字）。"""
        server = getattr(self.app, "server", None)
        if server is None or not server.is_connected():
            # 没有伴侣通道时走数据线广播，手电筒/响铃这些也能用
            if self._adb_ok():
                self._phone_broadcast(act, done, **kw)
            elif not quiet:
                self.app.toast("手机端 App 没连上，先扫码连一次", "err")
            return
        bridge = getattr(self.app, "bridge", None)
        if bridge is None:
            return

        def run():
            return server.request("phone", 8.0, act=act, **kw)

        def ok(msg):
            if done is not None:
                done(msg)
            else:
                self._phone_reply(msg)

        bridge.call(
            run,
            ok,
            (lambda _m: None) if quiet else (lambda m: self.app.toast(f"手机没响应：{m}", "err")),
        )

    def _phone_broadcast(self, act: str, done=None, **kw) -> None:
        parts = [f"am broadcast -a com.yingchuang.cast.PHONE --es act {act}"]
        if "on" in kw:
            parts.append("--ez on true" if kw["on"] else "--ez on false")
        for key in ("panel", "text", "url"):
            if kw.get(key):
                safe = str(kw[key]).replace("'", "").replace('"', "")
                parts.append(f"--es {key} '{safe}'")
        cmd = "; ".join(parts)

        def ok(_o: str) -> None:
            if done is not None:
                done({"ok": True})
            else:
                self._phone_reply({"ok": True})

        self._shell(cmd, ok)

    def _phone_reply(self, msg) -> None:
        if msg.get("ok"):
            return
        if msg.get("msg"):
            self.app.toast(str(msg.get("msg")), "err")
        if msg.get("need") == "accessibility":
            self._phone("settings", panel="accessibility")

    def _toggle_torch(self) -> None:
        want = not self.tg_torch.is_on()

        def done(msg) -> None:
            if msg.get("ok"):
                self.tg_torch.set_on(want)
                self.tg_torch.set_locked(False)
                return
            self.tg_torch.set_on(not want)
            self._phone_reply(msg)

        self._phone("torch", done, on=want)

    def _build_phone_card(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 14), spacing=10)

        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("手机控制")
        t.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; font-weight: 600; letter-spacing: .4px;")
        head.addWidget(t)
        head.addStretch(1)
        link = QLabel("声音与显示")
        link.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        head.addWidget(link)
        card.body.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(5)
        self.tg_dnd = ToggleTile("moon", "勿扰")
        self.tg_torch = ToggleTile("flashlight", "手电筒")
        self.tg_wifi = ToggleTile("wifi", "Wi-Fi")
        self.tg_bt = ToggleTile("bluetooth", "蓝牙")
        self.tg_ap = ToggleTile("hotspot", "热点")

        self.tg_dnd.clicked.connect(self._toggle_dnd)
        self.tg_torch.clicked.connect(self._toggle_torch)
        self.tg_wifi.clicked.connect(self._toggle_wifi)
        self.tg_bt.clicked.connect(self._toggle_bt)
        self.tg_ap.clicked.connect(self._toggle_hotspot)

        for tile in (self.tg_dnd, self.tg_torch, self.tg_wifi, self.tg_bt, self.tg_ap):
            row.addWidget(tile, 1)
        card.body.addLayout(row)

        card.body.addWidget(HLine())

        self.row_speaker = SwitchRow("speaker", "手机作为扬声器", False)
        self.row_play_phone = SwitchRow("music", "在手机上播放", False)
        self.row_play_pc = SwitchRow("volume", "在此电脑上播放手机声音", CFG.perm("audio"))
        self.row_speaker.switch.toggled.connect(self.app.set_phone_speaker)
        self.row_play_phone.switch.toggled.connect(self.app.set_phone_audio_local)
        self.row_play_pc.switch.toggled.connect(self.app.set_audio_permission)
        card.body.addWidget(self.row_speaker)
        card.body.addWidget(self.row_play_phone)
        card.body.addWidget(self.row_play_pc)

        vol = QHBoxLayout()
        vol.setSpacing(8)
        vol.addSpacing(4)
        self.slider_vol2 = QSlider(Qt.Horizontal)
        self.slider_vol2.setRange(0, 100)
        self.slider_vol2.setValue(CFG.audio_volume)
        self.slider_vol2.valueChanged.connect(self.app.set_volume)
        vol.addWidget(self.slider_vol2, 1)
        self.vol_value2 = _mono(f"{CFG.audio_volume}%", 11, TEXT3)
        self.vol_value2.setFixedWidth(46)
        self.vol_value2.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        vol.addWidget(self.vol_value2)
        card.body.addLayout(vol)
        return card

    def _toggle_dnd(self) -> None:
        want = not self.tg_dnd.is_on()

        def done(msg) -> None:
            if msg.get("ok"):
                self.tg_dnd.set_on(want)
                self.tg_dnd.set_locked(False)
                return
            self.tg_dnd.set_on(not want)
            self._phone_reply(msg)

        if self._adb_ok():
            self.tg_dnd.set_on(want)
            self._shell("cmd notification set_dnd on" if want else "cmd notification set_dnd off")
        else:
            self._phone("dnd", done, on=want)

    def _toggle_wifi(self) -> None:
        want = not self.tg_wifi.is_on()
        if self._adb_ok():
            self.tg_wifi.set_on(want)
            self._shell("svc wifi enable" if want else "svc wifi disable")
        else:
            # 无线时只能把系统面板推到手机上，开关由用户点；别先把灯点亮
            self._phone("settings", self._after_panel, panel="wifi")
            self.app.toast("已请求手机打开 Wi-Fi 设置")

    def _toggle_bt(self) -> None:
        want = not self.tg_bt.is_on()
        if self._adb_ok():
            self.tg_bt.set_on(want)
            self._shell("svc bluetooth enable" if want else "svc bluetooth disable")
        else:
            self._phone("settings", self._after_panel, panel="bt")
            self.app.toast("已请求手机打开蓝牙设置")

    def _toggle_hotspot(self) -> None:
        self._phone("settings", self._after_panel, panel="hotspot")
        self.app.toast("已请求手机打开热点设置（Android 不允许第三方直接开关热点）")

    def _after_panel(self, msg) -> None:
        """面板类操作没有立即结果：失败就提示，成功就过一会儿重新读一次真实状态。"""
        if not (msg or {}).get("ok"):
            self._phone_reply(msg or {})
        for delay in (700, 2600, 6000):
            QTimer.singleShot(delay, self._refresh_phone_state)

    def _refresh_phone_state(self) -> None:
        if not self._adb_ok():
            server = getattr(self.app, "server", None)
            if server is not None and server.is_connected():
                self._phone("status", self._apply_phone_state, quiet=True)
            return
        cmd = (
            "settings get global wifi_on; "
            "settings get global bluetooth_on; "
            "settings get global zen_mode"
        )

        def done(out: str) -> None:
            parts = [p.strip() for p in (out or "").splitlines() if p.strip()]
            if len(parts) >= 1 and parts[0].isdigit():
                self.tg_wifi.set_on(parts[0] == "1")
            if len(parts) >= 2 and parts[1].isdigit():
                self.tg_bt.set_on(parts[1] == "1")
            if len(parts) >= 3 and parts[2].isdigit():
                self.tg_dnd.set_on(parts[2] not in ("0", ""))
            # 有线时也问一次手机端权限，锁才不会误判
            server = getattr(self.app, "server", None)
            if server is not None and server.is_connected():
                self._phone("status", self._apply_phone_state)
            else:
                self._sync_locks()

        bridge = getattr(self.app, "bridge", None)
        if bridge is not None:
            bridge.call(
                lambda: self.app.adb.shell(self._serial(), cmd, timeout=6),
                done,
                lambda _m: None,
            )

    def _poll_phone_state(self) -> None:
        if not self.isVisible():
            return
        # 没在投屏也可以问：手机端后台待命连着时，首页五个开关照样能显示真实状态
        if not getattr(self, "_connected", False):
            server = getattr(self.app, "server", None)
            if server is None or not server.is_connected():
                return
        self._refresh_phone_state()

    def _apply_phone_state(self, msg) -> None:
        st = (msg or {}).get("state") or {}
        if "wifi" in st:
            self.tg_wifi.set_on(bool(st.get("wifi")))
        if "bt" in st:
            self.tg_bt.set_on(bool(st.get("bt")))
        if "dnd" in st:
            self.tg_dnd.set_on(bool(st.get("dnd")))
        self._sync_locks((msg or {}).get("need") or {})

    def _sync_locks(self, need=None) -> None:
        """只有手机明确说「这个权限没给」才上锁；其余一律解锁。"""
        need = need or {}
        torch_locked = bool(need.get("camera"))
        self.tg_torch.set_locked(
            torch_locked,
            "手机上还没给相机权限，点一下会弹授权" if torch_locked else "",
        )
        dnd_locked = bool(need.get("dnd"))
        self.tg_dnd.set_locked(
            dnd_locked,
            "手机上还没给勿扰权限，点一下去开" if dnd_locked else "",
        )
        for tile in (self.tg_wifi, self.tg_bt, self.tg_ap):
            tile.set_locked(False)

    # ---- 相机
    def _build_camera_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cam_continue = QuickCard("camera", "接续相机")
        self.cam_webcam = QuickCard("video", "手机作为摄像头", lock="开发中")
        self.cam_continue.setToolTip("让已打开的手机 App 直接进入相机页，拍照保存在手机相册")
        self.cam_webcam.setToolTip(
            "电脑窗口预览可用；系统虚拟摄像头（Zoom / 微信 / OBS）正在开发中"
        )
        self.cam_continue.clicked.connect(self.app.open_phone_camera_page)
        self.cam_webcam.clicked.connect(lambda: self.app.start_phone_camera("back"))
        row.addWidget(self.cam_continue, 1)
        row.addWidget(self.cam_webcam, 1)
        return row

    # ---- 在手机上输入
    def _build_type_card(self) -> QFrame:
        card = _DashCard(pad=(14, 12, 14, 12), spacing=8)

        head = QHBoxLayout()
        head.setSpacing(9)
        badge = QFrame()
        badge.setFixedSize(34, 34)
        badge.setStyleSheet(
            "QFrame { background: #2B2418; border: 1px solid #443725; border-radius: 10px; }"
        )
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(0, 0, 0, 0)
        bi = QLabel()
        bi.setPixmap(icons.pixmap("keyboard", 18, ACCENT))
        bi.setAlignment(Qt.AlignCenter)
        bl.addWidget(bi)
        head.addWidget(badge, 0, Qt.AlignTop)

        tcol = QVBoxLayout()
        tcol.setSpacing(1)
        t = QLabel("在手机上输入")
        t.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 600;")
        tcol.addWidget(t)
        self.type_sub = QLabel("先在手机上点一下文本框，然后输入")
        self.type_sub.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        self.type_sub.hide()
        tcol.addWidget(self.type_sub)
        head.addLayout(tcol, 1)

        self.btn_type = QPushButton("开始")
        self.btn_type.setCursor(Qt.PointingHandCursor)
        self.btn_type.setFixedHeight(26)
        self.btn_type.clicked.connect(self._toggle_type_box)
        self._style_type_button(False)
        head.addWidget(self.btn_type, 0, Qt.AlignTop)
        card.body.addLayout(head)

        chip_row = QHBoxLayout()
        chip_row.setContentsMargins(0, 0, 0, 0)
        chip = QFrame()
        chip.setStyleSheet(
            "QFrame { background: #171C23; border: 1px solid #262E38; border-radius: 8px; }"
        )
        cl = QHBoxLayout(chip)
        cl.setContentsMargins(7, 2, 8, 2)
        cl.setSpacing(5)
        ci = QLabel()
        ci.setPixmap(icons.pixmap("sparkle", 10, TEXT3))
        cl.addWidget(ci)
        ct = QLabel("Assist")
        ct.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        cl.addWidget(ct)
        chip_row.addWidget(chip, 0, Qt.AlignLeft)
        chip_row.addStretch(1)
        card.body.addLayout(chip_row)

        self.type_row = QFrame()
        self.type_row.setObjectName("TypePanel")
        self.type_row.setStyleSheet(
            "QFrame#TypePanel { background: #11161C; border: 1px solid #3A332A; border-radius: 9px; }"
        )
        tr = QHBoxLayout(self.type_row)
        tr.setContentsMargins(10, 6, 6, 6)
        tr.setSpacing(8)

        tcol2 = QVBoxLayout()
        tcol2.setSpacing(1)
        self.type_input = _RemoteLineEdit()
        self.type_input.setFrame(False)
        self.type_input.setPlaceholderText("在此输入：按键将发送到手机…")
        self.type_input.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #DCE3EC;"
            " font-size: 12px; padding: 0; }"
        )
        self.type_input.returnPressed.connect(self._send_typed)
        self.type_input.delta.connect(self._on_type_delta)
        self.type_input.installEventFilter(self)
        tcol2.addWidget(self.type_input)
        hint = QLabel("Enter 发送 · Ctrl+V 粘贴 · Esc 停止")
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        tcol2.addWidget(hint)
        tr.addLayout(tcol2, 1)

        paste = QPushButton("粘贴")
        paste.setCursor(Qt.PointingHandCursor)
        paste.setIcon(icons.icon("clipboard", 12, TEXT2))
        paste.setFocusPolicy(Qt.NoFocus)
        paste.setFixedHeight(28)
        paste.setMinimumWidth(62)
        paste.setStyleSheet(
            f"QPushButton {{ background: #1B2028; border: 1px solid #303946; border-radius: 7px;"
            f" color: {TEXT2}; font-size: 10.5px; padding: 0 8px; }}"
            f"QPushButton:hover {{ background: #232A34; color: {TEXT}; border-color: #46515F; }}"
        )
        paste.clicked.connect(self._paste_to_type)
        tr.addWidget(paste, 0, Qt.AlignVCenter)

        self.type_row.hide()
        card.body.addWidget(self.type_row)
        return card

    def _style_type_button(self, on: bool) -> None:
        if on:
            self.btn_type.setText("停止")
            self.btn_type.setStyleSheet(
                "QPushButton { background: #35221E; border: 1px solid #4E302B; border-radius: 13px;"
                " min-height: 24px; max-height: 24px;"
                f" color: #E79086; font-size: 11.5px; font-weight: 600; padding: 0 12px; }}"
                "QPushButton:hover { background: #452A25; }"
            )
        else:
            self.btn_type.setText("开始")
            self.btn_type.setStyleSheet(
                f"QPushButton {{ background: {ACCENT}; border: none; border-radius: 13px;"
                " min-height: 26px; max-height: 26px;"
                " color: #1C1305; font-size: 11.5px; font-weight: 600; padding: 0 13px; }"
                f"QPushButton:hover {{ background: {ACCENT_HOVER}; }}"
            )
        # Qt 的全局 QSS 会用 min-height 把 fixedHeight 压回 20px；
        # 圆角大于半高时 Qt 会退化成直角，所以样式改完后重新钉住高度。
        self.btn_type.setFixedHeight(26)

    def _type_device_name(self) -> str:
        dev = getattr(self.app, "device", None)
        name = getattr(dev, "display_name", "") if dev is not None else ""
        return name or getattr(self.app, "serial", "") or "手机"

    def _update_type_hint(self) -> None:
        if not hasattr(self, "type_input"):
            return
        if self._ime_mode == "inactive":
            text = "先在手机设置里启用并选中「MirrorDeck 输入法」…"
        elif self._ime_mode == "no-target":
            text = "先在手机上点一下文本框，然后输入"
        elif self._ime_mode == "password":
            text = "这个密码框不允许电脑输入"
        elif self._ime_mode == "active":
            text = f"已接管：按键将发送到 {self._type_device_name()}…"
        else:
            text = "旧输入通道：按回车发送整段文字…"
        self.type_input.setPlaceholderText(text)

    def _query_ime_status(self, open_settings: bool = True) -> None:
        """问手机端输入法是否已选中、当前输入框能不能写。"""
        server = getattr(self.app, "server", None)
        if server is None or not server.is_connected():
            self._ime_ready = False
            self._ime_mode = "fallback"
            self._update_type_hint()
            return

        def done(msg) -> None:
            enabled = bool(msg.get("enabled", msg.get("active")))
            selected = bool(msg.get("selected", msg.get("active")))
            password = bool(msg.get("password"))
            ready = bool(msg.get("ready"))
            was_ready = self._ime_ready
            self._ime_ready = selected and not password
            if password:
                self._ime_mode = "password"
            elif not enabled or not selected:
                self._ime_mode = "inactive"
            elif not ready:
                self._ime_mode = "no-target"
            else:
                self._ime_mode = "active"
            self.type_input.setReadOnly(password)
            self._update_type_hint()
            # 状态查询回来之前已经敲进本地框的字，补发一次，避免前几个字丢掉。
            if self._ime_ready and not was_ready:
                pending = self.type_input.text()
                if pending:
                    self._send_ime("text", text=pending)
            if not selected:
                if open_settings:
                    self.app.toast(
                        "先在手机设置里启用并选中「MirrorDeck 输入法」"
                        if not enabled else "在手机输入法选择器里选中「MirrorDeck 输入法」",
                        "warn",
                    )
                    # 用户刚点「开始」，直接把手机带到输入法设置，少走一层菜单
                    self._phone("settings", panel="ime", quiet=True)
                # 从设置页返回时电脑并不知情，隔一会儿再问一次，选中后自动接管
                self._schedule_ime_recheck()

        self._phone("ime-status", done, quiet=True)

    def _schedule_ime_recheck(self) -> None:
        if self._ime_retry_pending:
            return
        self._ime_retry_pending = True
        QTimer.singleShot(2200, self._recheck_ime_status)

    def _recheck_ime_status(self) -> None:
        self._ime_retry_pending = False
        if not getattr(self, "type_row", None) or not self.type_row.isVisible():
            return
        # 只在“还没开启/没选中”时轮询；已接管或密码框都不需要再打扰手机
        if self._ime_mode == "inactive" and not self._ime_ready:
            self._query_ime_status(open_settings=False)

    def _on_type_delta(self, op: str, value: str) -> None:
        if not self._ime_ready:
            return
        if op == "text" and value:
            self._send_ime("text", text=value)
        elif op == "delete":
            self._send_ime("delete", count=int(value or "1"))

    def _send_ime(self, op: str, text: str = "", count: int = 1) -> None:
        """边打边发，不等回车；伴侣通道才走这条低延迟路径。"""
        server = getattr(self.app, "server", None)
        if server is None or not server.is_connected():
            return
        payload = {"t": "phone", "act": "ime", "op": op}
        if text:
            payload["text"] = text
        if op == "delete":
            payload["count"] = count
        try:
            server.send_json(payload)
        except Exception:
            pass

    def _toggle_type_box(self) -> None:
        on = not self.type_row.isVisible()
        self.type_row.setVisible(on)
        self.type_sub.setVisible(on)
        self._style_type_button(on)
        if on:
            self.type_input.reset_text()
            self._ime_ready = False
            self._ime_mode = "fallback"
            self._update_type_hint()
            self._query_ime_status()
            self.type_input.setFocus()
        else:
            self.type_input.reset_text()

    def _close_type_box(self) -> None:
        if self.type_row.isVisible():
            self._toggle_type_box()

    def _paste_to_type(self) -> None:
        text = QGuiApplication.clipboard().text()
        if not text:
            return
        self.type_input.setText(" ".join(text.splitlines()))
        self.type_input.setFocus()

    def _send_typed(self) -> None:
        text = self.type_input.text().strip()
        if self._ime_ready:
            if text:
                self._send_ime("enter")
            self.type_input.reset_text()
            return
        if not text:
            return
        if not self._adb_ok():
            self._phone(
                "type",
                lambda msg: self.app.toast(
                    "已经打到手机当前输入框" if msg.get("ok") else str(msg.get("msg") or "没找到输入框"),
                    "" if msg.get("ok") else "err",
                ),
                text=text,
            )
            self.type_input.reset_text()
            return
        # ADB 的 input text 只吃 ASCII，空格要写成 %s；中文走 ADBKeyboard 广播
        if all(ord(ch) < 128 for ch in text):
            self._shell(f"input text {text.replace(' ', '%s')}")
        else:
            b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
            self._shell(
                f"am broadcast -a ADB_INPUT_B64 --es msg {b64}",
                lambda _o: self.app.toast("已发给手机输入法（需要装 ADBKeyboard）"),
            )
        self.type_input.reset_text()

    # ---- 聊天
    def _build_chat_card(self) -> QFrame:
        card = _DashCard(pad=(16, 14, 16, 12), spacing=8)
        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("聊天")
        t.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px; font-weight: 600; letter-spacing: .4px;")
        head.addWidget(t)
        head.addStretch(1)
        btn_open = QPushButton("打开")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT2};"
            f" font-size: 11.5px; padding: 0; }}"
            f"QPushButton:hover {{ color: {ACCENT}; }}"
        )
        btn_open.clicked.connect(lambda: self.app.set_page("sms"))
        head.addWidget(btn_open)
        card.body.addLayout(head)

        self.chat_hint = _mute("连上手机后，这里显示最近的几条短信会话", 11)
        self.chat_hint.setWordWrap(True)
        card.body.addWidget(self.chat_hint)

        self.chat_host = QWidget()
        self.chat_col = QVBoxLayout(self.chat_host)
        self.chat_col.setContentsMargins(0, 0, 0, 0)
        self.chat_col.setSpacing(2)
        card.body.addWidget(self.chat_host)
        card.body.addStretch(1)
        self._chat_sig: tuple = ()
        return card

    def _load_chats(self) -> None:
        serial = self._serial()
        if not self._adb_ok() or not hasattr(self, "chat_host"):
            return
        bridge = getattr(self.app, "bridge", None)
        if bridge is None:
            return

        def done(rows) -> None:
            try:
                seen = {}
                for m in rows or []:
                    addr = getattr(m, "address", "") or ""
                    if addr and addr not in seen:
                        seen[addr] = m
                items = list(seen.values())[:3]
                sig = tuple((m.address, m.body[:24]) for m in items)
                if sig == self._chat_sig:
                    return
                self._chat_sig = sig
                while self.chat_col.count():
                    it = self.chat_col.takeAt(0)
                    w = it.widget()
                    if w is not None:
                        w.deleteLater()
                self.chat_hint.setVisible(not items)
                for m in items:
                    holder = QWidget()
                    hl = QHBoxLayout(holder)
                    hl.setContentsMargins(0, 4, 0, 4)
                    hl.setSpacing(9)
                    badge = QLabel((m.address or "?")[-2:])
                    badge.setFixedSize(28, 28)
                    badge.setAlignment(Qt.AlignCenter)
                    badge.setStyleSheet(
                        "QLabel { background: #222A34; border-radius: 14px; color: #AEB9C7;"
                        " font-size: 10px; }"
                    )
                    hl.addWidget(badge)
                    col = QVBoxLayout()
                    col.setSpacing(1)
                    name = QLabel(m.address or "未知号码")
                    name.setStyleSheet(f"color: {TEXT}; font-size: 11.5px;")
                    col.addWidget(name)
                    body = QLabel((m.body or "").replace("\n", " ")[:34])
                    body.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
                    col.addWidget(body)
                    hl.addLayout(col, 1)
                    when = QLabel(getattr(m, "time_text", "") or "")
                    when.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
                    hl.addWidget(when, 0, Qt.AlignTop)
                    holder.setCursor(Qt.PointingHandCursor)
                    holder.mouseReleaseEvent = lambda _e: self.app.set_page("sms")
                    self.chat_col.addWidget(holder)
            except Exception:
                pass

        bridge.call(lambda: self.app.adb.sms_inbox(serial, 60), done, lambda _m: None)

    # ---- 两个快捷动作
    def _send_clipboard(self) -> None:
        cb = QGuiApplication.clipboard()
        text = cb.text() if cb is not None else ""
        if not text:
            self.app.toast("电脑剪贴板是空的")
            return
        engine = getattr(self.app, "engine", "")
        if engine == "companion":
            server = getattr(self.app, "server", None)
            if server is None or not server.is_connected():
                self.app.toast("手机端连接已经断开，重新连一下再发送", "err")
                return
            server.send_clipboard(text)
            # 手动发送也算一次同步，避免轮询又重复推一遍
            if hasattr(self.app, "_last_clip"):
                self.app._last_clip = text
            self.app.toast("已把电脑剪贴板发送到手机")
            return
        if engine == "adb":
            # scrcpy 默认开剪贴板自动同步：把文字放进电脑剪贴板，手机那边就已经有了
            cb.setText(text)
            self.app.toast("已把电脑剪贴板同步到手机")
            return
        self.app.toast("先连上手机：数据线或扫码投屏都可以", "warn")

    def _find_phone(self) -> None:
        server = getattr(self.app, "server", None)
        if (server is None or not server.is_connected()) and not self._adb_ok():
            self.app.toast("手机端 App 没连上，先把投屏连起来", "err")
            return
        ringing = bool(getattr(self, "_ringing", False))
        if not ringing:
            self._ringing = True
            self._phone(
                "ring",
                lambda msg: self.app.toast(
                    "手机正在响铃，再点一次可停止" if msg.get("ok") else str(msg.get("msg") or "响铃失败"),
                    "" if msg.get("ok") else "err",
                ),
                on=True,
            )
            return
        self._ringing = False
        self._phone("ring", lambda _m: self.app.toast("已停止响铃"), on=False)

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

    def append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line[-160:])
        try:
            doc = self.log_view.document()
            while doc.blockCount() > 200:
                cursor = self.log_view.textCursor()
                cursor.movePosition(QTextCursor.MoveOperation.Start)
                cursor.select(QTextCursor.SelectionType.LineUnderCursor)
                cursor.removeSelectedText()
                cursor.deleteChar()
        except Exception:
            # 日志窗口只是辅助信息，绝不能因为裁剪旧行把整个投屏进程带崩
            pass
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
        res = {"native": "原生", "4k": "4K", "custom": f"{cfg.hd.custom_side}p"}.get(
            cfg.hd.resolution, cfg.hd.resolution
        )
        self.q_summary.setText(f"{res} · {cfg.hd.fps}fps · {cfg.hd.bitrate_mbps}M")
        self.q_summary.setToolTip(summary)
        side = max(0, {"native": 0, "4k": 3840, "1080p": 1920, "720p": 1280, "480p": 854}.get(cfg.hd.resolution, cfg.hd.custom_side))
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

        # 新首页这些控件也要跟着配置走
        sw2 = getattr(self, "slider_vol2", None)
        if sw2 is not None:
            sw2.blockSignals(True)
            sw2.setValue(cfg.audio_volume)
            sw2.blockSignals(False)
        if getattr(self, "vol_value2", None) is not None:
            self.vol_value2.setText(f"{cfg.audio_volume}%")
        if getattr(self, "row_play_pc", None) is not None:
            self.row_play_pc.switch.blockSignals(True)
            self.row_play_pc.switch.setChecked(cfg.perm("audio"))
            self.row_play_pc.switch.blockSignals(False)
        if getattr(self, "btn_pause", None) is not None:
            self._sync_notify_pause()
        self._refresh_phone_state()
        self._load_chats()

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
            # ADB/scrcpy 通道没有现成码率回传，先按当前画质配置把目标值显示出来；
            # 帧率稍后由 scrcpy --print-fps 的真实值覆盖。
            try:
                self.set_stats(
                    fps=float(CFG.hd.fps),
                    bitrate=int(CFG.hd.bitrate_mbps) * 1000,
                )
            except Exception:
                # 统计块还没建好时也不要影响连接流程
                pass
            self._refresh_phone_state()
            self._load_chats()
            self._update_type_hint()
        else:
            self.state_dot.set_color(TEXT3)
            self.state_text.setText("未连接")
            self.dev_name.setText("未连接")
            self.dev_sub.setText("等待设备")
            self.dev_chip.setText("未连接")
            self.dev_chip.set_tone("plain")
            self.phone_art.set_state(False)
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
            self._sync_locks()
            if hasattr(self, "type_row") and self.type_row.isVisible():
                self._toggle_type_box()
            self._ime_ready = False
            self._ime_mode = "fallback"
            if hasattr(self, "type_input"):
                self._update_type_hint()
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
        if obj is getattr(self, "type_input", None):
            if event.type() in (QEvent.KeyPress, QEvent.ShortcutOverride):
                if event.key() == Qt.Key_Escape:
                    self._close_type_box()
                    return True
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
