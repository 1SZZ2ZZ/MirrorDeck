"""导航栏底部的设备入口：当前设备小圆片 + 参考项目同款的设备切换卡。

参考项目的位置与结构：导航栏最下方先是一颗圆形设备入口，点开后从导航栏右侧
弹出一张 280px 的卡，列出已配对设备，最后一行是「配对新的设备」。这里保留
同样的顺序和尺寸，只把配色换成 MirrorDeck 的深石墨底。
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, ACCENT_SOFT, BORDER, BORDER2, CARD, ELEV2, HOVER, OK, TEXT, TEXT2, TEXT3


def _font(px: int, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


class _Dot(QWidget):
    def __init__(self, online: bool, parent=None):
        super().__init__(parent)
        self._online = online
        self.setFixedSize(9, 9)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._online:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(OK))
            p.drawEllipse(QRectF(0, 0, 9, 9))
        else:
            p.setPen(QPen(QColor("#4A5361"), 1))
            p.setBrush(QColor("#20262F"))
            p.drawEllipse(QRectF(0.5, 0.5, 8, 8))
        p.end()


class DeviceChip(QWidget):
    """导航栏底部的当前设备：圆形图标 + 设备名，点开设备卡。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(60, 60)
        self.setCursor(Qt.PointingHandCursor)
        self._title = "未连接"
        self._online = False
        self._hover = False
        self._active = False

    def set_device(self, title: str, online: bool = False) -> None:
        self._title = title or "未连接"
        self._online = bool(online)
        self.update()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.update()

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(11, 2, 38, 38)
        p.setPen(QPen(QColor(ACCENT if self._active else (BORDER2 if self._hover else BORDER)), 1))
        p.setBrush(QColor(ACCENT_SOFT if self._active else (HOVER if self._hover else ELEV2)))
        p.drawEllipse(r)
        icon = icons.pixmap("phone", 18, ACCENT if self._active else (TEXT if self._online else TEXT2))
        dpr = icon.devicePixelRatio() or 1.0
        iw, ih = icon.width() / dpr, icon.height() / dpr
        p.drawPixmap(int(r.center().x() - iw / 2), int(r.center().y() - ih / 2), icon)

        # 状态点压在图标右下角，和参考项目一致。
        dot = QRectF(r.right() - 9, r.bottom() - 9, 9, 9)
        if self._online:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(OK))
        else:
            p.setPen(QPen(QColor(BORDER2), 1))
            p.setBrush(QColor("#20262F"))
        p.drawEllipse(dot)

        f = _font(10, QFont.DemiBold if self._online else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(TEXT2 if self._online else TEXT3))
        fm = QFontMetrics(f)
        text = fm.elidedText(self._title, Qt.ElideRight, self.width() - 2)
        p.drawText(QRectF(0, 43, self.width(), 14), Qt.AlignHCenter | Qt.AlignVCenter, text)
        p.end()


