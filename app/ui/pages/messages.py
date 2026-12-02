"""短信页：左侧会话列表，右侧对话气泡，支持复制验证码。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeySequence, QPainter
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

from ...core.adb import SmsMessage
from ...settings import CFG
from .. import icons
from ..theme import ACCENT, BORDER, TEXT, TEXT2, TEXT3, mono_font
from ..widgets import Chip, ElidedLabel, EmptyState, HLine, IconButton
from .common import card, h3, mono, mute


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
        QGuiApplication.clipboard().setText(txt)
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
    def __init__(self, msg, outgoing: bool, app, maxw: int = 430, parent=None):
        super().__init__(parent)
        self.app = app
        self.msg = msg
        self.setObjectName("Bubble")
        bubble_bg = "#2B2419" if outgoing else "#1C222B"
        bubble_border = "#3E3323" if outgoing else "#252C36"
        self.setStyleSheet(
            f"QFrame#Bubble {{ background: {bubble_bg}; border: 1px solid {bubble_border};"
            " border-radius: 10px; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 10, 7)
        lay.setSpacing(4)
        text = SelectableLabel(msg.body or "(空消息)")
        text.setWordWrap(True)
        text.setStyleSheet(f"color: {TEXT if outgoing else '#E3E7EE'}; font-size: 13px;")
        width = text.fontMetrics().boundingRect(0, 0, maxw, 10000, Qt.TextWordWrap, msg.body or "").width()
        text.setFixedWidth(max(120, min(maxw, width + 6)))
        lay.addWidget(text)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addStretch(1)
        t = QLabel(msg.time_text)
        t.setFont(mono_font(10))
        t.setStyleSheet(f"color: {TEXT3};")
        foot.addWidget(t)
        cp = QPushButton("复制")
        cp.setCursor(Qt.PointingHandCursor)
        cp.setFixedHeight(20)
        cp.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3}; font-size: 11px; }}"
            f"QPushButton:hover {{ color: {ACCENT}; }}"
        )
        cp.clicked.connect(lambda: self.app.copy_text(msg.body, "短信内容已复制"))
        foot.addWidget(cp)
        lay.addLayout(foot)


class ThreadRow(QWidget):
    """会话行：号码 + 时间在上，摘要与条数在下，选中时左侧一条强调色。"""

    clicked = Signal(str)

    def __init__(self, address: str, snippet: str, time_text: str, count: int, parent=None, full_text: str = ""):
        super().__init__(parent)
        self.address = address
        self.full_text = full_text or snippet
        self._active = False
        self.setFixedHeight(58)
        self.setCursor(Qt.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 7)
        lay.setSpacing(8)
        box = QVBoxLayout()
        box.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.name = QLabel(address)
        self.name.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.name, 1)
        tm = QLabel(time_text)
        tm.setFont(mono_font(10))
        tm.setStyleSheet(f"color: {TEXT3};")
        tm.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top.addWidget(tm, 0)
        box.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.snip = ElidedLabel(snippet.replace("\n", " ") or "(空消息)", self, TEXT3, 12, mono=False)
        bottom.addWidget(self.snip, 1)
        if count > 1:
            badge = QLabel(str(count))
            badge.setFixedHeight(16)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                f"background: #232A34; color: {TEXT3}; border-radius: 8px; padding: 0 6px; font-size: 10px;"
            )
            bottom.addWidget(badge, 0)
        box.addLayout(bottom)
        lay.addLayout(box, 1)

    def set_active(self, on: bool) -> None:
        if on == self._active:
            return
        self._active = on
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self._active:
            p.fillRect(self.rect(), QColor("#20262F"))
            p.fillRect(0, 0, 2, self.height(), QColor(ACCENT))
        p.setPen(QColor(BORDER))
        p.drawLine(12, self.height() - 1, self.width() - 12, self.height() - 1)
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
            QGuiApplication.clipboard().setText(self.address)
        elif act is a_txt:
            QGuiApplication.clipboard().setText(self.full_text)


class SmsPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.threads: dict[str, list] = {}
        self.current = ""
        self.current_msgs: list = []
        self._rows: dict[str, ThreadRow] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # ---------------------------------------------------------- 内容区
        content = QWidget()
        cl = QHBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)
        self.content = content

        left, ll, _ = card(padding=(12, 12, 12, 8), spacing=8)
        left.setFixedWidth(312)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(h3("会话"))
        self.count_chip = Chip("—", "plain")
        head.addWidget(self.count_chip)
        head.addStretch(1)
        refresh = IconButton("refresh", "重新读取手机短信", 26, 14)
        refresh.clicked.connect(self.reload)
        head.addWidget(refresh)
        ll.addLayout(head)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索号码或内容")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        ll.addWidget(self.search)

        self.list = QListWidget()
        self.list.setSpacing(0)
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.currentRowChanged.connect(self._on_row)
        ll.addWidget(self.list, 1)
        ll.addWidget(mute("仅在本机读取，不上传任何内容", 11))
        cl.addWidget(left, 0)

        right, rl, _ = card(padding=(0, 0, 0, 0), spacing=0)
        head2 = QWidget()
        h2 = QHBoxLayout(head2)
        h2.setContentsMargins(16, 12, 12, 12)
        h2.setSpacing(8)
        self.thread_title = QLabel("选择一个会话")
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(14)
        f.setWeight(QFont.DemiBold)
        self.thread_title.setFont(f)
        h2.addWidget(self.thread_title)
        self.thread_chip = Chip("", "plain")
        self.thread_chip.hide()
        h2.addWidget(self.thread_chip)
        h2.addStretch(1)
        self.copy_btn = QPushButton("复制号码")
        self.copy_btn.setObjectName("Ghost")
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_number)
        self.copy_btn.setEnabled(False)
        h2.addWidget(self.copy_btn)
        self.copy_all_btn = QPushButton("复制全文")
        self.copy_all_btn.setCursor(Qt.PointingHandCursor)
        self.copy_all_btn.clicked.connect(self._copy_thread)
        self.copy_all_btn.setEnabled(False)
        h2.addWidget(self.copy_all_btn)
        rl.addWidget(head2)
        rl.addWidget(HLine())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.bubble_host = QWidget()
        self.bubble_lay = QVBoxLayout(self.bubble_host)
        self.bubble_lay.setContentsMargins(16, 14, 16, 14)
        self.bubble_lay.setSpacing(10)
        self.bubble_lay.addStretch(1)
        self.scroll.setWidget(self.bubble_host)
        rl.addWidget(self.scroll, 1)

        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 6, 16, 10)
        fl.setSpacing(6)
        fl.addWidget(mono("来源：手机短信收件箱", 11, TEXT3))
        fl.addStretch(1)
        self.status_label = mute("", 11)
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
            [("USB 连接", self.app.connect_usb), ("扫码配对", lambda: self.app.set_page("pair"))],
            idle_host,
            68,
        )
        il.addWidget(self.idle)
        self.stack.addWidget(idle_host)

        QTimer.singleShot(300, self.reload)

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
            self.stack.setCurrentWidget(self.gate_host)
            return
        src = self.app.media_source()
        if src is None:
            self.count_chip.setText("未连接")
            self.list.clear()
            self._rows.clear()
            self.stack.setCurrentWidget(self.idle_host)
            return
        self.stack.setCurrentWidget(self.content)
        self.status_label.setText("正在读取…")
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
        self._fill_list()
        self.status_label.setText(f"更新于 {__import__('time').strftime('%H:%M:%S')}")

    def _on_error(self, message: str) -> None:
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
            item.setSizeHint(QSize(0, 58))
            item.setData(Qt.UserRole, address)
            self.list.addItem(item)
            row = ThreadRow(address, last.body or "", last.time_text, len(msgs), full_text=last.body or "")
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
        for m in msgs:
            outgoing = m.read  # 简化：type=2 已在解析时置为 True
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
            holder.setLayout(row)
            self.bubble_lay.insertWidget(self.bubble_lay.count() - 1, holder)
        QTimer.singleShot(30, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def _clear_bubbles(self) -> None:
        while self.bubble_lay.count() > 1:
            item = self.bubble_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _show_hint(self, title: str, desc: str) -> None:
        self._clear_bubbles()
        hint = EmptyState("chat", title, desc, None, self.bubble_host, 60)
        self.bubble_lay.insertWidget(0, hint)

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
