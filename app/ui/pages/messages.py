"""短信页：左侧会话列表，右侧对话气泡，支持复制验证码。"""
from __future__ import annotations

import datetime as _dt

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core import winclip
from ...core.adb import SmsMessage
from ...settings import CFG
from .. import icons
from ..theme import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_SOFT,
    BG,
    BORDER,
    BORDER2,
    CARD,
    ELEV,
    ELEV2,
    HOVER,
    INSET,
    TEXT,
    TEXT2,
    TEXT3,
    mono_font,
)
from ..widgets import ElidedLabel, EmptyState, IconButton
from .common import LoadingOverlay, mono, mute

# 布局参考暖白稿，但颜色必须留在 MirrorDeck 自己的深石墨 + 铜金体系里。
PAGE_BG = BG
PANEL_BG = CARD
PANEL_SOFT = ELEV
ROW_ACTIVE = HOVER
INK = TEXT
MUTED = TEXT2
LINE = BORDER
GOLD = ACCENT
BUBBLE_IN = ELEV
BUBBLE_OUT = ACCENT_SOFT


class SelectableLabel(QLabel):
    """短信正文：可以拖选任意片段，Ctrl+C 复制，右键也有菜单。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setCursor(Qt.IBeamCursor)

    def keyPressEvent(self, e) -> None:
        if e.matches(QKeySequence.Copy):
            self.copy_selection()
            return
        if e.matches(QKeySequence.SelectAll):
            self.setSelection(0, len(self.text()))
            return
        super().keyPressEvent(e)

    def copy_selection(self) -> str:
        txt = self.selectedText() or self.text()
        try:
            if not (winclip.available() and winclip.set_text(txt)):
                QGuiApplication.clipboard().setText(txt)
        except Exception:
            pass
        return txt

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        act_copy = menu.addAction("复制所选" if self.hasSelectedText() else "复制这条")
        act_all = menu.addAction("全选")
        act = menu.exec(e.globalPos())
        if act is act_copy:
            self.copy_selection()
        elif act is act_all:
            self.setSelection(0, len(self.text()))


class Bubble(QFrame):
    def __init__(self, msg, outgoing: bool, app, maxw: int = 520, parent=None):
        super().__init__(parent)
        self.app = app
        self.msg = msg
        self.setObjectName("Bubble")
        bubble_bg = BUBBLE_OUT if outgoing else BUBBLE_IN
        bubble_border = BORDER2 if outgoing else BORDER
        self.setStyleSheet(
            f"QFrame#Bubble {{ background: {bubble_bg}; border: 1px solid {bubble_border};"
            " border-radius: 16px; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 11, 12, 8)
        lay.setSpacing(5)
        text = SelectableLabel(msg.body or "(空消息)")
        text.setWordWrap(True)
        text.setStyleSheet(f"color: {INK}; font-size: 13px; background: transparent;")
        width = text.fontMetrics().boundingRect(0, 0, maxw, 10000, Qt.TextWordWrap, msg.body or "").width()
        text.setFixedWidth(max(130, min(maxw, width + 8)))
        lay.addWidget(text)

        foot = QHBoxLayout()
        foot.setSpacing(7)
        foot.addStretch(1)
        t = QLabel(msg.time_text[-5:] if len(msg.time_text) >= 5 else msg.time_text)
        t.setFont(mono_font(10))
        t.setStyleSheet(f"color: {MUTED}; background: transparent;")
        foot.addWidget(t)
        cp = QPushButton("复制")
        cp.setCursor(Qt.PointingHandCursor)
        cp.setFixedHeight(20)
        cp.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {MUTED}; font-size: 11px; }}"
            f"QPushButton:hover {{ color: {GOLD}; }}"
        )
        cp.clicked.connect(lambda: self.app.copy_text(msg.body, "短信内容已复制"))
        foot.addWidget(cp)
        lay.addLayout(foot)


class Avatar(QWidget):
    """参考图里的圆头像：不依赖图片，画一个简单的人形剪影。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(BORDER2), 1))
        p.setBrush(QColor(ELEV2))
        p.drawEllipse(0.5, 0.5, 43, 43)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TEXT3))
        p.drawEllipse(QPointF(22, 16.5), 5.2, 5.2)
        p.drawRoundedRect(12.5, 25, 19, 12, 9, 9)
        p.end()