class _DeviceRow(QFrame):
    clicked = Signal()

    def __init__(self, title: str, subtitle: str, online: bool, selected: bool, parent=None):
        super().__init__(parent)
        self._hover = False
        self._selected = selected
        self.setFixedHeight(52)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_StyledBackground, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 14, 0)
        lay.setSpacing(10)

        icon = QLabel()
        icon.setFixedSize(24, 24)
        icon.setPixmap(icons.pixmap("phone", 19, ACCENT if selected else TEXT2))
        icon.setAlignment(Qt.AlignCenter)
        icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(icon)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        name = QLabel(title)
        name.setFont(_font(13, QFont.DemiBold if selected else QFont.Medium))
        name.setStyleSheet(f"color: {TEXT}; background: transparent;")
        name.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        sub = QLabel(subtitle)
        sub.setFont(_font(11))
        sub.setStyleSheet(f"color: {TEXT3}; background: transparent;")
        sub.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        col.addWidget(name)
        col.addWidget(sub)
        lay.addLayout(col, 1)

        lay.addWidget(_Dot(online), 0, Qt.AlignVCenter)
        self._apply()

    def _apply(self) -> None:
        if self._selected:
            bg = ACCENT_SOFT
            border = "transparent"
        elif self._hover:
            bg = HOVER
            border = "transparent"
        else:
            bg = "transparent"
            border = "transparent"
        self.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self._apply()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self._apply()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class _PairRow(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self.setFixedHeight(44)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_StyledBackground, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(12)
        icon = QLabel()
        icon.setFixedSize(20, 20)
        icon.setPixmap(icons.pixmap("plus", 17, TEXT2))
        icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(icon)
        text = QLabel("配对新的设备")
        text.setFont(_font(13))
        text.setStyleSheet(f"color: {TEXT}; background: transparent;")
        text.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(text, 1)
        self._apply()

    def _apply(self) -> None:
        self.setStyleSheet(
            "QFrame {{ background: {}; border: none; border-radius: 10px; }}".format(
                HOVER if self._hover else "transparent"
            )
        )

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self._apply()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self._apply()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class DeviceMenu(QWidget):
    """从导航栏右侧弹出的设备卡；点空白、Esc 关闭。"""

    picked = Signal(object)
    pair_requested = Signal()
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._anchor: QWidget | None = None
        self.hide()

        self.card = QFrame(self)
        self.card.setStyleSheet(
            f"QFrame {{ background: {CARD}; border: 1px solid {BORDER2}; border-radius: 14px; }}"
        )
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 150))
        self.card.setGraphicsEffect(shadow)

        self.card_lay = QVBoxLayout(self.card)
        self.card_lay.setContentsMargins(8, 8, 8, 8)
        self.card_lay.setSpacing(0)
        self.rows = QVBoxLayout()
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        self.card_lay.addLayout(self.rows)

        self.pair = _PairRow()
        self.pair.clicked.connect(self._pair)
        self.card_lay.addWidget(self.pair)

        esc = QShortcut(QKeySequence(Qt.Key_Escape), self)
        esc.setContext(Qt.WidgetWithChildrenShortcut)
        esc.activated.connect(self.close_menu)

    # ------------------------------------------------------------------ 开合
    def set_anchor_widget(self, widget: QWidget | None) -> None:
        """卡片底边对齐这颗按钮，而不是窗口底边。

        参考项目里「+」就在窗口最底部，所以两者是同一个位置；MirrorDeck 的
        「+」上方还留着设置入口，直接按窗口底边定位会让卡片多垂下去一截。
        """
        self._anchor = widget

    def open_for(
        self,
        records: list[Any],
        current_serial: str = "",
        online_serial: str = "",
    ) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        for rec in records[:6]:
            serial = str(getattr(rec, "serial", "") or "")
            name = str(getattr(rec, "name", "") or "未知设备")
            model = str(getattr(rec, "model", "") or "")
            online = bool(serial) and serial == online_serial
            title = model or name
            subtitle = name if model and name != model else getattr(rec, "last_seen_text", lambda: "")()
            row = _DeviceRow(title, subtitle, online, serial == current_serial)
            row.clicked.connect(lambda r=rec: self._pick(r))
            self.rows.addWidget(row)

        self.card.setFixedSize(280, 16 + min(len(records), 6) * 52 + 44)
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self._place()
        self.show()
        self.raise_()
        self.setFocus()

    def _place(self) -> None:
        bottom = self.height() - 18
        if self._anchor is not None and self.parentWidget() is not None:
            try:
                bottom = self._anchor.mapTo(
                    self.parentWidget(), QPoint(0, self._anchor.height())
                ).y()
            except RuntimeError:
                self._anchor = None
        self.card.move(84, max(8, bottom - self.card.height()))

    def close_menu(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        was_visible = self.isVisible()
        self.hide()
        if was_visible:
            self.closed.emit()

    def _pick(self, rec) -> None:
        self.close_menu()
        self.picked.emit(rec)

    def _pair(self) -> None:
        self.close_menu()
        self.pair_requested.emit()

    # ------------------------------------------------------------------ 事件
    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.parentWidget() and ev.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
            self._place()
        return False

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.close_menu()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        # 卡片自己的点击由子控件吃掉；落到这层的都是卡外。
        if not self.card.geometry().contains(e.position().toPoint()):
            self.close_menu()
        super().mousePressEvent(e)
