"""单条通知的「更多」面板：复制、按应用设置通知行为。"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, ACCENT_HOVER, ACCENT_SOFT, BORDER2, CARD, TEXT, TEXT2, TEXT3

_RULES = (
    ("show", "显示"),
    ("quiet", "不弹出提示"),
    ("hidden", "隐藏"),
)


class Segmented(QWidget):
    """参考项目的三段选择器：一整块胶囊底，选中项浮一枚琥珀胶囊。"""

    changed = Signal(str)

    _HEIGHT = 34
    _INSET = 3
    _GAP = 2

    def __init__(self, value: str, parent=None):
        super().__init__(parent)
        self._value = value if value in ("show", "quiet", "hidden") else "show"
        self._hover = -1
        self._rects: list[QRect] = []
        self.setFixedHeight(self._HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        font = self.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Medium)
        self.setFont(font)
        self._recalc()
        self.set_value(self._value)

    def _recalc(self) -> None:
        fm = QFontMetrics(self.font())
        widths = [max(48, fm.horizontalAdvance(label) + 32) for _, label in _RULES]
        self._rects = []
        x = self._INSET
        inner_h = self._HEIGHT - self._INSET * 2
        for width in widths:
            self._rects.append(QRect(x, self._INSET, width, inner_h))
            x += width + self._GAP
        self.setFixedWidth(x - self._GAP + self._INSET)

    def value(self) -> str:
        return self._value

    def set_value(self, value: str, emit: bool = False) -> None:
        if value not in {k for k, _ in _RULES}:
            value = "show"
        changed = value != self._value
        self._value = value
        self.update()
        if emit and changed:
            self.changed.emit(value)

    def _index_at(self, pos: QPoint) -> int:
        for i, rect in enumerate(self._rects):
            if rect.contains(pos):
                return i
        return -1

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#2B3441"), 1))
        painter.setBrush(QColor("#101419"))
        painter.drawRoundedRect(outer, self._HEIGHT / 2, self._HEIGHT / 2)

        selected = next(
            (i for i, (key, _) in enumerate(_RULES) if key == self._value), -1
        )
        for i, (_, label) in enumerate(_RULES):
            rect = QRectF(self._rects[i])
            radius = rect.height() / 2
            if i == selected:
                painter.setPen(QPen(QColor("#5B4526"), 1))
                painter.setBrush(QColor(ACCENT_SOFT))
                painter.drawRoundedRect(rect, radius, radius)
            elif i == self._hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#1D242D"))
                painter.drawRoundedRect(rect, radius, radius)

            font = QFont(self.font())
            font.setWeight(
                QFont.Weight.DemiBold if i == selected else QFont.Weight.Medium
            )
            painter.setFont(font)
            color = ACCENT if i == selected else (TEXT if i == self._hover else TEXT2)
            painter.setPen(QColor(color))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hover = self._index_at(event.position().toPoint())
        if hover != self._hover:
            self._hover = hover
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._index_at(event.position().toPoint())
            if index >= 0:
                self.set_value(_RULES[index][0], emit=True)
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        keys = [key for key, _ in _RULES]
        try:
            index = keys.index(self._value)
        except ValueError:
            index = 0
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = -1 if event.key() == Qt.Key.Key_Left else 1
            self.set_value(keys[(index + step) % len(keys)], emit=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), self._HEIGHT)


class PillButton(QPushButton):
    """自绘胶囊按钮：不依赖 QSS 的原生边框，深色和琥珀两种样式保持一致。"""

    def __init__(
        self,
        text: str,
        variant: str = "tonal",
        icon_name: str = "",
        parent=None,
    ):
        super().__init__(text, parent)
        self._variant = variant
        self._hover = False
        self._icon = (
            icons.icon(icon_name, 14, TEXT2) if icon_name else None
        )
        self._icon_hover = (
            icons.icon(icon_name, 14, TEXT) if icon_name else None
        )
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0; }"
        )
        font = self.font()
        font.setPixelSize(12)
        font.setWeight(
            QFont.Weight.DemiBold if variant == "fill" else QFont.Weight.Medium
        )
        self.setFont(font)
        self.setFixedHeight(36 if variant == "fill" else 30)
        self._sync_width()

    def _sync_width(self) -> None:
        fm = QFontMetrics(self.font())
        icon_w = 16 if self._icon is not None and not self._icon.isNull() else 0
        gap = 7 if icon_w and self.text() else 0
        if self._variant == "fill":
            width = max(80, fm.horizontalAdvance(self.text()) + 36)
        else:
            width = max(
                64,
                fm.horizontalAdvance(self.text()) + icon_w + gap + 24,
            )
        self.setFixedWidth(width)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        hover = self._hover or self.underMouse()

        if self._variant == "fill":
            if self.isDown():
                background = "#C98A3E"
            elif hover:
                background = ACCENT_HOVER
            else:
                background = ACCENT
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(rect, radius, radius)
            painter.setPen(QPen(QColor(255, 255, 255, 32), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1
            )
            color = "#1B1408"
        else:
            background = "#1B222B" if self.isDown() else (
                "#27303C" if hover else "#202731"
            )
            border = "#3A4658" if hover else "#2A3441"
            painter.setPen(QPen(QColor(border), 1))
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(rect, radius, radius)
            color = TEXT if hover else TEXT2

        icon = self._icon_hover if hover else self._icon
        icon_w = 16 if icon is not None and not icon.isNull() else 0
        gap = 7 if icon_w and self.text() else 0
        fm = QFontMetrics(self.font())
        text_w = fm.horizontalAdvance(self.text())
        content_w = icon_w + gap + text_w
        x = (self.width() - content_w) / 2
        y = (self.height() - icon_w) / 2 if icon_w else 0
        if icon_w:
            painter.drawPixmap(
                QPoint(int(x), int(y)),
                icon.pixmap(QSize(icon_w, icon_w)),
            )
            x += icon_w + gap
        painter.setPen(QColor(color))
        painter.setFont(self.font())
        painter.drawText(
            QRectF(x, 0, text_w + 2, self.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self.text(),
        )

        if self.hasFocus() and not hover:
            painter.setPen(QPen(QColor(228, 162, 84, 160), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1
            )


class NotificationOptionsDialog(QDialog):
    """参考项目 NotificationAppSheet 的 Qt 版。"""

    def __init__(
        self,
        parent: QWidget,
        item: dict,
        rule: str,
        on_rule: Callable[[str], None],
        on_copy: Callable[[str], None],
    ):
        super().__init__(parent)
        self._host = parent.window()
        self._item = item
        self._on_rule = on_rule
        self._on_copy = on_copy
        self._rule = rule if rule in ("show", "quiet", "hidden") else "show"

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowModality(Qt.ApplicationModal)
        self.setFocusPolicy(Qt.StrongFocus)
        self._build()

    def _build(self) -> None:
        self._card = QFrame(self)
        self._card.setObjectName("NotifOptionsCard")
        self._card.setStyleSheet(
            f"QFrame#NotifOptionsCard {{ background: {CARD}; border: 1px solid {BORDER2};"
            " border-radius: 20px; }}"
            "QFrame#NotifOptionsCard QLabel { background: transparent; border: none; }"
        )
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 150))
        self._card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(24, 24, 24, 18)
        lay.setSpacing(16)

        app = str(self._item.get("app") or "通知")
        title = QLabel(f"{app} 通知")
        title.setWordWrap(True)
        title.setStyleSheet(
            f"color: {TEXT}; background: transparent; border: none;"
            " font-size: 20px; font-weight: 600;"
        )
        lay.addWidget(title)

        text = str(self._item.get("text") or "").strip()
        note_title = str(self._item.get("title") or "").strip()
        if text:
            preview = QTextEdit()
            preview.setReadOnly(True)
            preview.setPlainText(text)
            f = preview.font()
            f.setPixelSize(12)
            preview.setFont(f)
            fm = preview.fontMetrics()
            h = fm.boundingRect(
                QRect(0, 0, 356, 1000), Qt.TextWordWrap, text
            ).height()
            preview.setFixedHeight(min(max(56, h + 24), 220))
            preview.setStyleSheet(
                "QTextEdit {"
                " background: #12161C; border: none; border-radius: 8px;"
                f" color: {TEXT}; font-size: 12.5px; padding: 8px;"
                " selection-background-color: #3A2F1F; selection-color: #F0D6AF;"
                "}"
                "QScrollBar:vertical { width: 0px; background: transparent; }"
            )
            lay.addWidget(preview)

        copy_row = QHBoxLayout()
        copy_row.setSpacing(8)
        if text:
            b_text = self._tonal_button("复制文本", "copy")
            b_text.clicked.connect(lambda: self._copy("text"))
            copy_row.addWidget(b_text)
        if note_title and text:
            b_all = self._tonal_button("复制标题和文本", "copy")
            b_all.clicked.connect(lambda: self._copy("all"))
            copy_row.addWidget(b_all)
        copy_row.addStretch(1)
        lay.addLayout(copy_row)

        self.seg = Segmented(self._rule)
        self.seg.changed.connect(self._set_rule)
        lay.addWidget(self.seg)

        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet(
            f"color: {TEXT2}; background: transparent; border: none; font-size: 12px;"
        )
        lay.addWidget(self.desc)
        self._update_desc(self._rule)

        foot = QHBoxLayout()
        foot.addStretch(1)
        done = PillButton("完成", "fill")
        shadow = QGraphicsDropShadowEffect(done)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(228, 162, 84, 70))
        done.setGraphicsEffect(shadow)
        done.clicked.connect(self.accept)
        foot.addWidget(done)
        lay.addLayout(foot)

    def _tonal_button(self, text: str, icon_name: str) -> QPushButton:
        b = PillButton(text, "tonal", icon_name)
        return b

    def _copy(self, mode: str) -> None:
        self._on_copy(mode)
        self.accept()

    def _set_rule(self, value: str) -> None:
        self._rule = value
        self._update_desc(value)
        self._on_rule(value)

    def _update_desc(self, value: str) -> None:
        if value == "hidden":
            text = "在此电脑上隐藏这个应用的通知。"
        elif value == "quiet":
            text = "在信息流中显示，但不弹 Windows 通知。"
        else:
            text = "在信息流中显示，并作为 Windows 弹窗提示。"
        self.desc.setText(text)

    # ------------------------------------------------------------- 布局
    def _sync_card(self) -> None:
        if not self.isVisible():
            return
        w = max(360, min(420, self.width() - 48))
        self._card.setFixedWidth(w)
        self._card.adjustSize()
        ch = min(self._card.sizeHint().height(), self.height() - 48)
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
            self.reject()
            return
        super().keyPressEvent(event)