class ThreadRow(QWidget):
    """会话行：头像 + 号码 + 时间，摘要与条数在下，选中时整行圆角高亮。"""

    clicked = Signal(str)

    def __init__(self, address: str, snippet: str, time_text: str, count: int, parent=None, full_text: str = ""):
        super().__init__(parent)
        self.address = address
        self.full_text = full_text or snippet
        self._active = False
        self._hover = False
        self.setFixedHeight(74)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 14, 7)
        lay.setSpacing(11)

        avatar = Avatar(self)
        lay.addWidget(avatar, 0)

        box = QVBoxLayout()
        box.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.name = QLabel(address)
        self.name.setStyleSheet(f"color: {INK}; font-size: 14px; font-weight: 600; background: transparent;")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.name, 1)
        tm = QLabel(time_text)
        tm.setFont(mono_font(10))
        tm.setStyleSheet(f"color: {MUTED}; background: transparent;")
        tm.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top.addWidget(tm, 0)
        box.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(7)
        self.snip = ElidedLabel(snippet.replace("\n", " ") or "(空消息)", self, MUTED, 12, mono=False)
        self.snip.setStyleSheet(f"color: {MUTED}; background: transparent;")
        bottom.addWidget(self.snip, 1)
        if count > 1:
            badge = QLabel(str(count))
            badge.setFixedHeight(17)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                f"background: {ACCENT_SOFT}; color: {ACCENT}; border-radius: 8px; padding: 0 6px; font-size: 10px;"
            )
            bottom.addWidget(badge, 0)
        box.addLayout(bottom)
        lay.addLayout(box, 1)

    def set_active(self, on: bool) -> None:
        if on == self._active:
            return
        self._active = on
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
        if self._active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ROW_ACTIVE))
            p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 14, 14)
        elif self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ELEV))
            p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 14, 14)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.address)
        super().mousePressEvent(e)

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        a_num = menu.addAction("复制号码")
        a_txt = menu.addAction("复制这条短信")
        act = menu.exec(e.globalPos())
        if act is a_num:
            self._copy(self.address)
        elif act is a_txt:
            self._copy(self.full_text)

    @staticmethod
    def _copy(text: str) -> None:
        try:
            if not (winclip.available() and winclip.set_text(text)):
                QGuiApplication.clipboard().setText(text)
        except Exception:
            pass


class SmsPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.threads: dict[str, list] = {}
        self.current = ""
        self.current_msgs: list = []
        self._rows: dict[str, ThreadRow] = {}
        self._hint_widget: QWidget | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        self.setObjectName("SmsPage")
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setStyleSheet(
            f"QLabel#H2 {{ color: {INK}; font-size: 18px; font-weight: 600; }}"
            f"QLabel#Mute {{ color: {MUTED}; }}"
            f"QPushButton#Primary {{ background: {GOLD}; color: #2B2318; border: none;"
            " border-radius: 9px; padding: 8px 15px; font-weight: 600; }"
            f"QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}"
        )

        page_head = QHBoxLayout()
        page_head.setSpacing(10)
        title = QLabel("消息")
        title.setStyleSheet(f"color: {INK}; font-size: 26px; font-weight: 700;")
        page_head.addWidget(title)
        sub = QLabel("手机短信收件箱")
        sub.setStyleSheet(f"color: {MUTED}; font-size: 12px; padding-top: 7px;")
        page_head.addWidget(sub)
        page_head.addStretch(1)
        root.addLayout(page_head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # ---------------------------------------------------------- 内容区
        content = QWidget()
        cl = QHBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(16)
        self.content = content

        left = QFrame()
        left.setObjectName("SmsPanel")
        left.setStyleSheet(
            f"QFrame#SmsPanel {{ background: {PANEL_BG}; border: 1px solid {LINE};"
            " border-radius: 18px; }}"
        )
        left.setFixedWidth(372)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 15, 16, 11)
        ll.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        conv = QLabel("会话")
        conv.setStyleSheet(f"color: {INK}; font-size: 18px; font-weight: 700;")
        head.addWidget(conv)
        self.count_chip = QLabel("—")
        self.count_chip.setFixedHeight(22)
        self.count_chip.setAlignment(Qt.AlignCenter)
        self.count_chip.setStyleSheet(
            f"background: {PANEL_SOFT}; color: {MUTED}; border-radius: 11px;"
            " padding: 0 8px; font-size: 11px;"
        )
        head.addWidget(self.count_chip)
        head.addStretch(1)
        refresh = IconButton("refresh", "重新读取手机短信", 28, 14)
        refresh.set_tint(MUTED)
        refresh.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 8px; }"
            f"QPushButton:hover {{ background: {PANEL_SOFT}; }}"
        )
        refresh.clicked.connect(self.reload)
        head.addWidget(refresh)
        ll.addLayout(head)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(36)
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {PANEL_SOFT}; border: 1px solid {LINE}; border-radius: 18px;"
            f" padding: 0 15px; color: {INK}; selection-background-color: #3C5372; selection-color: #FFFFFF; }}"
            f"QLineEdit:focus {{ border-color: {ACCENT}; }}"
        )
        self.search.textChanged.connect(self._apply_filter)
        ll.addWidget(self.search)

        self.list = QListWidget()
        self.list.setSpacing(3)
        self.list.setUniformItemSizes(True)
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; border: none; }"
            "QListWidget::item:selected { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 2px; }"
            "QScrollBar::handle:vertical { background: #2C333E; border-radius: 3px; min-height: 26px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.list.currentRowChanged.connect(self._on_row)
        ll.addWidget(self.list, 1)
        ll.addWidget(mute("仅在本机读取，不上传任何内容", 11, MUTED))
        cl.addWidget(left, 0)

        right = QFrame()
        right.setObjectName("SmsPanel")
        right.setStyleSheet(
            f"QFrame#SmsPanel {{ background: {PANEL_BG}; border: 1px solid {LINE};"
            " border-radius: 18px; }}"
        )
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        head2 = QWidget()
        h2 = QHBoxLayout(head2)
        h2.setContentsMargins(18, 13, 16, 13)
        h2.setSpacing(9)
        back = QLabel("‹")
        back.setStyleSheet(f"color: {GOLD}; font-size: 27px; font-weight: 600;")
        back.setFixedWidth(16)
        h2.addWidget(back)
        self.thread_title = QLabel("选择一个会话")
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(17)
        f.setWeight(QFont.DemiBold)
        self.thread_title.setFont(f)
        self.thread_title.setStyleSheet(f"color: {INK};")
        h2.addWidget(self.thread_title)
        self.thread_chip = QLabel("")
        self.thread_chip.setFixedHeight(20)
        self.thread_chip.setAlignment(Qt.AlignCenter)
        self.thread_chip.setStyleSheet(
            f"background: {PANEL_SOFT}; color: {MUTED}; border-radius: 10px;"
            " padding: 0 8px; font-size: 11px;"
        )
        self.thread_chip.hide()
        h2.addWidget(self.thread_chip)
        h2.addStretch(1)

        ghost = (
            f"QPushButton {{ background: transparent; border: 1px solid {LINE}; color: {MUTED};"
            " border-radius: 11px; padding: 4px 10px; font-size: 11px; }"
            f"QPushButton:hover {{ color: {INK}; border-color: {ACCENT}; background: {ELEV}; }}"
            f"QPushButton:disabled {{ color: {TEXT3}; }}"
        )
        self.copy_btn = QPushButton("复制号码")
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_number)
        self.copy_btn.setEnabled(False)
        self.copy_btn.setStyleSheet(ghost)
        h2.addWidget(self.copy_btn)
        self.copy_all_btn = QPushButton("复制全文")
        self.copy_all_btn.setCursor(Qt.PointingHandCursor)
        self.copy_all_btn.clicked.connect(self._copy_thread)
        self.copy_all_btn.setEnabled(False)
        self.copy_all_btn.setStyleSheet(ghost)
        h2.addWidget(self.copy_all_btn)
        rl.addWidget(head2)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background: {LINE};")
        rl.addWidget(divider)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 7px; margin: 2px; }"
            "QScrollBar::handle:vertical { background: #2C333E; border-radius: 3px; min-height: 28px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.bubble_host = QWidget()
        self.bubble_host.setStyleSheet("background: transparent;")
        self.bubble_lay = QVBoxLayout(self.bubble_host)
        self.bubble_lay.setContentsMargins(18, 16, 18, 16)
        self.bubble_lay.setSpacing(11)
        self.bubble_lay.addStretch(1)
        self.scroll.setWidget(self.bubble_host)
        rl.addWidget(self.scroll, 1)

        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(18, 6, 18, 13)
        fl.setSpacing(6)
        fl.addWidget(mono("来源：手机短信收件箱", 11, MUTED))
        fl.addStretch(1)
        self.status_label = mute("", 11, MUTED)
        fl.addWidget(self.status_label)
        rl.addWidget(foot)
        cl.addWidget(right, 1)

        self.stack.addWidget(content)

        # ------------------------------------------------------------ 权限门
        self.gate_host = QWidget()
        gate = self.gate_host
        gl = QVBoxLayout(gate)
        gl.setContentsMargins(0, 0, 0, 0)
        self.gate = EmptyState(
            "chat",
            "短信读取已关闭",
            "开启后可在电脑上浏览手机短信、一键复制验证码。数据只在本地流转，不会上传。",
            [("开启短信读取", self._enable)],
            gate,
            68,
        )
        gl.addWidget(self.gate)
        self.stack.addWidget(gate)

        # ------------------------------------------------------------ 未连接
        self.idle_host = QWidget()
        idle_host = self.idle_host
        il = QVBoxLayout(idle_host)
        il.setContentsMargins(0, 0, 0, 0)
        self.idle = EmptyState(
            "chat",
            "还没有连接设备",
            "连上手机后短信会同步到这里，验证码可以一键复制。",
            [("USB 连接", self.app.connect_usb), ("扫码配对", self.app.open_pairing)],
            idle_host,
            68,
        )
        il.addWidget(self.idle)
        self.stack.addWidget(idle_host)

        self.loading = LoadingOverlay(self, "正在加载消息…", top_inset=56)
        QTimer.singleShot(300, self.reload)

    # ------------------------------------------------------------ 深色底
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PAGE_BG))
        p.end()

    @staticmethod
    def _sec(ts: int) -> float:
        return ts / 1000.0 if ts > 10_000_000_000 else ts

    @classmethod
    def _list_time(cls, ts: int) -> str:
        """列表里的时间按参考图：今天只显示时:分，昨天/周几，再早显示日期。"""
        if not ts:
            return ""
        try:
            d = _dt.datetime.fromtimestamp(cls._sec(ts))
        except (OverflowError, OSError, ValueError):
            return ""
        today = _dt.date.today()
        if d.date() == today:
            return d.strftime("%H:%M")
        if d.date() == today - _dt.timedelta(days=1):
            return "昨天"
        if (today - d.date()).days < 7:
            return "周" + "一二三四五六日"[d.weekday()]
        return d.strftime("%m-%d")

    @staticmethod
    def _date_text(ts: int) -> str:
        if not ts:
            return ""
        try:
            # SmsMessage.date 是毫秒时间戳；有些通道会传秒，统一归一化。
            sec = ts / 1000.0 if ts > 10_000_000_000 else ts
            d = _dt.datetime.fromtimestamp(sec).date()
        except (OverflowError, OSError, ValueError):
            return ""
        today = _dt.date.today()
        if d == today:
            return "今天"
        if d == today - _dt.timedelta(days=1):
            return "昨天"
        names = "一二三四五六日"
        return f"{d.month}月{d.day}日 星期{names[d.weekday()]}"


    # ---------------------------------------------------------------- 实时推送
    def on_new_sms(self, raw: dict) -> None:
        """手机推来的新短信：合进会话列表，当前会话直接重排到最新一条。"""
        try:
            msg = SmsMessage(
                id=str(raw.get("id") or ""),
                address=str(raw.get("address") or "未知号码"),
                body=str(raw.get("body") or ""),
                date=int(raw.get("date") or 0),
                read=bool(raw.get("read", False)),
            )
        except (TypeError, ValueError):
            return
        if not msg.body:
            return
        if msg.id and any(m.id == msg.id for bucket in self.threads.values() for m in bucket):
            return
        if self.stack.currentWidget() is self.idle_host:
            self.stack.setCurrentWidget(self.content)
        if self._hint_widget is not None:
            self._drop_hint()
        addr = msg.address
        self.threads.setdefault(addr, []).insert(0, msg)
        total = sum(len(bucket) for bucket in self.threads.values())
        self.count_chip.setText(f"{total} 条")
        on_page = self.stack.currentWidget() is self.content
        self._fill_list()
        if on_page:
            if not self.current:
                self._select(addr)
            elif self.current == addr:
                QTimer.singleShot(30, self._scroll_bottom)
            self.status_label.setText("刚刚收到一条新短信")

    def _scroll_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ---------------------------------------------------------------- data
    def reload(self) -> None:
        if not CFG.perm("sms"):
            self.loading.hide_overlay()
            self.stack.setCurrentWidget(self.gate_host)
            return
        src = self.app.media_source()
        if src is None:
            self.loading.hide_overlay()
            connected = self.app.active_device() is not None
            self.count_chip.setText("准备中" if connected else "未连接")
            self.list.clear()
            self._rows.clear()
            self.current = ""
            self.thread_title.setText("选择一个会话")
            self.thread_chip.hide()
            self.copy_btn.setEnabled(False)
            self.copy_all_btn.setEnabled(False)
            self.stack.setCurrentWidget(self.content)
            if connected:
                self._show_hint(
                    "手机已连接，正在准备短信通道",
                    "短信会在通道就绪后自动出现；如果一直停在这里，改用数据线连接再试一次。",
                    [("重新读取", self.reload), ("改用数据线", self.app.connect_usb)],
                )
            else:
                self._show_hint(
                    "还没有连接设备",
                    "连上手机后短信会同步到这里，验证码可以一键复制。",
                    [("USB 连接", self.app.connect_usb), ("扫码配对", self.app.open_pairing)],
                )
            return
        self.stack.setCurrentWidget(self.content)
        self.status_label.setText("正在读取…")
        self.loading.show_overlay()
        self.app.async_call(
            lambda: src.sms_inbox(300),
            self._on_loaded,
            self._on_error,
        )

    def _on_loaded(self, messages) -> None:
        self.threads = {}
        for m in messages:
            self.threads.setdefault(m.address or "未知号码", []).append(m)
        self.count_chip.setText(f"{len(messages)} 条")
        # 手机连上后上一次的“未连接”提示必须撤掉，不能压在会话列表上面。
        if self._hint_widget is not None:
            self._drop_hint()
        self._fill_list()
        self.status_label.setText(f"更新于 {__import__('time').strftime('%H:%M:%S')}")
        self.loading.hide_overlay()

    def _on_error(self, message: str) -> None:
        self.loading.hide_overlay()
        self.status_label.setText("读取失败")
        self._show_hint("读取短信失败", message)

    def _fill_list(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        self._rows.clear()
        query = self.search.text().strip().lower()
        for address, msgs in sorted(self.threads.items(), key=lambda kv: kv[1][0].date, reverse=True):
            last = msgs[0]
            if query and query not in address.lower() and not any(query in m.body.lower() for m in msgs):
                continue
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 74))
            item.setData(Qt.UserRole, address)
            self.list.addItem(item)
            row = ThreadRow(address, last.body or "", self._list_time(last.date), len(msgs), full_text=last.body or "")
            row.clicked.connect(self._select)
            self.list.setItemWidget(item, row)
            self._rows[address] = row
        self.list.blockSignals(False)
        if self.current:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == self.current:
                    self.list.setCurrentRow(i)
                    break
        if self.list.count() == 0:
            self._show_hint("没有短信", "手机收件箱为空，或搜索没有命中")

    def _apply_filter(self) -> None:
        self._fill_list()

    def _select(self, address: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == address:
                self.list.setCurrentRow(i)
                return

    def _on_row(self, row: int) -> None:
        if row < 0:
            return
        item = self.list.item(row)
        if item is None:
            return
        address = item.data(Qt.UserRole)
        self.current = address
        self.thread_title.setText(address)
        self.copy_btn.setEnabled(True)
        self.copy_all_btn.setEnabled(True)
        msgs = self.threads.get(address, [])
        self.current_msgs = msgs
        self.thread_chip.setText(f"{len(msgs)} 条")
        self.thread_chip.show()
        for addr, w in self._rows.items():
            w.set_active(addr == address)
        self._render_bubbles(msgs)

    def _render_bubbles(self, msgs: list) -> None:
        self._clear_bubbles()
        vw = self.scroll.viewport().width()
        maxw = max(420, min(620, int((vw if vw > 200 else 900) * 0.66)))
        ordered = sorted(msgs, key=lambda m: getattr(m, "date", 0) or 0)
        last_day = ""
        for m in ordered:
            day = self._date_text(getattr(m, "date", 0) or 0)
            if day and day != last_day:
                last_day = day
                divider = QLabel(day)
                divider.setAlignment(Qt.AlignCenter)
                divider.setStyleSheet(f"color: {MUTED}; font-size: 11px; padding: 5px 0 2px 0;")
                self.bubble_lay.insertWidget(self.bubble_lay.count() - 1, divider)
            # 收件箱里的短信都是对方发来的，不再用 read 标记去猜左右。
            outgoing = False
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            bubble = Bubble(m, outgoing, self.app, maxw)
            if outgoing:
                row.addStretch(1)
                row.addWidget(bubble)
            else:
                row.addWidget(bubble)
                row.addStretch(1)
            holder = QWidget()
            holder.setStyleSheet("background: transparent;")
            holder.setLayout(row)
            self.bubble_lay.insertWidget(self.bubble_lay.count() - 1, holder)
        QTimer.singleShot(30, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def _drop_hint(self) -> None:
        """只撤掉空状态，不碰已经加载出来的短信气泡。"""
        hint = self._hint_widget
        if hint is None:
            return
        idx = self.bubble_lay.indexOf(hint)
        if idx >= 0:
            item = self.bubble_lay.takeAt(idx)
            if item and item.widget():
                item.widget().deleteLater()
        self._hint_widget = None

    def _clear_bubbles(self) -> None:
        while self.bubble_lay.count() > 1:
            item = self.bubble_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self._hint_widget = None

    def _show_hint(self, title: str, desc: str, actions=None) -> None:
        self._clear_bubbles()
        hint = EmptyState("chat", title, desc, actions, self.bubble_host, 60)
        # 上下各一条 stretch，让空状态落在右侧面板的正中间，而不是贴着顶部。
        self.bubble_lay.insertStretch(0, 1)
        self.bubble_lay.insertWidget(1, hint)
        self._hint_widget = hint

    # ------------------------------------------------------------- actions
    def _enable(self) -> None:
        CFG.set_perm("sms", True)
        self.app.refresh_permission_ui()
        self.reload()

    def _copy_number(self) -> None:
        if self.current:
            self.app.copy_text(self.current, "号码已复制")

    def _copy_thread(self) -> None:
        if not self.current_msgs:
            return
        lines = [f"{m.time_text}  {m.body}" for m in self.current_msgs]
        self.app.copy_text("\n".join(lines), f"已复制 {len(lines)} 条短信")
