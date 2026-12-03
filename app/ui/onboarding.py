"""首次启动的引导：按参考项目 Walkthrough（6 步）重排，只放我们真有的功能。

结构照参考：顶部是分段进度条 +「跳过设置」，中间一块插画卡片、标题、
说明和内容卡，底部「返回 / 下一步」。内容按 MirrorDeck 的实际能力写：
投屏、通知 / 短信、文件与相册、媒体控制、二维码配对、权限、通知与自启。
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.pairing import lan_ip
from ..core import wintoast
from ..settings import CFG
from . import icons
from .qr import qr_pixmap
from .theme import ACCENT, ACCENT_HOVER, BORDER, OK, TEXT, TEXT2, TEXT3
from .widgets import ToggleSwitch

W, H = 1120, 720
COL = 640

ROW_QSS = (
    "QFrame#ObRow { background: #141A21; border: 1px solid #232B36; border-radius: 10px; }"
    "QFrame#ObRow:hover { border-color: #2C3644; }"
)
CARD_QSS = (
    "QFrame#ObCard { background: #121820; border: 1px solid #232B36; border-radius: 12px; }"
)


# ---------------------------------------------------------------- 插画
def _hex_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    for i in range(6):
        a = math.radians(60 * i)
        pt = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    return path


class HeroArt(QWidget):
    """参考项目那张插画卡：左边蜂窝 logo，右边一对设备 / 盾牌 / 勾。"""

    def __init__(self, variant: int = 0, parent=None):
        super().__init__(parent)
        self.variant = variant
        self.setFixedHeight(160)

    # ---------------------------------------------------------- 画小零件
    def _hex(self, p: QPainter, cx, cy, r, fill, stroke="#3A4553", width=1.4) -> None:
        p.setPen(QPen(QColor(stroke), width) if stroke else Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawPath(_hex_path(cx, cy, r))

    def _glyph(self, p: QPainter, name: str, cx, cy, size, color=TEXT2) -> None:
        pm = icons.pixmap(name, size, color)
        p.drawPixmap(int(cx - size / 2), int(cy - size / 2), pm)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        card = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setPen(QPen(QColor(BORDER), 1))
        p.setBrush(QColor("#121820"))
        p.drawRoundedRect(card, 14, 14)

        cy = h / 2
        # ---- 左：七宫格蜂窝，中间一颗点亮
        cx = w * 0.27
        r = 17.0
        dx, dy = r * 1.5, r * 0.866
        ring = [
            (-dx, -dy), (0, -2 * dy), (dx, -dy),
            (-dx, dy), (dx, dy), (0, 2 * dy),
        ]
        for ox, oy in ring:
            self._hex(p, cx + ox, cy + oy, r - 1.2, "#161D26")
        self._hex(p, cx, cy, r - 1.2, ACCENT, ACCENT)
        self._glyph(p, "cast", cx, cy, 14, "#201508")

        # ---- 分隔线
        p.setPen(QPen(QColor("#2A3341"), 1))
        p.drawLine(QPointF(w * 0.5, 28), QPointF(w * 0.5, h - 28))

        # ---- 右：按步骤换内容
        x1, x2 = w * 0.66, w * 0.87
        if self.variant == 1:
            mid = (x1 + x2) / 2
            for sx in (x1, x2):
                self._hex(p, sx, cy, 17, "#161D26")
                self._glyph(p, "check", sx, cy, 13, "#3A4553")
            self._hex(p, mid, cy, 30, "#1D2530")
            self._glyph(p, "shield", mid, cy, 26, ACCENT)
        elif self.variant == 2:
            p.setPen(QPen(QColor("#3A4553"), 2))
            p.drawLine(QPointF(x1 + 26, cy), QPointF(x2 - 26, cy))
            self._hex(p, x1, cy, 26, "#1D2530")
            self._glyph(p, "phone", x1, cy, 22, TEXT2)
            self._hex(p, x2, cy, 26, "#1D2530")
            self._glyph(p, "monitor", x2, cy, 22, TEXT2)
        elif self.variant == 3:
            xs = (w * 0.63, w * 0.75, w * 0.87)
            for i, x in enumerate(xs):
                on = i < 2
                self._hex(p, x, cy, 19, ACCENT if on else "#161D26", ACCENT if on else "#3A4553")
                self._glyph(p, "check", x, cy, 14, "#201508" if on else "#3A4553")
        elif self.variant == 4:
            self._hex(p, x1, cy, 22, "#1D2530")
            self._glyph(p, "bell", x1, cy, 18, TEXT2)
            self._hex(p, x2, cy, 22, "#1D2530")
            self._glyph(p, "sliders", x2, cy, 18, TEXT2)
        elif self.variant == 5:
            p.setPen(QPen(QColor("#3A4553"), 2))
            p.drawLine(QPointF(x1 + 24, cy), QPointF(x2 - 24, cy))
            self._hex(p, x1, cy, 24, "#1D2530", "#3A4553")
            self._glyph(p, "phone", x1, cy, 20, TEXT2)
            self._hex(p, (x1 + x2) / 2, cy, 24, ACCENT, ACCENT)
            self._glyph(p, "check", (x1 + x2) / 2, cy, 18, "#201508")
            self._hex(p, x2, cy, 24, "#1D2530", "#3A4553")
            self._glyph(p, "monitor", x2, cy, 20, TEXT2)
        else:
            p.setPen(QPen(QColor("#3A4553"), 2))
            p.drawLine(QPointF(x1 + 26, cy), QPointF(x2 - 26, cy))
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF((x1 + x2) / 2, cy), 3.2, 3.2)
            self._hex(p, x1, cy, 26, "#1D2530")
            self._glyph(p, "phone", x1, cy, 22, TEXT2)
            self._hex(p, x2, cy, 26, "#1D2530")
            self._glyph(p, "monitor", x2, cy, 22, TEXT2)
        p.end()


# ---------------------------------------------------------------- 小组件
def _label(text: str, size: float, color: str = TEXT, weight: int = 400, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setStyleSheet(
        f"color: {color}; font-size: {size}px; font-weight: {weight}; background: transparent;"
    )
    return lab


def _icon_tile(name: str, size: int = 34, color: str = ACCENT) -> QLabel:
    tile = QLabel()
    tile.setFixedSize(size, size)
    tile.setAlignment(Qt.AlignCenter)
    tile.setPixmap(icons.pixmap(name, 17, color))
    tile.setStyleSheet("background: #241E16; border-radius: 8px;")
    return tile


def _row(icon_name: str, title: str, desc: str, right: QWidget | None = None, pad: int = 11) -> QFrame:
    f = QFrame()
    f.setObjectName("ObRow")
    f.setStyleSheet(ROW_QSS)
    lay = QHBoxLayout(f)
    lay.setContentsMargins(13, pad, 13, pad)
    lay.setSpacing(12)
    lay.addWidget(_icon_tile(icon_name), 0, Qt.AlignVCenter)
    box = QVBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(3)
    box.addWidget(_label(title, 13, TEXT, 600))
    box.addWidget(_label(desc, 11.5, TEXT3, 400, wrap=True))
    lay.addLayout(box, 1)
    if right is not None:
        lay.addWidget(right, 0, Qt.AlignVCenter)
    return f


def _check_line(text: str, on: bool = True) -> QWidget:
    w = QWidget()
    w.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    ic = QLabel()
    ic.setFixedSize(14, 14)
    ic.setPixmap(icons.pixmap("check" if on else "lock", 13, OK if on else TEXT3))
    lay.addWidget(ic, 0, Qt.AlignVCenter)
    lay.addWidget(_label(text, 12.5, TEXT2 if on else TEXT3), 1)
    return w


class _Pill(QAbstractButton):
    """参考项目的胶囊按钮：整条圆角、文字加粗，前/后挂一个矢量箭头或勾。"""

    def __init__(self, text: str, kind: str = "ghost", lead: str = "none", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.lead = lead
        self._hover = False
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        self.setFont(f)
        self.setFixedHeight(32 if kind == "skip" else 44)

    def set_lead(self, lead: str) -> None:
        self.lead = lead
        self.update()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(self.text())
        w += 34 if self.kind == "skip" else 52
        if self.lead in ("left", "right", "check"):
            w += 20
        return QSize(w, self.height())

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
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        rad = h / 2
        if self.kind == "primary":
            bg = ACCENT_HOVER if self._hover else ACCENT
            border, fg = None, "#201508"
        elif self.kind == "skip":
            bg = "#2B3442" if self._hover else "#222A34"
            border, fg = None, "#C3CBD7"
        else:
            bg = "#2B3442" if self._hover else "#222A34"
            border, fg = "#313B49", "#D7DDE7"
        p.setBrush(QColor(bg))
        p.setPen(QPen(QColor(border), 1) if border else Qt.NoPen)
        p.drawRoundedRect(r, rad, rad)

        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text())
        lead_w = 11 if self.lead in ("left", "right", "check") else 0
        gap = 8 if lead_w else 0
        total = lead_w + gap + tw
        x = (w - total) / 2
        cy = h / 2

        p.setPen(QPen(QColor(fg), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.lead == "right":
            lx = x + tw + gap
            p.drawLine(QPointF(lx, cy - 5), QPointF(lx + 5.5, cy))
            p.drawLine(QPointF(lx + 5.5, cy), QPointF(lx, cy + 5))
        elif self.lead == "left":
            p.drawLine(QPointF(x + 5.5, cy - 5), QPointF(x, cy))
            p.drawLine(QPointF(x, cy), QPointF(x + 5.5, cy + 5))
        elif self.lead == "check":
            p.drawLine(QPointF(x, cy), QPointF(x + 4, cy + 4.5))
            p.drawLine(QPointF(x + 4, cy + 4.5), QPointF(x + 11, cy - 5))

        p.setPen(QColor(fg))
        p.setFont(self.font())
        tx = x if self.lead == "right" else x + lead_w + gap
        p.drawText(QRectF(tx, 0, tw + 1, h), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


def _link(text: str, icon: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedHeight(28)
    b.setStyleSheet(
        "QPushButton { background: #1E252F; color: #C6CDD8; border: 1px solid #2A3341;"
        " border-radius: 14px; padding: 0 12px; font-size: 11.5px; }"
        "QPushButton:hover { background: #26303C; }"
    )
    if icon:
        b.setIcon(icons.icon(icon, 13, TEXT2))
    return b


class _Segments(QWidget):
    def __init__(self, count: int, parent=None):
        super().__init__(parent)
        self.count = count
        self.index = 0
        self.setFixedHeight(6)

    def set_index(self, i: int) -> None:
        self.index = max(0, min(self.count - 1, i))
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        gap = 5.0
        n = self.count
        total = self.width() - gap * (n - 1)
        seg = total / n if n else 0
        for i in range(n):
            p.setBrush(QColor(ACCENT if i <= self.index else "#2A313C"))
            p.drawRoundedRect(QRectF(i * (seg + gap), 0, seg, 6), 3, 3)
        p.end()


# ---------------------------------------------------------------- 主浮层
class OnboardingOverlay(QWidget):
    """整窗浮层：直接盖在主窗口上面，不是另开一个对话框。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.step = 0
        self.setObjectName("Onboarding")
        self.setStyleSheet("QWidget#Onboarding { background: #0E1014; }")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setGeometry(app.rect())
        app.installEventFilter(self)
        self.setFocusPolicy(Qt.StrongFocus)

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 22)
        root.setSpacing(0)

        # ---------------- 顶部：进度 + 跳过
        top = QHBoxLayout()
        top.setSpacing(16)
        self.segments = _Segments(6)
        top.addWidget(self.segments, 1)
        self.skip_btn = _Pill("跳过设置", "skip")
        self.skip_btn.clicked.connect(self._skip)
        top.addWidget(self.skip_btn, 0, Qt.AlignVCenter)
        root.addLayout(top)

        # ---------------- 中间列
        mid = QHBoxLayout()
        mid.addStretch(1)
        col_host = QWidget()
        col_host.setFixedWidth(COL)
        self.col = QVBoxLayout(col_host)
        self.col.setContentsMargins(0, 92, 0, 0)
        self.col.setSpacing(0)

        self.hero = QStackedWidget()
        self.hero.setFixedHeight(160)
        for v in range(6):
            self.hero.addWidget(HeroArt(v))
        self.col.addWidget(self.hero)
        self.col.addSpacing(22)

        self.title = QLabel("欢迎使用 MirrorDeck")
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 24px; font-weight: 600;")
        self.col.addWidget(self.title)
        self.col.addSpacing(7)
        self.subtitle = _label("", 13, TEXT2, 400, wrap=True)
        self.subtitle.setFixedHeight(40)
        self.col.addWidget(self.subtitle)
        self.col.addSpacing(20)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_welcome())
        self.stack.addWidget(self._page_privacy())
        self.stack.addWidget(self._page_pair())
        self.stack.addWidget(self._page_share())
        self.stack.addWidget(self._page_options())
        self.stack.addWidget(self._page_done())
        self.col.addWidget(self.stack, 1)

        mid.addWidget(col_host)
        mid.addStretch(1)
        root.addLayout(mid, 1)

        # ---------------- 底部
        foot = QHBoxLayout()
        foot.setSpacing(12)
        self.back_btn = _Pill("返回", "ghost", "left")
        self.back_btn.clicked.connect(self._back)
        foot.addWidget(self.back_btn, 0, Qt.AlignVCenter)
        foot.addStretch(1)
        self.next_btn = _Pill("开始", "primary", "right")
        self.next_btn.clicked.connect(self._next)
        foot.addWidget(self.next_btn, 0, Qt.AlignVCenter)
        root.addSpacing(16)
        root.addLayout(foot)

        self._apply_step()

    # ------------------------------------------------------------ 固定覆盖
    def eventFilter(self, obj, ev):
        if obj is self.app and ev.type() in (QEvent.Resize, QEvent.Show):
            self.setGeometry(self.app.rect())
            self.raise_()
        return super().eventFilter(obj, ev)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.setGeometry(self.app.rect())
        self.raise_()
        self.setFocus()

    # ------------------------------------------------------------ 各页
    def _page_welcome(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        grid = QWidget()
        gl = QVBoxLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(12)
        items = [
            ("cast", "投屏", "手机画面、声音实时到电脑，最高 60fps。"),
            ("bell", "通知与短信", "手机通知弹在电脑上，短信直接看。"),
            ("transfer", "文件与相册", "两头互传文件，电脑上翻手机相册。"),
            ("music", "媒体控制", "播放、暂停、音量、快进，不用碰手机。"),
        ]
        for i in range(0, 4, 2):
            row = QHBoxLayout()
            row.setSpacing(12)
            for k in (i, i + 1):
                cell = _row(items[k][0], items[k][1], items[k][2], pad=14)
                cell.setMinimumHeight(86)
                row.addWidget(cell, 1)
            gl.addLayout(row)
        lay.addWidget(grid)
        lay.addWidget(
            _row("phone", "尚未配对手机", "可以现在就扫码，也可以稍后点导航底部的「+」再配。", pad=12)
        )
        lay.addStretch(1)
        return page

    def _page_privacy(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(
            _row("shield", "只在局域网内传输", "手机和电脑直连，画面、短信、相册都不经过任何服务器。")
        )
        lay.addWidget(
            _row("lock", "不需要账号", "打开就能用，没有注册、登录和在线激活。")
        )
        lay.addWidget(
            _row("sliders", "权限逐项可控", "通知、短信、相册、反向控制都能在「设置」里单独关掉。")
        )
        lay.addStretch(1)
        return page

    def _page_pair(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card = QFrame()
        card.setObjectName("ObCard")
        card.setStyleSheet(CARD_QSS)
        cl = QHBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(20)

        self.qr_tile = QFrame()
        self.qr_tile.setFixedSize(132, 132)
        self.qr_tile.setStyleSheet("QFrame { background: #FFFFFF; border-radius: 10px; }")
        ql = QVBoxLayout(self.qr_tile)
        ql.setContentsMargins(6, 6, 6, 6)
        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setFixedSize(120, 120)
        ql.addWidget(self.qr_label)
        cl.addWidget(self.qr_tile, 0, Qt.AlignTop)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        right.addWidget(_label("用手机扫描", 14, TEXT, 600))
        for i, text in enumerate(("在手机上打开 MirrorDeck", "点「扫码连接电脑」", "扫描这个二维码")):
            line = QWidget()
            ll = QHBoxLayout(line)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.setSpacing(7)
            num = QLabel(str(i + 1))
            num.setFixedSize(18, 18)
            num.setAlignment(Qt.AlignCenter)
            num.setStyleSheet(
                "background: #2A313C; color: #A7B0BD; border-radius: 9px;"
                " font-size: 10px; font-weight: 700;"
            )
            ll.addWidget(num, 0, Qt.AlignVCenter)
            ll.addWidget(_label(text, 12, TEXT2), 1)
            right.addWidget(line)
        self.qr_hint = _label("配对码 2:00 后自动刷新 · 仅本局域网有效", 11, TEXT3)
        right.addWidget(self.qr_hint)
        near = _link("改用就近配对", "wifi")
        near.clicked.connect(self._open_near)
        right.addWidget(near, 0, Qt.AlignLeft)
        right.addStretch(1)
        cl.addLayout(right, 1)
        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def _page_share(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(12)

        def panel(head: str, items, on: bool) -> QFrame:
            f = QFrame()
            f.setObjectName("ObCard")
            f.setStyleSheet(CARD_QSS)
            fl = QVBoxLayout(f)
            fl.setContentsMargins(16, 14, 16, 14)
            fl.setSpacing(9)
            h = QHBoxLayout()
            h.setSpacing(6)
            dot = QLabel()
            dot.setFixedSize(6, 6)
            dot.setStyleSheet(
                f"background: {ACCENT if on else TEXT3}; border-radius: 3px;"
            )
            h.addWidget(dot, 0, Qt.AlignVCenter)
            h.addWidget(_label(head, 13, TEXT, 600), 1)
            fl.addLayout(h)
            for t in items:
                fl.addWidget(_check_line(t, on))
            fl.addStretch(1)
            return f

        wl.addWidget(
            panel("默认开启", ["反向控制", "音频转发", "剪贴板同步"], True), 1
        )
        wl.addWidget(panel("开启前保持关闭", ["短信读取", "相册访问"], False), 1)
        lay.addWidget(wrap)
        lay.addWidget(_label("配对后可以在「设置 → 权限与隐私」里逐项修改。", 11, TEXT3))
        lay.addStretch(1)
        return page

    def _page_options(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.notify_state = _label("正在检查 Windows 通知…", 11.5, TEXT3)
        probe = _link("重新检测", "refresh")
        probe.clicked.connect(self._probe_notify)
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(_label("Windows 通知", 13, TEXT, 600))
        box.addWidget(self.notify_state)
        f = QFrame()
        f.setObjectName("ObRow")
        f.setStyleSheet(ROW_QSS)
        fl = QHBoxLayout(f)
        fl.setContentsMargins(13, 11, 13, 11)
        fl.setSpacing(12)
        fl.addWidget(_icon_tile("bell"), 0, Qt.AlignVCenter)
        fl.addLayout(box, 1)
        fl.addWidget(probe, 0, Qt.AlignVCenter)
        lay.addWidget(f)

        sw = ToggleSwitch(checked=bool(CFG.embed_window))

        def _toggle(on: bool) -> None:
            CFG.embed_window = bool(on)
            CFG.save()

        sw.toggled.connect(_toggle)
        lay.addWidget(
            _row(
                "monitor",
                "画面嵌进主窗口",
                "投屏画面直接贴在首页；关掉就开独立窗口，可以拖到任意位置。",
                sw,
            )
        )

        self.addr_state = _label(f"{lan_ip()}:{CFG.server_port}", 11.5, TEXT3)
        copy = _link("复制地址", "copy")
        copy.clicked.connect(self._copy_addr)
        abox = QVBoxLayout()
        abox.setContentsMargins(0, 0, 0, 0)
        abox.setSpacing(2)
        abox.addWidget(_label("局域网与端口", 13, TEXT, 600))
        abox.addWidget(self.addr_state)
        f2 = QFrame()
        f2.setObjectName("ObRow")
        f2.setStyleSheet(ROW_QSS)
        f2l = QHBoxLayout(f2)
        f2l.setContentsMargins(13, 11, 13, 11)
        f2l.setSpacing(12)
        f2l.addWidget(_icon_tile("wifi"), 0, Qt.AlignVCenter)
        f2l.addLayout(abox, 1)
        f2l.addWidget(copy, 0, Qt.AlignVCenter)
        lay.addWidget(f2)
        lay.addStretch(1)
        return page

    def _page_done(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(
            _row("qr", "随时可以点导航底部的「+」配对手机", "手机打开 MirrorDeck，扫码或点「附近的电脑」。")
        )
        lay.addWidget(
            _row(
                "keyboard",
                "常用快捷键",
                "空格 播放 / 暂停 · F 全屏 · Ctrl+S 快照 · Ctrl+J 追剧优化。",
            )
        )
        lay.addWidget(
            _row("bell", "通知在电脑上直接看", "手机通知会进 Windows 通知中心，点一下回到 MirrorDeck。")
        )
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------ 流程
    STEPS = (
        ("欢迎使用 MirrorDeck", "你的安卓手机和电脑，在局域网里直接协作。"),
        (
            "你的数据留在你的设备上",
            "没有账号，没有云服务器；配对、投屏、通知都在本地网络里完成。",
        ),
        (
            "配对手机和电脑",
            "用 MirrorDeck 安卓端扫码；同一 Wi-Fi 下也可以从「附近的电脑」里点这台电脑。",
        ),
        (
            "选择要共享的内容",
            "默认只开必要的几项；更敏感的权限，在你打开前一直关着。",
        ),
        ("可选设置", "几项快速检查，确保通知和局域网连接都正常。"),
        ("一切就绪", "之后随时可以从「设置 → 关于」重新打开这一页。"),
    )

    def _apply_step(self) -> None:
        title, sub = self.STEPS[self.step]
        self.title.setText(title)
        self.subtitle.setText(sub)
        self.hero.setCurrentIndex(self.step)
        self.stack.setCurrentIndex(self.step)
        self.segments.set_index(self.step)
        self.back_btn.setVisible(self.step > 0)
        last = self.step == len(self.STEPS) - 1
        self.next_btn.setText("完成" if last else ("开始" if self.step == 0 else "下一步"))
        self.next_btn.set_lead("check" if last else "right")
        if self.step == 2:
            self._fill_qr()
        if self.step == 4:
            self._probe_notify()

    def _fill_qr(self) -> None:
        try:
            srv = self.app.server
            if not srv._running:
                srv.start(CFG.server_port)
            self.qr_label.setPixmap(qr_pixmap(srv.qr_payload(), 120))
        except Exception:
            self.qr_hint.setText("配对服务没起来，稍后点导航底部的「+」重试")

    def _probe_notify(self) -> None:
        try:
            if not wintoast.init(""):
                self.notify_state.setText("Toast 接口没准备好，通知可能弹不出来。")
                self.notify_state.setStyleSheet(
                    f"color: {TEXT3}; font-size: 11.5px; background: transparent;"
                )
                return
            if not wintoast.os_enabled():
                self.notify_state.setText("Windows 里关掉了通知，去「设置 → 系统 → 通知」打开。")
                return
            if wintoast.dnd_active():
                self.notify_state.setText("当前是勿扰模式，横幅不会弹，通知中心仍会收到。")
                return
            self.notify_state.setText(
                "系统通知开关是开的；横幅还会受「勿扰 / 专注」影响，通知中心一定收得到。"
            )
        except Exception:
            self.notify_state.setText("检查失败，可以到「设置 → Windows 通知」里手动测试。")

    def _copy_addr(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(f"{lan_ip()}:{CFG.server_port}")
        self.app.toast("地址已复制", "ok")

    def _open_near(self) -> None:
        try:
            self.app.open_pairing()
            self.app.pair_page._show_near(True)
        finally:
            self._finish()

    def _back(self) -> None:
        if self.step > 0:
            self.step -= 1
            self._apply_step()

    def _next(self) -> None:
        if self.step >= len(self.STEPS) - 1:
            self._finish()
            return
        self.step += 1
        self._apply_step()

    def _finish(self) -> None:
        CFG.onboarded = True
        CFG.save()
        self.hide()
        self.deleteLater()
        self.app.setFocus()

    def _skip(self) -> None:
        self._finish()
