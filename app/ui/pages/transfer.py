"""文件互传页：电脑 ↔ 手机，左右文件面板 + 中间双向拖放。

设计取向：低对比的深石墨底、细边框、克制的圆角；操作栏和传输进度都做成
悬浮层，不让常驻的大按钮把页面压得很重。
"""
from __future__ import annotations

import os
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ...paths import default_transfer_dir, human_size
from ...settings import CFG
from .. import icons
from ..theme import ACCENT, OK, TEXT, TEXT2, TEXT3, mono_font
from ..widgets import ElidedLabel, IconButton, StatusDot

REMOTE_DIR = "/sdcard/Download"

# 页面专属的低饱和色：比全局的铜金/绿色再收一点，避免整页发亮。
PANE_BG = "#12171D"
PANE_BORDER = "#202832"
PANE_HEAD = "#151B22"
ROW_HOVER = "#181F27"
ROW_SEL = "#1E2732"
ROW_SEL_BORDER = "#2B3542"
UP_TINT = "#C99A5F"
DOWN_TINT = "#6F9BC0"
SUCCESS = "#7FB08F"
FAIL = "#C77B77"
META = "#6F7888"


def _kind_of(name: str, is_dir: bool) -> tuple[str, str]:
    if is_dir:
        return "folder", "文件夹"
    suffix = Path(name).suffix.lower().lstrip(".")
    image = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "heic", "heif"}
    video = {"mp4", "mov", "mkv", "avi", "webm", "3gp", "m4v"}
    audio = {"mp3", "wav", "flac", "aac", "ogg", "m4a", "opus"}
    archive = {"zip", "rar", "7z", "tar", "gz", "xz"}
    if suffix in image:
        return "image", suffix.upper()
    if suffix in video:
        return "video", suffix.upper()
    if suffix in audio:
        return "music", suffix.upper()
    if suffix in archive:
        return "download", suffix.upper()
    if suffix in {"txt", "md", "log", "json", "xml", "csv", "py", "js", "ts", "html", "css"}:
        return "text", suffix.upper()
    return "download", suffix.upper() or "文件"


def _short_path(path: Path, limit: int = 60) -> str:
    text = str(path)
    if len(text) <= limit:
        return text
    return text[: max(12, limit // 2)] + "…" + text[-max(12, limit // 2):]


def _rate_text(rate: float) -> str:
    if rate <= 0:
        return "—"
    return f"{human_size(rate)}/s"


def _elide(text: str, width: int, fm: QFontMetrics, mode=Qt.ElideMiddle) -> str:
    if width <= 0:
        return ""
    return fm.elidedText(text, mode, width)


# ---------------------------------------------------------------------------
# 文件列表：自绘行，避免 QListWidget 默认选中色和粗重的 item 边距
# ---------------------------------------------------------------------------
class FileRowDelegate(QStyledItemDelegate):
    def __init__(self, view: "FileList"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(120, 46)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = option.rect.adjusted(4, 1, -4, -1)
        selected = bool(option.state & QStyle.State_Selected)
        hover = self.view.hover_row == index.row()

        if selected or hover:
            painter.setPen(QPen(QColor(ROW_SEL_BORDER if selected else "#242D38"), 1))
            painter.setBrush(QColor(ROW_SEL if selected else ROW_HOVER))
            painter.drawRoundedRect(QRectF(rect), 8, 8)
            if selected:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(ACCENT))
                painter.drawRoundedRect(
                    QRectF(rect.left() + 1, rect.center().y() - 7, 2, 14), 1, 1
                )

        name = str(index.data(Qt.DisplayRole) or "")
        is_dir = bool(index.data(Qt.UserRole + 1))
        size = int(index.data(Qt.UserRole + 2) or 0)
        icon_name, kind = _kind_of(name, is_dir)
        icon_color = ACCENT if selected and is_dir else (TEXT2 if not selected else TEXT)
        icon = icons.pixmap(icon_name, 16, icon_color)
        icon_x = rect.left() + 12
        icon_y = rect.center().y() - 8
        painter.drawPixmap(icon_x, icon_y, icon)

        meta = "文件夹" if is_dir else f"{kind}  ·  {human_size(size)}"
        f_meta = QFont("Microsoft YaHei UI")
        f_meta.setPixelSize(10)
        fm_meta = QFontMetrics(f_meta)
        meta_w = fm_meta.horizontalAdvance(meta)
        right = rect.right() - 12

        f_name = QFont("Microsoft YaHei UI")
        f_name.setPixelSize(12)
        f_name.setWeight(QFont.Medium if selected else QFont.Normal)
        fm_name = QFontMetrics(f_name)
        name_left = rect.left() + 36
        name_w = max(20, right - meta_w - name_left - 14)
        name_text = _elide(name, name_w, fm_name)

        painter.setFont(f_name)
        painter.setPen(QColor(TEXT if selected or hover else "#C5CCD6"))
        painter.drawText(
            QRect(name_left, rect.top(), name_w, rect.height()),
            Qt.AlignVCenter | Qt.AlignLeft,
            name_text,
        )

        painter.setFont(f_meta)
        painter.setPen(QColor("#7D8796" if selected else META))
        painter.drawText(
            QRect(right - meta_w, rect.top(), meta_w, rect.height()),
            Qt.AlignVCenter | Qt.AlignRight,
            meta,
        )
        painter.restore()


class FileList(QListWidget):
    """带柔和 hover / 自绘行的文件列表。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hover_row = -1
        self.setFrameShape(QFrame.NoFrame)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; border: none; padding: 0; }"
            "QListWidget::item:selected { background: transparent; }"
            "QListWidget::item:hover { background: transparent; }"
        )
        self.setItemDelegate(FileRowDelegate(self))

    def mouseMoveEvent(self, e) -> None:
        idx = self.indexAt(e.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self.hover_row:
            self.hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        if self.hover_row != -1:
            self.hover_row = -1
            self.viewport().update()
        super().leaveEvent(e)


class RemoteList(FileList):
    """手机端文件列表：支持把文件直接拖到资源管理器。"""

    def __init__(self, page: "TransferPage", parent=None):
        super().__init__(parent)
        self.page = page
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)

    def startDrag(self, actions) -> None:
        item = self.currentItem()
        if item is None:
            return
        remote = item.data(Qt.UserRole)
        if not isinstance(remote, str):
            return
        local = self.page.ensure_local(remote)
        if local is None:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(local))])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)


class EmptyPane(QWidget):
    """文件列表里的轻量空态。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 18, 26, 22)
        lay.setSpacing(8)
        lay.setAlignment(Qt.AlignCenter)

        self.badge = QLabel()
        self.badge.setFixedSize(46, 46)
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setStyleSheet(
            f"background: #151B23; border: 1px solid #232C37; border-radius: 13px;"
        )
        lay.addWidget(self.badge, 0, Qt.AlignHCenter)

        self.title = QLabel("")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        lay.addWidget(self.title)

        self.desc = QLabel("")
        self.desc.setAlignment(Qt.AlignCenter)
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet(f"color: {TEXT3}; font-size: 11px; line-height: 1.5;")
        lay.addWidget(self.desc)

        self.action = QPushButton("")
        self.action.setObjectName("Ghost")
        self.action.setCursor(Qt.PointingHandCursor)
        self.action.setFixedHeight(28)
        self.action.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid #2A3440;"
            f" border-radius: 7px; color: {TEXT2}; padding: 0 12px; font-size: 11px; }}"
            f"QPushButton:hover {{ background: #1B222B; color: {TEXT}; }}"
        )
        self.action.hide()
        self._action_cb = None
        lay.addWidget(self.action, 0, Qt.AlignHCenter)

    def set_content(
        self,
        icon_name: str,
        title: str,
        desc: str,
        action_text: str = "",
        action_cb=None,
    ) -> None:
        self.badge.setPixmap(icons.pixmap(icon_name, 19, TEXT3))
        self.title.setText(title)
        self.desc.setText(desc)
        if self._action_cb is not None:
            try:
                self.action.clicked.disconnect(self._action_cb)
            except (RuntimeError, TypeError):
                pass
            self._action_cb = None
        if action_text and action_cb is not None:
            self.action.setText(action_text)
            self.action.clicked.connect(action_cb)
            self._action_cb = action_cb
            self.action.show()
        else:
            self.action.hide()


