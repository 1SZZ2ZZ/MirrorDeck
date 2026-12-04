"""通知历史：参考项目 HomePage 的 History Sheet。

标题、说明、搜索、只读列表、清空和完成，全部放在一张 560px 的居中卡片里。
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, ACCENT_HOVER, BORDER2, CARD, TEXT, TEXT2, TEXT3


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
        value = 0
    if value <= 0:
        return ""
    if value > 1e11:
        value /= 1000.0
    try:
        when = datetime.fromtimestamp(value)
    except (OSError, OverflowError, ValueError):
        return ""
    now = datetime.now()
    if when.date() == now.date():
        return when.strftime("%H:%M")
    if (now.date() - when.date()).days == 1:
        return "昨天 " + when.strftime("%H:%M")
    return when.strftime("%m-%d %H:%M")


class HistoryRow(QWidget):
    """一条历史通知：应用图标、应用·时间、标题、正文。"""

    def __init__(self, item: dict, icon: QPixmap | None, parent=None):
        super().__init__(parent)
        self.setObjectName("HistoryRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setStyleSheet(
            "QWidget#HistoryRow { background: transparent; border-radius: 9px; }"
            "QWidget#HistoryRow:hover { background: #1A2028; }"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 9, 4, 9)
        row.setSpacing(12)

        app = str(item.get("app") or "通知")
        badge = QLabel()
        badge.setFixedSize(28, 28)
        badge.setAlignment(Qt.AlignCenter)
        if icon is not None and not icon.isNull():
            badge.setPixmap(icon)
            badge.setStyleSheet("background: transparent; border-radius: 7px;")
        else:
            badge.setText(app[:1])
            badge.setStyleSheet(
                f"background: {_app_color(str(item.get('pkg') or app))}; border-radius: 7px;"
                " color: #FFFFFF; font-size: 12px; font-weight: 700;"
            )
        row.addWidget(badge, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(2)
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


class NotifHistoryDialog(QDialog):
    """参考项目通知历史 Sheet 的 Qt 版。"""

    def __init__(
        self,
        parent: QWidget,
        items: list[dict],
        icon_for: Callable[[str], QPixmap | None],
        on_clear: Callable[[], None],
    ):
        super().__init__(parent)
        self._host = parent.window()
        self._items = items
        self._icon_for = icon_for
        self._on_clear = on_clear
        self._rows: list[tuple[HistoryRow, str]] = []

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowModality(Qt.ApplicationModal)
        self.setFocusPolicy(Qt.StrongFocus)

        self._build()
        self._reload()

    # ------------------------------------------------------------- 外观
    def _build(self) -> None:
        self._card = QFrame(self)
        self._card.setObjectName("HistoryCard")
        self._card.setStyleSheet(
            f"QFrame#HistoryCard {{ background: {CARD}; border: 1px solid {BORDER2};"
            " border-radius: 18px; }}"
        )
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 150))
        self._card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("通知历史")
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 20px; font-weight: 600;")
        head.addWidget(self.title, 1)
        self.btn_clear = QPushButton("清空历史")
        self.btn_clear.setCursor(Qt.PointingHandCursor)
        self.btn_clear.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            " font-size: 11.5px; padding: 4px 2px; }}"
            f"QPushButton:hover {{ color: {TEXT}; }}"
        )
        self.btn_clear.clicked.connect(self._clear)
        head.addWidget(self.btn_clear, 0, Qt.AlignVCenter)
        lay.addLayout(head)

        self.subtitle = QLabel("")
        self.subtitle.setWordWrap(True)
        self.subtitle.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        lay.addWidget(self.subtitle)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索通知历史")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(40)
        self.search.addAction(icons.icon("search", 16, TEXT3), QLineEdit.LeadingPosition)
        self.search.setStyleSheet(
            "QLineEdit {"
            f" background: #12161C; border: 1px solid {BORDER2}; border-radius: 8px;"
            f" color: {TEXT}; font-size: 12.5px; padding: 0 12px;"
            " selection-background-color: #3A2F1F; selection-color: #F0D6AF;"
            "}"
            f"QLineEdit:focus {{ border: 1px solid {ACCENT}; }}"
        )
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 0; }"
            "QScrollBar::handle:vertical { background: #2B3441; border-radius: 3px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        self.list_host = QWidget()
        self.list_host.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(0)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_host)
        lay.addWidget(self.scroll, 1)

        self.empty_match = QLabel("")
        self.empty_match.setAlignment(Qt.AlignCenter)
        self.empty_match.setWordWrap(True)
        self.empty_match.setStyleSheet(f"color: {TEXT3}; font-size: 12px; padding: 18px 0;")
        lay.addWidget(self.empty_match)

        foot = QHBoxLayout()
        foot.addStretch(1)
        done = QPushButton("完成")
        done.setCursor(Qt.PointingHandCursor)
        done.setFixedHeight(34)
        done.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; border: none; border-radius: 8px;"
            " color: #1B1408; font-size: 12px; font-weight: 600; padding: 0 18px; }}"
            f"QPushButton:hover {{ background: {ACCENT_HOVER}; }}"
        )
        done.clicked.connect(self.accept)
        foot.addWidget(done)
        lay.addLayout(foot)

    # ------------------------------------------------------------- 数据
    def _reload(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        for item in self._items:
            icon = self._icon_for(str(item.get("pkg") or ""))
            row = HistoryRow(item, icon)
            self.list_layout.addWidget(row)
            hay = " ".join(
                str(item.get(k) or "") for k in ("app", "title", "text")
            ).lower()
            self._rows.append((row, hay))
        self.list_layout.addStretch(1)

        has_items = bool(self._items)
        self.btn_clear.setVisible(has_items)
        self.search.setVisible(has_items)
        self.scroll.setVisible(has_items)
        self.subtitle.setText(
            "最近收到的通知。" if has_items else "暂无最近通知。"
        )
        self._filter(self.search.text())
        QTimer.singleShot(0, self._sync_card)

    def _filter(self, text: str) -> None:
        query = (text or "").strip().lower()
        visible = 0
        for row, hay in self._rows:
            show = (not query) or (query in hay)
            row.setVisible(show)
            if show:
                visible += 1
        self.empty_match.setText(
            f"没有匹配“{text.strip()}”的通知。" if query and visible == 0 else ""
        )
        self.empty_match.setVisible(bool(query) and visible == 0)
        if self._items:
            self.scroll.setVisible(visible > 0)
        QTimer.singleShot(0, self._sync_card)

    def _clear(self) -> None:
        self._on_clear()
        self._items.clear()
        self.search.clear()
        self._reload()

    # ------------------------------------------------------------- 布局
    def _sync_card(self) -> None:
        if not self.isVisible():
            return
        w = max(360, min(560, self.width() - 48))
        self._card.setFixedWidth(w)
        # 列表高度跟随内容，但最多 360，避免一张卡片顶满整窗。
        if self.scroll.isVisible():
            visible = sum(1 for row, _ in self._rows if row.isVisible())
            self.scroll.setFixedHeight(min(max(visible * 70 + 10, 80), 360))
        self._card.adjustSize()
        ch = min(self._card.sizeHint().height(), self.height() - 56)
        self._card.setGeometry(
            (self.width() - w) // 2,
            (self.height() - ch) // 2,
            w,
            ch,
        )

    def _center(self) -> None:
        if self._host is None:
            return
        origin = self._host.mapToGlobal(QPoint(0, 0))
        self.setGeometry(QRect(origin, self._host.size()))
        QTimer.singleShot(0, self._sync_card)

    def showEvent(self, event) -> None:  # noqa: N802
        self._center()
        super().showEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._sync_card)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 150))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._card.geometry().contains(event.position().toPoint()):
            self.reject()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            if self.search.text():
                self.search.clear()
                event.accept()
                return
            self.reject()
            return
        super().keyPressEvent(event)
