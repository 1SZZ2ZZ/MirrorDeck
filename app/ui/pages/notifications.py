"""通知页：把手机当前通知集中到电脑上，支持搜索、复制、暂停弹窗和清除。

版式按参考项目 NotificationsPage.qml 的节奏重画：顶部标题与操作、搜索框、
居中通知卡片、应用图标和行内操作；底部空状态根据连接/权限情况给出入口。
"""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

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
    HOVER,
    TEXT,
    TEXT2,
    TEXT3,
)
from ..widgets import EmptyState, IconButton


_COLORS = ("#3B6EF6", "#E0574A", "#2F9E6B", "#C77B2C", "#7D5BE0", "#1E93A8", "#C2547E")


def _app_color(pkg: str) -> str:
    total = 0
    for ch in (pkg or "?"):
        total = (total * 131 + ord(ch)) & 0xFFFFFF
    return _COLORS[total % len(_COLORS)]


def _time_text(ts) -> str:
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value <= 0:
        return ""
    if value > 1e11:
        value /= 1000.0
    try:
        when = time.localtime(value)
    except (OSError, OverflowError, ValueError):
        return ""
    now = time.time()
    delta = max(0.0, now - value)
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{int(delta // 60)} 分钟前"
    if time.strftime("%Y-%m-%d", when) == time.strftime("%Y-%m-%d", time.localtime(now)):
        return time.strftime("%H:%M", when)
    yesterday = time.localtime(now - 86400)
    if time.strftime("%Y-%m-%d", when) == time.strftime("%Y-%m-%d", yesterday):
        return "昨天 " + time.strftime("%H:%M", when)
    return time.strftime("%m-%d", when)


class _NotificationRow(QFrame):
    """一条通知：应用图标、应用/时间、标题、正文，右侧行内操作。"""

    def __init__(
        self,
        item: dict,
        icon: QPixmap | None,
        on_copy: Callable[[dict], None],
        on_options: Callable[[dict], None],
        on_dismiss: Callable[[str], None],
        parent=None,
    ):
        super().__init__(parent)
        self.item = item
        self.key = str(item.get("key") or "")
        self.pkg = str(item.get("pkg") or "")
        self.setObjectName("NotifFeedRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setStyleSheet(
            "QFrame#NotifFeedRow { background: transparent; border: none; border-radius: 10px; }"
            "QFrame#NotifFeedRow:hover { background: #1A2028; }"
            "QFrame#NotifFeedRow QLabel { background: transparent; border: none; }"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 12, 8, 12)
        row.setSpacing(12)

        badge = QLabel()
        badge.setFixedSize(32, 32)
        badge.setAlignment(Qt.AlignCenter)
        self._set_badge(badge, icon, str(item.get("app") or "通知"))
        row.addWidget(badge, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(3)
        app = str(item.get("app") or "通知")
        meta = QLabel(" · ".join(x for x in (app, _time_text(item.get("ts"))) if x))
        meta.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        col.addWidget(meta)

        title = " ".join(str(item.get("title") or "").split())
        if title:
            lab_title = QLabel(title)
            lab_title.setWordWrap(True)
            lab_title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 500;")
            col.addWidget(lab_title)

        body = " ".join(str(item.get("text") or "").split())
        if body:
            lab_body = QLabel(body)
            lab_body.setWordWrap(True)
            lab_body.setStyleSheet(f"color: {TEXT2}; font-size: 11.5px;")
            col.addWidget(lab_body)

        row.addLayout(col, 1)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(0)
        copy = IconButton("copy", "复制通知内容", 28, 14)
        copy.clicked.connect(lambda: on_copy(item))
        actions.addWidget(copy)
        options = IconButton("more", "这个应用的通知选项", 28, 14)
        options.clicked.connect(lambda: on_options(item))
        actions.addWidget(options)
        dismiss = IconButton("close", "从电脑上移除这条通知", 28, 14)
        dismiss.clicked.connect(lambda: on_dismiss(self.key))
        actions.addWidget(dismiss)
        row.addLayout(actions, 0)
        row.setAlignment(actions, Qt.AlignTop)

    def _set_badge(self, label: QLabel, icon: QPixmap | None, app: str) -> None:
        if icon is not None and not icon.isNull():
            label.setPixmap(icon)
            label.setStyleSheet("background: transparent; border-radius: 8px;")
            return
        label.setText(app[:1])
        label.setStyleSheet(
            f"background: {_app_color(self.pkg or app)}; border-radius: 8px;"
            " color: #FFFFFF; font-size: 12px; font-weight: 700;"
        )


class NotificationsPage(QWidget):
    """首页通知卡的完整页面版。"""

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._base_items: list[dict] = []
        self._items: list[dict] = []
        self._rows: list[QWidget] = []
        self._empty: QWidget | None = None
        self._confirm = False
        self.setObjectName("NotificationsPage")
        self.setStyleSheet(
            f"QWidget#NotificationsPage {{ background: {BG}; }}"
            f"QLabel#NotifTitle {{ color: {TEXT}; font-size: 26px; font-weight: 700; }}"
            f"QLabel#NotifSub {{ color: {TEXT2}; font-size: 12px; }}"
        )
        self._build()
        self._render()
        self._clock = QTimer(self)
        self._clock.setInterval(60000)
        self._clock.timeout.connect(self._render)
        self._clock.start()

    # ------------------------------------------------------------- 外观
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(0)

        self.page_col = QWidget()
        self.page_col.setFixedWidth(860)
        self.page_col.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.col = QVBoxLayout(self.page_col)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(12)
        root.addWidget(self.page_col, 1, Qt.AlignHCenter)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("通知")
        title.setObjectName("NotifTitle")
        head.addWidget(title)
        sub = QLabel("手机通知会集中显示在这里")
        sub.setObjectName("NotifSub")
        sub.setStyleSheet(f"color: {TEXT2}; font-size: 12px; padding-top: 8px;")
        head.addWidget(sub)
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color: {TEXT3}; font-size: 11px; padding-top: 9px;")
        head.addWidget(self.count_label)
        head.addStretch(1)
        self.btn_pause = self._action_button("暂停弹窗", "bell", tonal=True)
        self.btn_pause.clicked.connect(self._toggle_pause)
        head.addWidget(self.btn_pause)
        self.btn_clear = self._text_button("全部清除", "close")
        self.btn_clear.clicked.connect(self._request_clear)
        head.addWidget(self.btn_clear)
        self.col.addLayout(head)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索通知")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(40)
        self.search.addAction(icons.icon("search", 16, TEXT3), QLineEdit.LeadingPosition)
        self.search.setStyleSheet(
            "QLineEdit {"
            f" background: #12161C; border: 1px solid {BORDER2}; border-radius: 9px;"
            f" color: {TEXT}; font-size: 12.5px; padding: 0 12px;"
            " selection-background-color: #3A2F1F; selection-color: #F0D6AF;"
            "}"
            f"QLineEdit:focus {{ border: 1px solid {ACCENT}; }}"
        )
        self.search.textChanged.connect(self._render)
        self.col.addWidget(self.search)

        self.confirm_bar = QFrame()
        self.confirm_bar.setObjectName("NotifConfirm")
        self.confirm_bar.setStyleSheet(
            f"QFrame#NotifConfirm {{ background: {ACCENT_SOFT}; border: 1px solid #5A4526;"
            " border-radius: 10px; }}"
        )
        cf = QHBoxLayout(self.confirm_bar)
        cf.setContentsMargins(12, 8, 8, 8)
        cf.setSpacing(8)
        tip = QLabel("清除所有通知？手机上也会一起清除。")
        tip.setStyleSheet(f"color: #E5C28D; font-size: 11.5px;")
        cf.addWidget(tip, 1)
        cancel = self._small_button("取消")
        cancel.clicked.connect(self._cancel_clear)
        cf.addWidget(cancel)
        yes = self._small_button("清除", primary=True)
        yes.clicked.connect(self._do_clear)
        cf.addWidget(yes)
        self.confirm_bar.hide()
        self.col.addWidget(self.confirm_bar)

        self.stack = QStackedWidget()
        self.col.addWidget(self.stack, 1)

        self.list_host = QWidget()
        self.list_host.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(0)
        self.list_layout.setAlignment(Qt.AlignTop)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 0; }"
            "QScrollBar::handle:vertical { background: #3A4452; border-radius: 4px; min-height: 28px; }"
            "QScrollBar::handle:vertical:hover { background: #4A5666; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        self.list_card = QFrame()
        self.list_card.setObjectName("NotifListCard")
        self.list_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.list_card.setStyleSheet(
            f"QFrame#NotifListCard {{ background: {CARD}; border: 1px solid {BORDER};"
            " border-radius: 15px; }}"
        )
        self.card_layout = QVBoxLayout(self.list_card)
        self.card_layout.setContentsMargins(8, 8, 8, 8)
        self.card_layout.setSpacing(2)
        self.list_layout.addWidget(self.list_card)
        self.list_scroll.setWidget(self.list_host)
        self.stack.addWidget(self.list_scroll)

        self.empty_host = QWidget()
        self.empty_layout = QVBoxLayout(self.empty_host)
        self.empty_layout.setContentsMargins(0, 0, 0, 0)
        self.empty_layout.addStretch(1)
        self.empty_layout.addStretch(1)
        self.stack.addWidget(self.empty_host)

    def _action_button(self, text: str, icon_name: str, tonal: bool = False) -> QPushButton:
        b = QPushButton("  " + text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(30)
        b.setIcon(icons.icon(icon_name, 14, ACCENT if tonal else TEXT2))
        b.setIconSize(QSize(14, 14))
        if tonal:
            b.setStyleSheet(
                f"QPushButton {{ background: {ACCENT_SOFT}; border: 1px solid #5A4526;"
                f" border-radius: 8px; color: {ACCENT}; font-size: 11.5px; font-weight: 600;"
                " padding: 0 11px; }"
                f"QPushButton:hover {{ background: #4A3A24; color: {ACCENT_HOVER}; }}"
            )
        else:
            b.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid {BORDER2};"
                f" border-radius: 8px; color: {TEXT2}; font-size: 11.5px;"
                " padding: 0 11px; }"
                f"QPushButton:hover {{ background: {HOVER}; color: {TEXT}; }}"
            )
        return b

    def _text_button(self, text: str, icon_name: str) -> QPushButton:
        b = QPushButton("  " + text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(30)
        b.setIcon(icons.icon(icon_name, 14, TEXT3))
        b.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            " font-size: 11.5px; padding: 0 7px; }"
            f"QPushButton:hover {{ color: {TEXT}; background: {HOVER}; border-radius: 7px; }}"
        )
        return b

    def _small_button(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(27)
        if primary:
            b.setStyleSheet(
                f"QPushButton {{ background: {ACCENT}; border: none; border-radius: 7px;"
                " color: #211708; font-size: 11px; font-weight: 600; padding: 0 13px; }"
                f"QPushButton:hover {{ background: {ACCENT_HOVER}; }}"
            )
        else:
            b.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid #5A4526;"
                " border-radius: 7px; color: #E5C28D; font-size: 11px; padding: 0 11px; }"
                "QPushButton:hover { background: #4A3A24; }"
            )
        return b

    # ------------------------------------------------------------- 数据
    def refresh(self) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is None:
            return
        self._base_items = list(cast.all_notifications())
        self._render()

    def _render(self, *_) -> None:
        query = self.search.text().strip().lower() if hasattr(self, "search") else ""
        items = []
        for item in self._base_items:
            hay = " ".join(
                str(item.get(k) or "") for k in ("app", "title", "text")
            ).lower()
            if not query or query in hay:
                items.append(item)
        self._items = items
        self._rebuild_rows()
        self._update_controls(query)
        connected = getattr(self.app, "active_device", lambda: None)() is not None
        if items:
            self.stack.setCurrentWidget(self.list_scroll)
            return
        self.stack.setCurrentWidget(self.empty_host)
        if query and self._base_items:
            self._show_empty(
                "没有匹配的通知",
                f"没有找到包含“{self.search.text().strip()}”的通知。",
                [("清除搜索", self._clear_search)],
            )
        elif not connected:
            self._show_empty(
                "还没有连接设备",
                "连上手机后，手机通知会集中出现在这里。",
                [("USB 连接", self.app.connect_usb), ("扫码配对", self.app.open_pairing)],
            )
        else:
            self._show_empty(
                "还没有通知",
                "手机来消息时，会在这里出现。若一直没有，请检查手机 App 的通知使用权。",
                [("刷新", self.refresh), ("打开通知设置", self._open_settings)],
            )

    def _rebuild_rows(self) -> None:
        while self.card_layout.count():
            item = self.card_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._rows = []
        cast = getattr(self.app, "cast_page", None)
        for idx, item in enumerate(self._items):
            icon = cast._icon_for(str(item.get("pkg") or "")) if cast is not None else None
            row = _NotificationRow(
                item,
                icon,
                on_copy=lambda it: self._copy(it),
                on_options=lambda it: self._options(it),
                on_dismiss=lambda key: self._dismiss(key),
            )
            self.card_layout.addWidget(row)
            self._rows.append(row)
            if idx < len(self._items) - 1:
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet(f"background: {BORDER}; border: none;")
                self.card_layout.addWidget(sep)
                self._rows.append(sep)
        if cast is not None:
            cast._ensure_icons([str(it.get("pkg") or "") for it in self._items])

    def _update_controls(self, query: str) -> None:
        has_items = bool(self._base_items)
        self.count_label.setText(f"{len(self._base_items)} 条" if has_items else "")
        self.search.setVisible(has_items or bool(query))
        self.btn_pause.setVisible(
            has_items or getattr(self.app, "active_device", lambda: None)() is not None
        )
        self.btn_clear.setVisible(has_items and not bool(query))
        self._sync_pause()
        if not has_items:
            self.confirm_bar.hide()
            self._confirm = False

    def _sync_pause(self) -> None:
        paused = not bool(CFG.notify_toast)
        self.btn_pause.setText("  恢复弹窗" if paused else "  暂停弹窗")
        self.btn_pause.setIcon(icons.icon("bell", 14, ACCENT if paused else TEXT2))
        if paused:
            self.btn_pause.setStyleSheet(
                f"QPushButton {{ background: {ACCENT_SOFT}; border: 1px solid #5A4526;"
                f" border-radius: 8px; color: {ACCENT}; font-size: 11.5px; font-weight: 600;"
                " padding: 0 11px; }"
                f"QPushButton:hover {{ background: #4A3A24; color: {ACCENT_HOVER}; }}"
            )
        else:
            self.btn_pause.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid {BORDER2};"
                f" border-radius: 8px; color: {TEXT2}; font-size: 11.5px;"
                " padding: 0 11px; }"
                f"QPushButton:hover {{ background: {HOVER}; color: {TEXT}; }}"
            )

    def _show_empty(self, title: str, desc: str, actions) -> None:
        if self._empty is not None:
            self.empty_layout.removeWidget(self._empty)
            self._empty.hide()
            self._empty.deleteLater()
        self._empty = EmptyState("bell", title, desc, actions, self.empty_host, 64)
        self.empty_layout.insertWidget(1, self._empty)

    # ------------------------------------------------------------- 操作
    def _toggle_pause(self) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is None:
            return
        cast._toggle_notify_pause()
        self._sync_pause()

    def _request_clear(self) -> None:
        if not self._base_items:
            return
        self._confirm = True
        self.confirm_bar.show()

    def _cancel_clear(self) -> None:
        self._confirm = False
        self.confirm_bar.hide()

    def _do_clear(self) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is not None:
            cast._clear_notifs()
        self._confirm = False
        self.confirm_bar.hide()

    def _copy(self, item: dict) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is not None:
            cast._copy_notif(item)

    def _options(self, item: dict) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is not None:
            cast._show_notif_options(item)

    def _dismiss(self, key: str) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is not None:
            cast._dismiss_notif(key)

    def _clear_search(self) -> None:
        self.search.clear()
        self.search.setFocus()

    def _open_settings(self) -> None:
        cast = getattr(self.app, "cast_page", None)
        if cast is not None:
            cast._open_notif_settings()