class FilePane(QFrame):
    """一侧的目录面板。"""

    def __init__(
        self,
        title: str,
        icon_name: str,
        list_cls=FileList,
        page: "TransferPage | None" = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("TransferPane")
        self.setStyleSheet(
            f"QFrame#TransferPane {{ background: {PANE_BG}; border: 1px solid {PANE_BORDER};"
            " border-radius: 14px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget()
        head.setObjectName("PaneHead")
        head.setStyleSheet(
            f"QWidget#PaneHead {{ background: {PANE_HEAD}; border-top-left-radius: 14px;"
            " border-top-right-radius: 14px; border-bottom: 1px solid #1D252E; }"
        )
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 12, 10, 12)
        hl.setSpacing(10)

        badge = QLabel()
        badge.setFixedSize(30, 30)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(
            "background: #1B222B; border: 1px solid #29333F; border-radius: 8px;"
        )
        badge.setPixmap(icons.pixmap(icon_name, 15, TEXT2))
        hl.addWidget(badge, 0, Qt.AlignVCenter)

        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.title = QLabel(title)
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        box.addWidget(self.title)
        self.path = ElidedLabel("", color=TEXT3, size=10, mono=True)
        box.addWidget(self.path)
        hl.addLayout(box, 1)

        self.back_btn = IconButton("arrow_left", "返回上级", 28, 14)
        self.back_btn.hide()
        hl.addWidget(self.back_btn)
        self.pick_btn = IconButton("folder", "选择文件夹", 28, 14)
        self.pick_btn.hide()
        hl.addWidget(self.pick_btn)
        self.refresh_btn = IconButton("refresh", "刷新", 28, 14)
        hl.addWidget(self.refresh_btn)
        lay.addWidget(head)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        if list_cls is RemoteList and page is not None:
            self.list = RemoteList(page, self)
        else:
            self.list = FileList(self)
        self.empty = EmptyPane(self)
        self.stack.addWidget(self.list)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(15, 8, 15, 10)
        foot.setSpacing(8)
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        foot.addWidget(self.count_label)
        foot.addStretch(1)
        self.hint_label = QLabel("")
        self.hint_label.setStyleSheet(f"color: #5D6674; font-size: 10px;")
        foot.addWidget(self.hint_label)
        lay.addLayout(foot)

        self.stack.setCurrentWidget(self.empty)

    def set_path(self, text: str) -> None:
        self.path.setText(text)
        self.path.setToolTip(text)

    def set_count(self, text: str) -> None:
        self.count_label.setText(text)

    def set_hint(self, text: str) -> None:
        self.hint_label.setText(text)

    def show_list(self) -> None:
        self.stack.setCurrentWidget(self.list)

    def show_empty(
        self,
        icon_name: str,
        title: str,
        desc: str,
        action_text: str = "",
        action_cb=None,
    ) -> None:
        self.empty.set_content(icon_name, title, desc, action_text, action_cb)
        self.stack.setCurrentWidget(self.empty)


# ---------------------------------------------------------------------------
# 中间桥接列
# ---------------------------------------------------------------------------
class DropTarget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(88, 88)
        self._active = False
        self.setCursor(Qt.ArrowCursor)
        self.setToolTip("把文件拖到这里，或拖到页面任意位置")

    def set_drag_active(self, on: bool) -> None:
        on = bool(on)
        if on != self._active:
            self._active = on
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(6, 6, self.width() - 12, self.height() - 12)
        if self._active:
            p.setBrush(QColor(26, 36, 47, 230))
            pen = QPen(QColor(ACCENT), 1.1, Qt.DashLine)
        else:
            p.setBrush(QColor("#0F151C"))
            pen = QPen(QColor("#2A3543"), 1.0, Qt.DashLine)
        pen.setDashPattern([2.4, 3.2])
        p.setPen(pen)
        p.drawEllipse(r)
        tint = ACCENT if self._active else TEXT2
        px = icons.pixmap("transfer", 24, tint)
        p.drawPixmap((self.width() - 24) // 2, (self.height() - 24) // 2, px)


class BridgeColumn(QWidget):
    """中间的双向传输标识：一条很淡的轨道 + 一个可拖入的圆形落点。"""

    def __init__(self, page: "TransferPage", parent=None):
        super().__init__(parent)
        self.setFixedWidth(92)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.drop = DropTarget()

        self.drop_label = QLabel("拖入文件")
        self.drop_label.setAlignment(Qt.AlignCenter)
        self.drop_label.setStyleSheet(
            f"color: {TEXT2}; font-size: 10px; background: #0E1014; padding: 0 6px;"
        )

        lay.addStretch(1)
        lay.addWidget(self.drop, 0, Qt.AlignHCenter)
        lay.addSpacing(10)
        lay.addWidget(self.drop_label, 0, Qt.AlignHCenter)
        lay.addStretch(1)

        page.drag_active_changed.connect(self.set_drag_active)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor("#1E2833"), 1.0, Qt.DashLine)
        pen.setDashPattern([1.4, 4.6])
        p.setPen(pen)
        p.drawLine(self.width() // 2, 22, self.width() // 2, self.height() - 22)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.update()

    def set_drag_active(self, on: bool) -> None:
        self.drop.set_drag_active(on)
        self.drop_label.setText("松手发送" if on else "拖入文件")
        self.drop_label.setStyleSheet(
            f"color: {ACCENT if on else TEXT2}; font-size: 10px;"
            f" background: #0E1014; padding: 0 6px;"
        )


# ---------------------------------------------------------------------------
# 顶部速率
# ---------------------------------------------------------------------------
class RateReadout(QWidget):
    def __init__(self, direction: str, parent=None):
        super().__init__(parent)
        self.direction = direction
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.arrow = QLabel("↑" if direction == "up" else "↓")
        self.arrow.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        self.value = QLabel("—")
        self.value.setFont(mono_font(9))
        self.value.setStyleSheet(f"color: {TEXT3};")
        self.value.setMinimumWidth(38)
        lay.addWidget(self.arrow)
        lay.addWidget(self.value)
        self.setFixedHeight(18)
        self.set_rate(0)

    def set_rate(self, rate: float) -> None:
        color = UP_TINT if self.direction == "up" else DOWN_TINT
        if rate <= 0:
            self.value.setText("—")
            self.value.setStyleSheet(f"color: {TEXT3};")
            self.arrow.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        else:
            self.value.setText(_rate_text(rate))
            self.value.setStyleSheet(f"color: {color}; font-size: 9px;")
            self.arrow.setStyleSheet(f"color: {color}; font-size: 10px;")


# ---------------------------------------------------------------------------
# 悬浮选中操作栏
# ---------------------------------------------------------------------------
class FloatingActionBar(QFrame):
    action = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("SelectionBar")
        self.setStyleSheet(
            "QFrame#SelectionBar { background: #1A212A; border: 1px solid #2B3542;"
            " border-radius: 13px; }"
        )
        self.setFixedHeight(50)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 9, 7)
        lay.setSpacing(9)

        self.icon = QLabel()
        self.icon.setFixedSize(26, 26)
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet("background: #202933; border-radius: 13px;")
        lay.addWidget(self.icon)

        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.title = QLabel("")
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 11.5px;")
        box.addWidget(self.title)
        self.meta = QLabel("")
        self.meta.setStyleSheet(f"color: {TEXT3}; font-size: 9.5px;")
        box.addWidget(self.meta)
        lay.addLayout(box, 1)

        self.action_btn = QPushButton("发送到手机")
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.setFixedHeight(28)
        self.action_btn.setStyleSheet(
            f"QPushButton {{ background: #2A241B; border: 1px solid #4A3A26;"
            f" border-radius: 7px; color: {ACCENT}; padding: 0 12px; font-size: 11px; }}"
            "QPushButton:hover { background: #332B1F; border-color: #60492B; }"
        )
        self.action_btn.clicked.connect(self.action.emit)
        lay.addWidget(self.action_btn)

        self.close_btn = IconButton("close", "取消选择", 26, 13)
        self.close_btn.clicked.connect(self.hide_bar)
        lay.addWidget(self.close_btn)

        self._target = QPoint(0, 0)
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.hide()

    def show_for(self, count: int, total: int, direction: str) -> None:
        self.icon.setPixmap(
            icons.pixmap("upload" if direction == "up" else "download", 13,
                         UP_TINT if direction == "up" else DOWN_TINT)
        )
        self.title.setText(f"已选 {count} 个文件")
        self.meta.setText(f"共 {human_size(total)}")
        self.action_btn.setText("发送到手机" if direction == "up" else "下载到电脑")
        self.setFixedWidth(430)
        self.adjustSize()
        self.setFixedWidth(430)
        self.reposition(animate=True)
        self.show()
        self.raise_()

    def hide_bar(self) -> None:
        self.hide()

    def _calc_target(self) -> QPoint:
        p = self.parentWidget()
        if p is None:
            return QPoint(0, 0)
        bottom = p.height() - 18
        record = getattr(p, "record_panel", None)
        if record is not None and record.isVisible():
            bottom = min(bottom, record.y() - 10)
        return QPoint((p.width() - self.width()) // 2, bottom - self.height())

    def reposition(self, animate: bool = False) -> None:
        target = self._calc_target()
        self._target = target
        if not self.isVisible() or not animate:
            self.move(target)
            return
        self._anim.stop()
        self.move(target.x(), target.y() + 10)
        self._anim.setStartValue(self.pos())
        self._anim.setEndValue(target)
        self._anim.start()


# ---------------------------------------------------------------------------
# 传输 HUD
# ---------------------------------------------------------------------------
class SlimProgress(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(4)
        self._value = 0.0
        self._indeterminate = False
        self._phase = 0.0
        self._color = UP_TINT
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def set_value(self, value: float) -> None:
        self._indeterminate = False
        self._timer.stop()
        self._value = max(0.0, min(100.0, float(value)))
        self.update()

    def set_indeterminate(self, on: bool = True) -> None:
        self._indeterminate = bool(on)
        if self._indeterminate:
            self._phase = 0.0
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 0, self.width(), self.height())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#29323D"))
        p.drawRoundedRect(r, 2, 2)
        path = QPainterPath()
        path.addRoundedRect(r, 2, 2)
        p.setClipPath(path)
        if self._indeterminate:
            w = max(40.0, self.width() * 0.32)
            x = -w + (self.width() + w) * self._phase
            p.setBrush(QColor(self._color))
            p.drawRoundedRect(QRectF(x, 0, w, self.height()), 2, 2)
        elif self._value > 0:
            w = self.width() * self._value / 100.0
            p.setBrush(QColor(self._color))
            p.drawRoundedRect(QRectF(0, 0, max(3.0, w), self.height()), 2, 2)
        p.end()


class TaskHUD(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("TaskHUD")
        self.setStyleSheet(
            "QFrame#TaskHUD { background: #161D25; border: 1px solid #2A3542;"
            " border-radius: 12px; }"
        )
        self.setFixedWidth(356)
        self.setFixedHeight(78)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 10, 13, 9)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(7)
        self.icon = QLabel()
        self.icon.setFixedSize(22, 22)
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet("background: #202933; border-radius: 11px;")
        top.addWidget(self.icon)
        self.name = ElidedLabel("", color=TEXT, size=11, mono=False)
        top.addWidget(self.name, 1)
        self.state = QLabel("发送中")
        self.state.setStyleSheet(f"color: {UP_TINT}; font-size: 9.5px;")
        top.addWidget(self.state)
        lay.addLayout(top)

        self.bar = SlimProgress()
        lay.addWidget(self.bar)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.meta = QLabel("准备中")
        self.meta.setStyleSheet(f"color: {TEXT3}; font-size: 9.5px;")
        bottom.addWidget(self.meta, 1)
        self.pct = QLabel("")
        self.pct.setFont(mono_font(9))
        self.pct.setStyleSheet(f"color: {TEXT3};")
        bottom.addWidget(self.pct)
        lay.addLayout(bottom)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self.hide()

    def begin(self, name: str, direction: str, total: int) -> None:
        self._hide_timer.stop()
        up = direction == "up"
        tint = UP_TINT if up else DOWN_TINT
        self.icon.setPixmap(icons.pixmap("upload" if up else "download", 12, tint))
        self.name.setText(name)
        self.name.setToolTip(name)
        self.state.setText("发送中" if up else "接收中")
        self.state.setStyleSheet(f"color: {tint}; font-size: 9.5px;")
        self.bar.set_color(tint)
        self.bar.set_value(0 if total > 0 else 0)
        if total <= 0:
            self.bar.set_indeterminate(True)
        self.meta.setText("准备中")
        self.pct.setText("")
        self.reposition()
        self.show()
        self.raise_()

    def set_progress(self, done: int, total: int, speed: float = 0.0) -> None:
        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self.bar.set_value(pct)
            self.pct.setText(f"{pct}%")
            meta = f"{human_size(done)} / {human_size(total)}"
        else:
            self.bar.set_indeterminate(True)
            self.pct.setText("")
            meta = human_size(done) if done else "正在传输"
        if speed > 0:
            meta += f"  ·  {_rate_text(speed)}"
        self.meta.setText(meta)

    def finish(self, ok: bool) -> None:
        self.bar.set_indeterminate(False)
        self.bar.set_color(SUCCESS if ok else FAIL)
        if ok:
            self.bar.set_value(100)
            self.pct.setText("100%")
        self.state.setText("完成" if ok else "失败")
        self.state.setStyleSheet(
            f"color: {SUCCESS if ok else FAIL}; font-size: 9.5px;"
        )
        self._hide_timer.start(1800)

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        self.move(p.width() - self.width() - 22, p.height() - self.height() - 162)


# ---------------------------------------------------------------------------
# 传输记录
# ---------------------------------------------------------------------------
class RecordCard(QFrame):
    def __init__(self, name: str, direction: str, size: int, ok: bool, message: str, speed: float, parent=None):
        super().__init__(parent)
        self.setObjectName("RecordCard")
        self.setStyleSheet(
            "QFrame#RecordCard { background: #141A21; border: 1px solid #1F2732;"
            " border-radius: 8px; }"
            "QFrame#RecordCard:hover { background: #171E26; border-color: #293441; }"
        )
        self.setFixedHeight(50)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 12, 6)
        lay.setSpacing(9)

        tint = UP_TINT if direction == "up" else DOWN_TINT
        badge = QLabel()
        badge.setFixedSize(27, 27)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet("background: #1C242D; border-radius: 13px;")
        badge.setPixmap(icons.pixmap("upload" if direction == "up" else "download", 12, tint))
        lay.addWidget(badge)

        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(1)
        title = ElidedLabel(name, color=TEXT, size=11, mono=False)
        box.addWidget(title)
        meta = QLabel(
            f"{'发送到手机' if direction == 'up' else '下载到电脑'}  ·  {human_size(size)}"
            + (f"  ·  {_rate_text(speed)}" if speed > 0 else "")
        )
        meta.setStyleSheet(f"color: {TEXT3}; font-size: 9.5px;")
        box.addWidget(meta)
        lay.addLayout(box, 1)

        status = QLabel("完成" if ok else "失败")
        status.setStyleSheet(
            f"color: {SUCCESS if ok else FAIL}; font-size: 10px;"
        )
        status.setToolTip(message)
        lay.addWidget(status)


class EmptyRecord(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(9)
        icon = QLabel()
        icon.setFixedSize(25, 25)
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet("background: #171E26; border: 1px solid #232C37; border-radius: 7px;")
        icon.setPixmap(icons.pixmap("history", 13, TEXT3))
        lay.addWidget(icon)
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(1)
        title = QLabel("还没有传输记录")
        title.setStyleSheet(f"color: {TEXT2}; font-size: 11px;")
        box.addWidget(title)
        desc = QLabel("发送或下载后，会在这里留下简洁的记录")
        desc.setStyleSheet(f"color: {TEXT3}; font-size: 9.5px;")
        box.addWidget(desc)
        lay.addLayout(box, 1)


class RecordPanel(QFrame):
    COLLAPSED_H = 44
    EMPTY_H = 96
    FULL_H = 148

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("RecordPanel")
        self.setStyleSheet(
            "QFrame#RecordPanel { background: #12171D; border: 1px solid #202832;"
            " border-radius: 14px; }"
        )
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(self.COLLAPSED_H)
        self.setMaximumHeight(self.EMPTY_H)
        self._expanded = True
        self._cards: list[RecordCard] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget()
        head.setFixedHeight(44)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(15, 0, 10, 0)
        hl.setSpacing(8)
        title = QLabel("传输记录")
        title.setStyleSheet(f"color: {TEXT2}; font-size: 11.5px; font-weight: 600;")
        hl.addWidget(title)
        self.count = QLabel("0 条")
        self.count.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        hl.addWidget(self.count)
        hl.addStretch(1)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("Ghost")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setFixedHeight(24)
        self.clear_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {TEXT3};"
            " padding: 0 7px; font-size: 10px; }"
            f"QPushButton:hover {{ color: {TEXT2}; }}"
        )
        self.clear_btn.clicked.connect(self.clear)
        hl.addWidget(self.clear_btn)
        self.clear_btn.hide()
        self.toggle_btn = IconButton("chevron_up", "收起传输记录", 26, 13)
        self.toggle_btn.clicked.connect(self.toggle)
        hl.addWidget(self.toggle_btn)
        lay.addWidget(head)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(13, 0, 13, 10)
        bl.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.host = QWidget()
        self.host.setStyleSheet("background: transparent;")
        self.host_lay = QVBoxLayout(self.host)
        self.host_lay.setContentsMargins(0, 0, 0, 0)
        self.host_lay.setSpacing(5)
        self.host_lay.setAlignment(Qt.AlignTop)
        self.empty = EmptyRecord()
        self.host_lay.addWidget(self.empty)
        self.scroll.setWidget(self.host)
        bl.addWidget(self.scroll)
        lay.addWidget(self.body, 1)

        self._anim = QPropertyAnimation(self, b"maximumHeight", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self._after_anim)

    def add_record(self, name: str, direction: str, size: int, ok: bool, message: str, speed: float) -> None:
        first = not self._cards
        if first:
            self.empty.hide()
        card = RecordCard(name, direction, size, ok, message, speed)
        self._cards.insert(0, card)
        self.host_lay.insertWidget(0, card)
        while len(self._cards) > 30:
            old = self._cards.pop()
            old.deleteLater()
        self.count.setText(f"{len(self._cards)} 条")
        self.clear_btn.show()
        if first and self._expanded:
            self._animate_to(self.FULL_H)

    def clear(self) -> None:
        for card in self._cards:
            card.deleteLater()
        self._cards.clear()
        self.count.setText("0 条")
        self.empty.show()
        self.clear_btn.hide()
        if self._expanded:
            self._animate_to(self.EMPTY_H)

    def toggle(self) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self.body.show()
            self.toggle_btn.setIcon(icons.icon("chevron_up", 13, TEXT2))
            self.toggle_btn.setToolTip("收起传输记录")
            self._animate_to(self.FULL_H if self._cards else self.EMPTY_H)
        else:
            self._animate_to(self.COLLAPSED_H)
            QTimer.singleShot(190, lambda: self.body.hide() if not self._expanded else None)

    def _animate_to(self, height: int) -> None:
        self._anim.stop()
        self._anim.setStartValue(self.maximumHeight())
        self._anim.setEndValue(height)
        self._anim.start()

    def _after_anim(self) -> None:
        if self._expanded:
            self.body.show()


# ---------------------------------------------------------------------------
# 拖拽覆盖层
# ---------------------------------------------------------------------------
class DropOverlay(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "QFrame { background: rgba(9, 12, 16, 214); border: 1px solid #3A3222;"
            " border-radius: 16px; }"
        )
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        badge = QLabel()
        badge.setFixedSize(54, 54)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(
            "background: #1C1811; border: 1px solid #4A3A26; border-radius: 15px;"
        )
        badge.setPixmap(icons.pixmap("transfer", 22, ACCENT))
        lay.addWidget(badge, 0, Qt.AlignHCenter)
        title = QLabel("松手发送到手机")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(f"color: {TEXT}; font-size: 15px; font-weight: 600;")
        lay.addWidget(title)
        desc = QLabel("文件会保存到手机的「下载 / MirrorDeck」")
        desc.setAlignment(Qt.AlignCenter)
        desc.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        lay.addWidget(desc)
        self.hide()


@dataclass
class _Task:
    name: str
    direction: str
    total: int
    done: int = 0
    started: float = field(default_factory=time.monotonic)
    samples: deque = field(default_factory=lambda: deque(maxlen=40))

    def __post_init__(self) -> None:
        self.samples.append((self.started, 0))

    def speed(self) -> float:
        if len(self.samples) < 2:
            return 0.0
        t0, b0 = self.samples[0]
        t1, b1 = self.samples[-1]
        dt = max(0.05, t1 - t0)
        return max(0.0, (b1 - b0) / dt)


class TransferPage(QWidget):
    drag_active_changed = Signal(bool)

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setAcceptDrops(True)
        self.local_dir = Path(CFG.transfer_dir or default_transfer_dir())
        self.local_dir.mkdir(parents=True, exist_ok=True)
        self.remote_dir = REMOTE_DIR
        self.remote_root = REMOTE_DIR

        self._busy = False
        self._rates = {"up": 0.0, "down": 0.0}
        self._jobs: list[tuple[Path, str, int]] = []
        self._job_index = 0
        self._results: list[tuple[str, bool, str]] = []
        self._active_task: _Task | None = None
        self._incoming_task: _Task | None = None
        self._pending_companion = ""
        self._dest = Path(CFG.transfer_dir or default_transfer_dir())
        self._remote_req = 0
        self._sync_guard = False
        self._drag_depth = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        root.addLayout(self._build_header())

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(0)

        self.local_pane = FilePane("这台电脑", "monitor", FileList)
        self.local_pane.pick_btn.show()
        self.local_pane.set_hint("双击文件夹进入")
        self.local_pane.refresh_btn.clicked.connect(self.refresh_local)
        self.local_pane.pick_btn.clicked.connect(self._pick_dir)
        self.local_pane.back_btn.clicked.connect(self._local_up)
        self.local_pane.list.itemSelectionChanged.connect(
            lambda: self._on_selection("local")
        )
        self.local_pane.list.itemDoubleClicked.connect(self._on_local_double)
        cols.addWidget(self.local_pane, 1)

        self.bridge = BridgeColumn(self)
        cols.addWidget(self.bridge, 0)

        self.remote_pane = FilePane("手机", "phone", RemoteList, self)
        self.remote_pane.set_hint("双击文件夹进入")
        self.remote_pane.refresh_btn.clicked.connect(self.refresh_remote)
        self.remote_pane.back_btn.clicked.connect(self._remote_up)
        self.remote_pane.list.itemSelectionChanged.connect(
            lambda: self._on_selection("remote")
        )
        self.remote_pane.list.itemDoubleClicked.connect(self._on_remote_double)
        cols.addWidget(self.remote_pane, 1)

        root.addLayout(cols, 1)

        self.record_panel = RecordPanel()
        root.addWidget(self.record_panel)

        self.action_bar = FloatingActionBar(self)
        self.action_bar.action.connect(self._run_selected)
        self.task_hud = TaskHUD(self)
        self.drop_overlay = DropOverlay(self)
        self.drop_overlay.setGeometry(self.rect())

        self._conn_timer = QTimer(self)
        self._conn_timer.setInterval(1000)
        self._conn_timer.timeout.connect(self._sync_connection)
        self._conn_timer.start()

        self._wire_server()
        QTimer.singleShot(160, self.refresh_local)
        QTimer.singleShot(220, self.refresh_remote)
        QTimer.singleShot(300, self._sync_connection)

    # ------------------------------------------------------------- chrome
    def _build_header(self) -> QHBoxLayout:
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(14)

        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        title = QLabel("文件传输")
        title.setStyleSheet(f"color: {TEXT}; font-size: 24px; font-weight: 700;")
        box.addWidget(title)
        desc = QLabel("电脑与手机之间，拖拽即传")
        desc.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        box.addWidget(desc)
        head.addLayout(box)
        head.addStretch(1)

        self.status_strip = QFrame()
        self.status_strip.setObjectName("StatusStrip")
        self.status_strip.setStyleSheet(
            "QFrame#StatusStrip { background: #10161D; border: 1px solid #202A35;"
            " border-radius: 16px; }"
        )
        self.status_strip.setFixedHeight(32)
        self.status_strip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        cl = QHBoxLayout(self.status_strip)
        cl.setContentsMargins(11, 0, 7, 0)
        cl.setSpacing(6)
        self.conn_dot = StatusDot(TEXT3, size=6)
        cl.addWidget(self.conn_dot)
        self.conn_text = QLabel("未连接")
        self.conn_text.setStyleSheet(f"color: {TEXT2}; font-size: 10.5px;")
        cl.addWidget(self.conn_text)
        self.conn_sep = QLabel("·")
        self.conn_sep.setStyleSheet("color: #3A4553; font-size: 10px;")
        cl.addWidget(self.conn_sep)
        self.conn_sub = QLabel("等待手机")
        self.conn_sub.setStyleSheet(f"color: {TEXT3}; font-size: 9.5px;")
        cl.addWidget(self.conn_sub)

        self.status_div = QFrame()
        self.status_div.setFixedSize(1, 13)
        self.status_div.setStyleSheet("background: #27313D; border: none;")
        self.status_div.hide()
        cl.addSpacing(4)
        cl.addWidget(self.status_div)
        cl.addSpacing(4)

        self.rate_idle = QLabel("空闲")
        self.rate_idle.setStyleSheet(f"color: #5C6675; font-size: 9.5px;")
        cl.addWidget(self.rate_idle)
        self.rate_up = RateReadout("up")
        self.rate_down = RateReadout("down")
        self.rate_up.hide()
        self.rate_down.hide()
        cl.addWidget(self.rate_up)
        cl.addWidget(self.rate_down)

        self.open_btn = IconButton("folder", "打开接收文件夹", 28, 14)
        self.open_btn.clicked.connect(self._open_local)
        cl.addSpacing(2)
        cl.addWidget(self.open_btn)

        head.addWidget(self.status_strip, 0, Qt.AlignVCenter)
        return head

    def _sync_connection(self) -> None:
        dev = self.app.active_device()
        if dev is None:
            self.conn_text.setText("未连接")
            self.conn_sub.setText("等待手机")
            self.conn_dot.set_color(TEXT3)
            self.open_btn.setToolTip("打开接收文件夹")
        else:
            name = getattr(dev, "display_name", "") or "手机"
            self.conn_text.setText(name)
            self.conn_sub.setText(
                "无线直连" if self.app.engine == "companion" or getattr(dev, "is_wireless", False)
                else "数据线"
            )
            self.conn_dot.set_color(OK, pulse=True)
            self.open_btn.setToolTip("打开接收文件夹")
        self._update_idle_status()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.drop_overlay.setGeometry(self.rect())
        self.action_bar.reposition(animate=False)
        self.task_hud.reposition()

    # ------------------------------------------------------------- server
    def _wire_server(self) -> None:
        server = getattr(self.app, "server", None)
        if server is None:
            return
        if hasattr(server, "file_progress"):
            server.file_progress.connect(self._on_file_progress)
        if hasattr(server, "file_finished"):
            server.file_finished.connect(self._on_file_finished)

    def _on_file_progress(self, name: str, done: int, total: int, direction: str) -> None:
        if direction == "up":
            task = self._active_task
            if task is None or task.direction != "up" or task.name != name:
                return
        else:
            if self._busy:
                return
            task = self._incoming_task
            if task is None or task.direction != "down" or task.name != name:
                task = _Task(name, "down", total)
                self._incoming_task = task
                self.task_hud.begin(name, "down", total)
        task.done = max(task.done, int(done))
        task.total = max(task.total, int(total))
        task.samples.append((time.monotonic(), task.done))
        self.task_hud.set_progress(task.done, task.total, task.speed())
        self._show_rate(direction, task.speed())

    def _on_file_finished(self, name: str, ok: bool, message: str, direction: str) -> None:
        if direction == "up":
            task = self._active_task
            if task is not None and task.direction == "up" and task.name == name:
                self._complete_current(ok, message)
            return
        # 手机主动发来的文件：不占用发送队列，只更新悬浮条和记录。
        task = self._incoming_task
        size = task.total if task is not None else 0
        speed = task.speed() if task is not None else 0.0
        self._incoming_task = None
        if task is not None:
            self.task_hud.finish(ok)
        self._show_rate("down", 0.0)
        self.record_panel.add_record(name, "down", size, ok, message, speed)
        if ok:
            self.refresh_local()

    def _show_rate(self, direction: str, rate: float) -> None:
        self._rates[direction] = max(0.0, float(rate))
        up = self._rates["up"]
        down = self._rates["down"]
        self.rate_up.set_rate(up)
        self.rate_down.set_rate(down)
        self.rate_up.setVisible(up > 0)
        self.rate_down.setVisible(down > 0)
        self.rate_idle.setVisible(up <= 0 and down <= 0)
        self.status_div.setVisible(up > 0 or down > 0)
        self._update_idle_status()

    def _update_idle_status(self) -> None:
        """没有逐块速率时（例如 ADB 通道），至少让顶部显示正在传。"""
        active = bool(self._busy or self._active_task or self._incoming_task)
        self.rate_idle.setText("传输中" if active else "空闲")
        self.rate_idle.setStyleSheet(
            f"color: {TEXT2 if active else '#5C6675'}; font-size: 9.5px;"
        )

    # ------------------------------------------------------------- listing
    def _is_companion(self) -> bool:
        dev = self.app.active_device()
        return getattr(self.app, "engine", "") == "companion" or bool(
            dev and str(getattr(dev, "serial", "")).startswith("companion:")
        )

    def refresh_local(self) -> None:
        self.local_pane.set_path(_short_path(self.local_dir))
        self.local_pane.back_btn.setVisible(self.local_dir.parent != self.local_dir)
        self.local_pane.list.clear()
        try:
            entries = sorted(
                os.scandir(self.local_dir),
                key=lambda e: (not e.is_dir(), e.name.lower()),
            )
        except OSError:
            entries = []
        for e in entries[:300]:
            try:
                size = e.stat().st_size
            except OSError:
                size = 0
            item = QListWidgetItem(e.name)
            item.setData(Qt.UserRole, e.path)
            item.setData(Qt.UserRole + 1, e.is_dir())
            item.setData(Qt.UserRole + 2, size)
            self.local_pane.list.addItem(item)
        self.local_pane.set_count(f"{len(entries)} 个项目")
        if entries:
            self.local_pane.show_list()
        else:
            self.local_pane.show_empty(
                "folder",
                "这个文件夹是空的",
                "把文件拖进窗口，或换一个文件夹",
                "选择文件夹",
                self._pick_dir,
            )
        self._on_selection("local")

    def refresh_remote(self) -> None:
        self._sync_connection()
        self.remote_pane.list.clear()
        self.remote_pane.set_count("")
        dev = self.app.active_device()
        self._remote_req += 1
        req = self._remote_req
        if dev is None:
            self.remote_pane.set_path("未连接")
            self.remote_pane.set_hint("")
            self.remote_pane.back_btn.hide()
            self.remote_pane.show_empty(
                "phone",
                "手机未连接",
                "连接手机后，可在这里浏览下载目录",
                "连接设备",
                self.app.open_pairing,
            )
            return
        if self._is_companion():
            self.remote_pane.set_path("手机 · 下载/MirrorDeck")
            self.remote_pane.set_count("发送即达")
            self.remote_pane.set_hint("")
            self.remote_pane.back_btn.hide()
            self.remote_pane.show_empty(
                "phone",
                "发送即达",
                "文件会保存到手机「下载 / MirrorDeck」",
            )
            return
        self.remote_pane.set_path(self._remote_label())
        self.remote_pane.back_btn.setVisible(self.remote_dir != self.remote_root)
        self.remote_pane.set_hint("双击文件夹进入")
        self.remote_pane.set_count("读取中…")
        self.remote_pane.show_empty("refresh", "正在读取手机目录", "请稍候")
        self.app.async_call(
            lambda: self.app.adb.list_dir(dev.serial, self.remote_dir),
            lambda items: self._on_remote(items, req),
            lambda msg: self._on_remote_fail(msg, req),
        )

    def _on_remote(self, items, req: int) -> None:
        if req != self._remote_req:
            return
        self.remote_pane.list.clear()
        for it in items:
            item = QListWidgetItem(it["name"])
            item.setData(Qt.UserRole, it["path"])
            item.setData(Qt.UserRole + 1, bool(it["dir"]))
            item.setData(Qt.UserRole + 2, int(it["size"]))
            self.remote_pane.list.addItem(item)
        self.remote_pane.set_count(f"{len(items)} 个项目")
        if items:
            self.remote_pane.show_list()
        else:
            self.remote_pane.show_empty(
                "folder",
                "这个目录是空的",
                "从电脑发送文件，或返回上一级",
                "返回上一级",
                self._remote_up,
            )
        self._on_selection("remote")

    def _on_remote_fail(self, message: str, req: int) -> None:
        if req != self._remote_req:
            return
        self.remote_pane.set_count("读取失败")
        self.remote_pane.show_empty(
            "info",
            "读取失败",
            str(message)[:120],
            "重试",
            self.refresh_remote,
        )

    def _remote_label(self) -> str:
        rel = self.remote_dir.replace("/sdcard/", "")
        return f"手机 · {rel}"

    def _local_up(self) -> None:
        parent = self.local_dir.parent
        if parent != self.local_dir:
            self.local_dir = parent
            self.refresh_local()

    def _remote_up(self) -> None:
        if self.remote_dir == self.remote_root:
            return
        parent = str(Path(self.remote_dir).parent).replace("\\", "/")
        if not parent.startswith(self.remote_root):
            parent = self.remote_root
        self.remote_dir = parent
        self.refresh_remote()

    def _on_local_double(self, item: QListWidgetItem) -> None:
        if bool(item.data(Qt.UserRole + 1)):
            self.local_dir = Path(str(item.data(Qt.UserRole)))
            self.refresh_local()

    def _on_remote_double(self, item: QListWidgetItem) -> None:
        if self._is_companion():
            return
        if bool(item.data(Qt.UserRole + 1)):
            self.remote_dir = str(item.data(Qt.UserRole))
            self.refresh_remote()

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择电脑端文件夹", str(self.local_dir))
        if d:
            self.local_dir = Path(d)
            self.refresh_local()

    def _open_local(self) -> None:
        try:
            os.startfile(str(self.local_dir))  # type: ignore[attr-defined]
        except Exception:
            self.app.toast("无法打开文件夹", "err")

    # ------------------------------------------------------------- select
    def _on_selection(self, side: str) -> None:
        if self._sync_guard:
            return
        lst = self.local_pane.list if side == "local" else self.remote_pane.list
        other = self.remote_pane.list if side == "local" else self.local_pane.list
        selected = lst.selectedItems()
        if not selected:
            if not other.selectedItems():
                self.action_bar.hide_bar()
            return
        self._sync_guard = True
        other.clearSelection()
        self._sync_guard = False
        total = sum(int(i.data(Qt.UserRole + 2) or 0) for i in selected)
        direction = "up" if side == "local" else "down"
        self._selected_side = side
        self.action_bar.show_for(len(selected), total, direction)

    def _run_selected(self) -> None:
        if getattr(self, "_selected_side", "") == "remote":
            self.download()
        else:
            self.upload()

    # ------------------------------------------------------------- actions
    def upload(self) -> None:
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接", "err")
            return
        items = self.local_pane.list.selectedItems()
        if not items:
            self.app.toast("先在左侧选中文件", "warn")
            return
        jobs = []
        for item in items:
            path = Path(str(item.data(Qt.UserRole)))
            if path.is_file():
                jobs.append((path, "up", path.stat().st_size))
        if not jobs:
            self.app.toast("暂不支持发送文件夹", "warn")
            return
        self._run_transfers(jobs, dev)

    def download(self) -> None:
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接", "err")
            return
        if self._is_companion():
            self.app.toast("伴侣通道暂不支持从手机下载，请用数据线连接", "warn")
            return
        items = self.remote_pane.list.selectedItems()
        if not items:
            self.app.toast("先在右侧选中文件", "warn")
            return
        jobs = []
        for item in items:
            if bool(item.data(Qt.UserRole + 1)):
                continue
            jobs.append(
                (
                    Path(str(item.data(Qt.UserRole))),
                    "down",
                    int(item.data(Qt.UserRole + 2) or 0),
                )
            )
        if not jobs:
            self.app.toast("暂不支持下载文件夹", "warn")
            return
        self._run_transfers(jobs, dev)

    def send_files(self, paths: list[Path]) -> None:
        """供窗口拖拽调用。"""
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接，无法发送文件", "err")
            return
        jobs = []
        for raw in paths:
            path = Path(raw)
            if path.is_file():
                jobs.append((path, "up", path.stat().st_size))
        if not jobs:
            self.app.toast("暂不支持发送文件夹", "warn")
            return
        self._run_transfers(jobs, dev)

    def ensure_local(self, remote: str) -> Path | None:
        """把手机文件拉到接收目录，供拖拽出窗口使用。"""
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接", "err")
            return None
        if self._is_companion():
            self.app.toast("伴侣通道暂不支持从手机取文件，请用数据线连接", "warn")
            return None
        dest = Path(CFG.transfer_dir or default_transfer_dir())
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / Path(remote).name
        if target.exists() and target.stat().st_size > 0:
            return target
        self.app.toast(f"正在准备 {Path(remote).name}…")
        ok, _msg = self.app.adb.pull(dev.serial, remote, dest)
        if ok and target.exists():
            return target
        self.app.toast("取回文件失败", "err")
        return None

    # ------------------------------------------------------------- queue
    def _run_transfers(self, jobs, dev) -> None:
        if self._busy:
            self.app.toast("已有传输任务在进行", "warn")
            return
        if not jobs:
            return
        self._busy = True
        self._jobs = [(Path(p), d, int(s)) for p, d, s in jobs]
        self._job_index = 0
        self._results = []
        self._dest = Path(CFG.transfer_dir or default_transfer_dir())
        self._dest.mkdir(parents=True, exist_ok=True)
        self._device = dev
        self.action_bar.hide_bar()
        self.local_pane.list.clearSelection()
        self.remote_pane.list.clearSelection()
        self._start_next()

    def _start_next(self) -> None:
        if self._job_index >= len(self._jobs):
            self._finish_batch()
            return
        path, direction, size = self._jobs[self._job_index]
        self._active_task = _Task(path.name, direction, size)
        self.task_hud.begin(path.name, direction, size)
        if direction == "down" and size <= 0:
            self.task_hud.bar.set_indeterminate(True)
        if self._is_companion():
            if direction == "down":
                self._complete_current(False, "伴侣通道暂不支持下载")
                return
            self._pending_companion = path.name
            ok = bool(self.app.server.send_file(str(path)))
            if not ok:
                self._complete_current(False, "伴侣通道未连接")
                return
            QTimer.singleShot(45000, lambda n=path.name: self._companion_timeout(n))
            return
        dev = self._device
        if direction == "up":
            fn = lambda: self.app.adb.push(dev.serial, path, self.remote_dir)
        else:
            fn = lambda: self.app.adb.pull(dev.serial, str(path), self._dest)
        self.app.async_call(fn, self._on_adb_result, self._on_adb_error)

    def _companion_timeout(self, name: str) -> None:
        task = self._active_task
        if task is not None and task.name == name and task.direction == "up":
            self._complete_current(False, "传输超时")

    def _on_adb_result(self, result) -> None:
        if isinstance(result, tuple) and len(result) >= 2:
            ok, msg = bool(result[0]), str(result[1])
        else:
            ok, msg = False, str(result)
        self._complete_current(ok, msg)

    def _on_adb_error(self, message: str) -> None:
        self._complete_current(False, str(message))

    def _complete_current(self, ok: bool, message: str) -> None:
        task = self._active_task
        if task is None:
            return
        if ok and task.total > 0:
            task.done = task.total
        speed = task.speed()
        self._active_task = None
        self._pending_companion = ""
        self.task_hud.finish(ok)
        self._show_rate(task.direction, 0.0)
        self.record_panel.add_record(
            task.name, task.direction, task.total, ok, message, speed
        )
        self._results.append((task.name, ok, message))
        self._job_index += 1
        if self._job_index < len(self._jobs):
            QTimer.singleShot(240, self._start_next)
        else:
            QTimer.singleShot(360, self._finish_batch)

    def _finish_batch(self) -> None:
        if not self._busy:
            return
        self._busy = False
        total = len(self._results)
        ok_count = sum(1 for _, ok, _ in self._results if ok)
        self._jobs = []
        self._job_index = 0
        self._active_task = None
        self.refresh_local()
        self.refresh_remote()
        if total:
            self.app.toast(
                f"传输完成 {ok_count}/{total}" if ok_count else "传输失败",
                "ok" if ok_count else "err",
            )

    # ------------------------------------------------------------- drag
    def dragEnterEvent(self, e) -> None:
        if e.source() is self.remote_pane.list:
            e.ignore()
            return
        if e.mimeData().hasUrls():
            self._drag_depth += 1
            self.drag_active_changed.emit(True)
            self.drop_overlay.setGeometry(self.rect())
            self.drop_overlay.show()
            self.drop_overlay.raise_()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:
        self._drag_depth = max(0, self._drag_depth - 1)
        if self._drag_depth == 0:
            self.drag_active_changed.emit(False)
            self.drop_overlay.hide()
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self._drag_depth = 0
        self.drag_active_changed.emit(False)
        self.drop_overlay.hide()
        if e.source() is self.remote_pane.list:
            e.ignore()
            return
        paths = [
            Path(u.toLocalFile())
            for u in e.mimeData().urls()
            if u.isLocalFile()
        ]
        if paths:
            self.send_files(paths)
            e.acceptProposedAction()
        else:
            e.ignore()
