"""照片页：左侧相册、右侧按天分组的照片网格，支持选择和传到电脑。"""
from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.adb import PhotoItem
from ...core import tools
from ...paths import appdata_dir, default_transfer_dir, human_size
from ...settings import CFG
from .. import icons
from ..theme import ACCENT, BG, BORDER, BORDER2, CARD, ELEV, ELEV2, ERR, HOVER, TEXT, TEXT2, TEXT3
from ..widgets import EmptyState, IconButton
from .common import LoadingOverlay, mute


def _sec(ts: int) -> float:
    return ts / 1000.0 if ts > 10_000_000_000 else ts


def _album_of(item: PhotoItem) -> str:
    return str(item.extra.get("bucket") or "手机照片")


def _day_key(ts: int) -> _dt.date | None:
    try:
        return _dt.datetime.fromtimestamp(_sec(ts)).date()
    except (OverflowError, OSError, ValueError):
        return None


def _day_label(ts: int) -> str:
    d = _day_key(ts)
    if d is None:
        return ""
    today = _dt.date.today()
    if d == today:
        return "今天"
    if d == today - _dt.timedelta(days=1):
        return "昨天"
    if d.year == today.year:
        return f"{d.month}月{d.day}日"
    return f"{d.year}年{d.month}月{d.day}日"


_THUMB_CACHE: dict[tuple[str, int, int, int], QPixmap] = {}
_THUMB_ORDER: list[tuple[str, int, int, int]] = []


def _rounded_pixmap(path: str, target: QSize, radius: int = 8) -> QPixmap:
    """按缩略图尺寸直接解码，缓存结果，避免每次刷新都解一张原图。"""
    if target.width() <= 0 or target.height() <= 0:
        return QPixmap()
    key = (str(path), target.width(), target.height(), radius)
    cached = _THUMB_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    # QImageReader 能在 JPEG 解码阶段就缩到目标尺寸；比先读整张 4K 截图再缩放
    # 省一个数量级的内存和 CPU，200 张照片一起刷新时差别很明显。
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    source = reader.size()
    if source.isValid():
        scaled_size = source.scaled(target, Qt.KeepAspectRatioByExpanding)
        if scaled_size.width() < target.width():
            scaled_size.setWidth(target.width())
        if scaled_size.height() < target.height():
            scaled_size.setHeight(target.height())
        reader.setScaledSize(scaled_size)
    image = reader.read()
    if image.isNull():
        # 少数手机直接给的 HEIF/特殊编码，QImageReader 不一定认；退回 QPixmap。
        scaled = QPixmap(str(path))
        if scaled.isNull():
            return QPixmap()
        scaled = scaled.scaled(target, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    else:
        scaled = QPixmap.fromImage(image)
    x = max(0, (scaled.width() - target.width()) // 2)
    y = max(0, (scaled.height() - target.height()) // 2)
    cropped = scaled.copy(x, y, target.width(), target.height())
    rounded = QPixmap(target)
    rounded.fill(Qt.transparent)
    p = QPainter(rounded)
    p.setRenderHint(QPainter.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, target.width(), target.height()), radius, radius)
    p.setClipPath(clip)
    p.drawPixmap(0, 0, cropped)
    p.end()

    _THUMB_CACHE[key] = rounded
    _THUMB_ORDER.append(key)
    while len(_THUMB_ORDER) > 260:
        old = _THUMB_ORDER.pop(0)
        _THUMB_CACHE.pop(old, None)
    return rounded


class PhotoLoader(QThread):
    ready = Signal(str, str)
    progress = Signal(int, int)

    def __init__(self, source, items: list, cache: Path, parent=None):
        super().__init__(parent)
        self.source = source
        self.items = items
        self.cache = cache
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        total = len(self.items)
        for i, it in enumerate(self.items):
            if self._stop:
                return
            try:
                local = self.source.pull_media(it, self.cache)
            except Exception:  # noqa: BLE001
                local = None
            if local:
                self.ready.emit(it.id, str(local))
            self.progress.emit(i + 1, total)


class SelectDot(QWidget):
    """缩略图右上角的选择圆点，点击只切换选中，不打开图片。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.selected = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

    def set_selected(self, on: bool) -> None:
        on = bool(on)
        if on != self.selected:
            self.selected = on
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1.2, 1.2, 21.6, 21.6)
        if self.selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ACCENT))
        else:
            p.setPen(QPen(QColor("#FFFFFF"), 1.4))
            p.setBrush(QColor(0, 0, 0, 110))
        p.drawEllipse(r)
        px = icons.pixmap("check", 13, "#20180A" if self.selected else "#FFFFFF")
        p.drawPixmap((self.width() - 13) // 2, (self.height() - 13) // 2, px)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)


class PhotoTile(QFrame):
    """参考项目的方格缩略图：图片铺满、日期角标、右上角选择圈。"""

    def __init__(self, item: PhotoItem, page, cell: int = 164, parent=None):
        super().__init__(parent)
        self.item = item
        self.page = page
        self._cell = cell
        self._path = ""
        self._selected = False
        self._hover = False
        self._day = ""
        self.setFixedSize(cell, cell)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)

        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setStyleSheet(f"background: {ELEV2}; border-radius: 8px;")
        self.image.setPixmap(icons.pixmap("image", 28, TEXT3))

        self.tint = QWidget(self)
        self.tint.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.tint.setAttribute(Qt.WA_StyledBackground, True)
        self.tint.setStyleSheet("background: rgba(228, 162, 84, 0.16); border-radius: 8px;")
        self.tint.hide()

        self.day = QLabel(self)
        self.day.setAlignment(Qt.AlignCenter)
        self.day.setStyleSheet(
            "background: rgba(0, 0, 0, 0.72); color: #FFFFFF; border-radius: 9px;"
            " padding: 2px 8px; font-size: 10px;"
        )
        self.day.hide()

        self.check = SelectDot(self)
        self.check.clicked.connect(lambda: self.page.toggle_select(self))
        self.check.hide()
        self.setToolTip(f"{item.name}\n{human_size(item.size)}")

        self._layout_children()
        if item.local:
            self.set_pixmap(item.local)

    def set_cell(self, cell: int) -> None:
        cell = max(96, int(cell))
        if cell == self._cell and self.width() == cell:
            return
        self._cell = cell
        self.setFixedSize(cell, cell)
        if self._path:
            self._apply_pixmap()
        self._layout_children()

    def _layout_children(self) -> None:
        m = 4
        inner = max(1, self.width() - m * 2)
        self.image.setGeometry(m, m, inner, inner)
        self.tint.setGeometry(m, m, inner, inner)
        if self._day:
            self.day.adjustSize()
            self.day.move(m + 8, m + 8)
        self.check.move(max(m, self.width() - m - 30), m + 6)
        self.tint.raise_()
        self.day.raise_()
        self.check.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._layout_children()

    def set_pixmap(self, path: str) -> None:
        self._path = path
        self._apply_pixmap()

    def _apply_pixmap(self) -> None:
        size = self.image.size()
        pm = _rounded_pixmap(self._path, size, 8)
        if not pm.isNull():
            self.image.setPixmap(pm)
            self.image.setStyleSheet("background: transparent; border-radius: 8px;")

    def set_day_label(self, text: str) -> None:
        self._day = text
        if text:
            self.day.setText(text)
            self.day.adjustSize()
            self.day.show()
        else:
            self.day.hide()
        self._layout_children()

    def set_selected(self, on: bool) -> None:
        on = bool(on)
        if on == self._selected:
            self._refresh_chrome()
            return
        self._selected = on
        self._refresh_chrome()
        self.update()

    def _refresh_chrome(self) -> None:
        self.tint.setVisible(self._selected)
        self.check.set_selected(self._selected)
        show_dot = self._selected or self._hover or getattr(self.page, "select_mode", False)
        self.check.setVisible(show_dot)
        self._layout_children()

    def enterEvent(self, e) -> None:
        self._hover = True
        self._refresh_chrome()
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self._refresh_chrome()
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            if self.page.select_mode or self._selected:
                self.page.toggle_select(self)
            else:
                self.page.preview(self)
            e.accept()
            return
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(3.5, 3.5, max(1, self.width() - 7), max(1, self.height() - 7))
        p.setBrush(QColor(ELEV))
        if self._selected:
            p.setPen(QPen(QColor(ACCENT), 2))
        elif self._hover:
            p.setPen(QPen(QColor(BORDER2), 1))
        else:
            p.setPen(QPen(QColor(BORDER), 1))
        p.drawRoundedRect(r, 10, 10)
        p.end()


class AlbumRow(QWidget):
    clicked = Signal(str)

    def __init__(self, name: str, count: int, page, parent=None):
        super().__init__(parent)
        self.name = name
        self.page = page
        self._selected = False
        self._hover = False
        self.setFixedHeight(54)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 10, 2)
        lay.setSpacing(10)

        self.cover = QLabel()
        self.cover.setFixedSize(36, 36)
        self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setStyleSheet(f"background: {ELEV2}; border-radius: 8px;")
        self.cover.setPixmap(icons.pixmap("image", 16, TEXT3))
        lay.addWidget(self.cover, 0)

        box = QVBoxLayout()
        box.setSpacing(1)
        self.title = QLabel(name)
        self.title.setStyleSheet(f"color: {TEXT2}; font-size: 13px; background: transparent;")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        box.addWidget(self.title)
        self.count = QLabel(str(count))
        self.count.setStyleSheet(f"color: {TEXT3}; font-size: 11px; background: transparent;")
        box.addWidget(self.count)
        lay.addLayout(box, 1)

    def set_selected(self, on: bool) -> None:
        self._selected = bool(on)
        self.title.setStyleSheet(
            f"color: {TEXT if self._selected else TEXT2}; font-size: 13px; background: transparent;"
        )
        self.count.setStyleSheet(
            f"color: {TEXT2 if self._selected else TEXT3}; font-size: 11px; background: transparent;"
        )
        self.update()

    def set_cover(self, path: str) -> None:
        if not path:
            return
        pm = _rounded_pixmap(path, QSize(36, 36), 8)
        if not pm.isNull():
            self.cover.setPixmap(pm)
            self.cover.setStyleSheet("background: transparent; border-radius: 8px;")

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.name)
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(HOVER))
            p.drawRoundedRect(self.rect().adjusted(1, 2, -1, -2), 10, 10)
        elif self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ELEV))
            p.drawRoundedRect(self.rect().adjusted(1, 2, -1, -2), 10, 10)
        p.end()


class PreviewDialog(QDialog):
    def __init__(self, path: str, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(900, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        frame = QFrame()
        frame.setStyleSheet(f"background: {BG}; border: 1px solid {BORDER2}; border-radius: 12px;")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(10, 10, 10, 10)
        fl.setSpacing(8)

        label = QLabel()
        pm = QPixmap(path)
        if not pm.isNull():
            label.setPixmap(pm.scaled(self.size() - QSize(40, 70), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        label.setAlignment(Qt.AlignCenter)
        fl.addWidget(label, 1)

        bar = QHBoxLayout()
        bar.setContentsMargins(6, 0, 6, 0)
        cap = QLabel(title)
        cap.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        bar.addWidget(cap)
        bar.addStretch(1)
        close = QPushButton("关闭")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        fl.addLayout(bar)
        lay.addWidget(frame)


class DeletePhotosDialog(QDialog):
    """删除照片的深色确认框，别再落回系统那个灰白色 MessageBox。"""

    def __init__(self, parent, count: int):
        super().__init__(parent)
        self.setWindowTitle("删除照片")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(500)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)

        shell = QFrame()
        shell.setObjectName("DeleteShell")
        shell.setStyleSheet(
            f"QFrame#DeleteShell {{ background: {CARD}; border: 1px solid #3A2C2A;"
            " border-radius: 16px; }}"
        )
        shadow = QGraphicsDropShadowEffect(shell)
        shadow.setBlurRadius(54)
        shadow.setOffset(0, 18)
        shadow.setColor(QColor(0, 0, 0, 170))
        shell.setGraphicsEffect(shadow)
        outer.addWidget(shell)

        lay = QVBoxLayout(shell)
        lay.setContentsMargins(24, 22, 22, 20)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(12)
        badge = QFrame()
        badge.setFixedSize(40, 40)
        badge.setStyleSheet(
            "QFrame { background: #2A1B1A; border: 1px solid #4A2C29; border-radius: 11px; }"
        )
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(0, 0, 0, 0)
        bi = QLabel()
        bi.setPixmap(icons.pixmap("trash", 19, ERR))
        bi.setAlignment(Qt.AlignCenter)
        bl.addWidget(bi)
        head.addWidget(badge, 0, Qt.AlignVCenter)

        tcol = QVBoxLayout()
        tcol.setSpacing(3)
        title = QLabel("删除照片")
        tf = QFont("Microsoft YaHei UI")
        tf.setPixelSize(16)
        tf.setWeight(QFont.DemiBold)
        title.setFont(tf)
        title.setStyleSheet(f"QLabel {{ color: {TEXT}; background: transparent; }}")
        tcol.addWidget(title)
        sub = QLabel("手机相册中的照片会被直接移除")
        sub.setStyleSheet(f"QLabel {{ color: {TEXT3}; font-size: 11.5px; background: transparent; }}")
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)

        close = QPushButton()
        close.setFixedSize(26, 26)
        close.setIcon(icons.icon("close", 13, TEXT3))
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 7px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        close.clicked.connect(self.reject)
        head.addWidget(close, 0, Qt.AlignTop)
        lay.addLayout(head)

        lay.addSpacing(20)
        msg = QLabel(
            f"确定删除手机上的 <span style='color:{ERR}; font-weight:600;'>{count} 张照片</span>？"
        )
        msg.setTextFormat(Qt.RichText)
        msg.setWordWrap(True)
        msg.setStyleSheet(
            f"QLabel {{ color: {TEXT}; font-size: 14px; background: transparent; }}"
        )
        lay.addWidget(msg)

        lay.addSpacing(12)
        warn_row = QHBoxLayout()
        warn_row.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(6, 6)
        dot.setStyleSheet(f"background: {ERR}; border-radius: 3px;")
        warn_row.addWidget(dot, 0, Qt.AlignTop)
        warn = QLabel("删除后无法恢复，请确认这些照片已经备份。")
        warn.setWordWrap(True)
        warn.setStyleSheet(f"QLabel {{ color: {TEXT3}; font-size: 12px; background: transparent; }}")
        warn_row.addWidget(warn, 1)
        lay.addLayout(warn_row)

        lay.addSpacing(22)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)

        cancel = QPushButton("取消")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.setFixedSize(104, 36)
        cancel.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {TEXT2};"
            f" border: 1px solid {BORDER2}; border-radius: 10px; font-size: 12.5px; }}"
            f"QPushButton:hover {{ background: {HOVER}; color: {TEXT}; border-color: #46515F; }}"
        )
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)

        ok = QPushButton("删除")
        ok.setCursor(Qt.PointingHandCursor)
        ok.setFixedSize(116, 36)
        ok.setStyleSheet(
            f"QPushButton {{ background: {ERR}; color: #1B0F0E; border: none;"
            " border-radius: 10px; font-size: 12.5px; font-weight: 600; }"
            "QPushButton:hover { background: #F07A74; }"
            "QPushButton:pressed { background: #D2504C; }"
        )
        ok.clicked.connect(self.accept)
        btns.addWidget(ok)
        lay.addLayout(btns)

        cancel.setDefault(True)
        cancel.setFocus()
        ok.setDefault(False)
        ok.setAutoDefault(False)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.reject()
            return
        super().keyPressEvent(event)


class PhotosPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.items: list[PhotoItem] = []
        self.albums: dict[str, list[PhotoItem]] = {}
        self.album_rows: dict[str, AlbumRow] = {}
        self.tiles: dict[str, PhotoTile] = {}
        self.selected: set[str] = set()
        self.current_album = "全部照片"
        self.select_mode = False
        self.loader: PhotoLoader | None = None
        self._deleting: list[PhotoItem] = []
        self._cols = 0
        self._grid_items: list[PhotoItem] = []
        self._cell = 164
        self._thumb_queue: list[tuple[str, PhotoTile]] = []
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.timeout.connect(self._drain_thumbs)
        self._loaded_once = False
        self._pending_render = False
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(90)
        self._resize_timer.timeout.connect(self._render_grid)

        self.setObjectName("PhotosPage")
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setStyleSheet(
            f"QPushButton#PageBtn {{ background: {ELEV2}; border: 1px solid {BORDER};"
            f" border-radius: 16px; padding: 0 14px; color: {TEXT2}; font-size: 12px; }}"
            f"QPushButton#PageBtn:hover {{ background: {HOVER}; border-color: {BORDER2}; color: {TEXT}; }}"
            f"QPushButton#PageBtn:pressed {{ background: {ELEV}; }}"
            f"QPushButton#DangerBtn {{ background: {ELEV2}; border: 1px solid {BORDER};"
            f" border-radius: 16px; padding: 0 14px; color: #E5625E; font-size: 12px; }}"
            f"QPushButton#DangerBtn:hover {{ background: #38211F; border-color: #6E3A36; color: #F07A74; }}"
            f"QPushButton#DangerBtn:pressed {{ background: #2A1B19; }}"
            f"QPushButton#DangerBtn:disabled {{ color: #6B514C; border-color: {BORDER}; }}"
            f"QPushButton#Primary {{ background: {ACCENT}; border: none; border-radius: 16px;"
            " padding: 0 16px; color: #1C1305; font-size: 12px; font-weight: 600; }"
            f"QPushButton#Primary:hover {{ background: #EFB268; }}"
            f"QPushButton#GhostBtn {{ background: transparent; border: none; color: {TEXT2};"
            " padding: 0 9px; font-size: 12px; }"
            f"QPushButton#GhostBtn:hover {{ color: {TEXT}; background: {ELEV}; border-radius: 8px; }}"
            f"QLabel#PhotoTitle {{ color: {TEXT}; font-size: 26px; font-weight: 700; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("照片")
        title.setObjectName("PhotoTitle")
        head.addWidget(title)
        head.addStretch(1)
        root.addLayout(head)

        self.body = QWidget()
        body_lay = QHBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)

        # ------------------------------------------------------------ 左：相册
        self.album_pane = QWidget()
        self.album_pane.setFixedWidth(248)
        ap = QVBoxLayout(self.album_pane)
        ap.setContentsMargins(0, 0, 0, 0)
        ap.setSpacing(0)

        album_head = QWidget()
        album_head.setFixedHeight(48)
        ah = QHBoxLayout(album_head)
        ah.setContentsMargins(10, 0, 10, 0)
        ah.setSpacing(6)
        albums_title = QLabel("相册")
        albums_title.setStyleSheet(f"color: {TEXT3}; font-size: 12px; font-weight: 600;")
        ah.addWidget(albums_title)
        ah.addStretch(1)
        refresh = IconButton("refresh", "重新读取照片", 28, 15)
        refresh.set_tint(TEXT2)
        refresh.clicked.connect(self.reload)
        ah.addWidget(refresh)
        ap.addWidget(album_head)

        self.album_scroll = QScrollArea()
        self.album_scroll.setWidgetResizable(True)
        self.album_scroll.setFrameShape(QFrame.NoFrame)
        self.album_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.album_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.album_host = QWidget()
        self.album_host.setStyleSheet("background: transparent;")
        self.album_lay = QVBoxLayout(self.album_host)
        self.album_lay.setContentsMargins(0, 0, 0, 12)
        self.album_lay.setSpacing(2)
        self.album_lay.addStretch(1)
        self.album_scroll.setWidget(self.album_host)
        ap.addWidget(self.album_scroll, 1)
        body_lay.addWidget(self.album_pane, 0)

        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet(f"background: {BORDER};")
        body_lay.addWidget(sep, 0)

        # ------------------------------------------------------------ 右：工具栏 + 网格
        self.right = QWidget()
        right_lay = QVBoxLayout(self.right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self.toolbar = QStackedWidget()
        self.toolbar.setFixedHeight(56)
        self.normal_bar = QWidget()
        nb = QHBoxLayout(self.normal_bar)
        nb.setContentsMargins(20, 0, 16, 0)
        nb.setSpacing(9)
        self.album_title = QLabel("全部照片")
        self.album_title.setStyleSheet(f"color: {TEXT}; font-size: 16px; font-weight: 600;")
        nb.addWidget(self.album_title)
        self.album_count = QLabel("0 项")
        self.album_count.setStyleSheet(f"color: {TEXT3}; font-size: 11px; padding-top: 3px;")
        nb.addWidget(self.album_count)
        nb.addStretch(1)
        self.btn_camera = QPushButton("拍照")
        self.btn_camera.setObjectName("PageBtn")
        self.btn_camera.setFixedHeight(32)
        self.btn_camera.setIcon(icons.icon("camera", 14, TEXT2))
        self.btn_camera.setCursor(Qt.PointingHandCursor)
        self.btn_camera.clicked.connect(self.take_photo)
        nb.addWidget(self.btn_camera)
        self.btn_scan = QPushButton("扫描文档")
        self.btn_scan.setObjectName("PageBtn")
        self.btn_scan.setFixedHeight(32)
        self.btn_scan.setIcon(icons.icon("scan", 14, TEXT2))
        self.btn_scan.setCursor(Qt.PointingHandCursor)
        self.btn_scan.setToolTip("用手机拍纸质文档，自动裁边、拉平并保存到电脑")
        self.btn_scan.clicked.connect(self.scan_document)
        nb.addWidget(self.btn_scan)
        self.folder_btn = QPushButton(self._folder_name())
        self.folder_btn.setObjectName("PageBtn")
        self.folder_btn.setFixedHeight(32)
        self.folder_btn.setMaximumWidth(360)
        self.folder_btn.setIcon(icons.icon("folder", 14, TEXT2))
        self.folder_btn.setCursor(Qt.PointingHandCursor)
        self.folder_btn.setToolTip("选择照片和扫描件的保存目录")
        self.folder_btn.clicked.connect(self.choose_folder)
        nb.addWidget(self.folder_btn)
        self.btn_select = QPushButton("选择")
        self.btn_select.setObjectName("PageBtn")
        self.btn_select.setFixedHeight(32)
        self.btn_select.setIcon(icons.icon("check", 14, TEXT2))
        self.btn_select.setCursor(Qt.PointingHandCursor)
        self.btn_select.clicked.connect(self.enter_select)
        nb.addWidget(self.btn_select)
        self.toolbar.addWidget(self.normal_bar)

        self.select_bar = QWidget()
        sb = QHBoxLayout(self.select_bar)
        sb.setContentsMargins(10, 0, 16, 0)
        sb.setSpacing(7)
        cancel = IconButton("close", "取消选择", 28, 15)
        cancel.set_tint(TEXT2)
        cancel.clicked.connect(self.exit_select)
        sb.addWidget(cancel)
        self.sel_title = QLabel("已选 0 项")
        self.sel_title.setStyleSheet(f"color: {TEXT}; font-size: 15px; font-weight: 600;")
        sb.addWidget(self.sel_title)
        self.btn_all = QPushButton("全选")
        self.btn_all.setObjectName("GhostBtn")
        self.btn_all.setFixedHeight(28)
        self.btn_all.setCursor(Qt.PointingHandCursor)
        self.btn_all.clicked.connect(self.toggle_all)
        sb.addWidget(self.btn_all)
        sb.addStretch(1)
        self.btn_delete = QPushButton("删除")
        self.btn_delete.setObjectName("DangerBtn")
        self.btn_delete.setFixedHeight(32)
        self.btn_delete.setIcon(icons.icon("trash", 14, "#E5625E"))
        self.btn_delete.setCursor(Qt.PointingHandCursor)
        self.btn_delete.clicked.connect(self.delete_selected)
        sb.addWidget(self.btn_delete)
        self.btn_copy = QPushButton("复制路径")
        self.btn_copy.setObjectName("PageBtn")
        self.btn_copy.setFixedHeight(32)
        self.btn_copy.setIcon(icons.icon("copy", 14, TEXT2))
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.clicked.connect(self.copy_paths)
        sb.addWidget(self.btn_copy)
        self.btn_transfer = QPushButton("传输到电脑")
        self.btn_transfer.setObjectName("Primary")
        self.btn_transfer.setFixedHeight(32)
        self.btn_transfer.setIcon(icons.icon("download", 14, "#20180A"))
        self.btn_transfer.setCursor(Qt.PointingHandCursor)
        self.btn_transfer.clicked.connect(self.transfer)
        sb.addWidget(self.btn_transfer)
        self.toolbar.addWidget(self.select_bar)
        self.toolbar.setCurrentWidget(self.normal_bar)
        right_lay.addWidget(self.toolbar)

        header_line = QFrame()
        header_line.setFixedHeight(1)
        header_line.setStyleSheet(f"background: {BORDER};")
        right_lay.addWidget(header_line)

        self.day_bar = QWidget()
        self.day_bar.setFixedHeight(38)
        db = QHBoxLayout(self.day_bar)
        db.setContentsMargins(14, 6, 8, 0)
        db.setSpacing(0)
        self.day_banner = QLabel("")
        self.day_banner.setStyleSheet(
            f"background: {ELEV}; color: {TEXT2}; border-radius: 10px;"
            " padding: 3px 11px; font-size: 11px;"
        )
        db.addWidget(self.day_banner)
        db.addStretch(1)
        self.day_bar.hide()
        right_lay.addWidget(self.day_bar)

        self.content_stack = QStackedWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.grid_host = QWidget()
        self.grid_host.setStyleSheet("background: transparent;")
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(6, 8, 8, 24)
        self.grid.setSpacing(0)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        self.scroll.verticalScrollBar().valueChanged.connect(self._sync_day_banner)
        self.content_stack.addWidget(self.scroll)

        self.empty_host = QWidget()
        el = QVBoxLayout(self.empty_host)
        el.setContentsMargins(0, 0, 0, 0)
        self.empty_lay = el
        self.content_stack.addWidget(self.empty_host)
        right_lay.addWidget(self.content_stack, 1)

        self.progress = mute("", 11)
        self.progress.setFixedHeight(18)
        right_lay.addWidget(self.progress)
        body_lay.addWidget(self.right, 1)

        root.addWidget(self.body, 1)

        self.gate_host = QWidget()
        gl = QVBoxLayout(self.gate_host)
        gl.setContentsMargins(0, 0, 0, 0)
        self.gate = EmptyState(
            "image",
            "照片访问已关闭",
            "开启后可以在电脑上浏览手机照片，选中即可传输到电脑。",
            [("开启照片访问", self._enable)],
            self.gate_host,
            68,
        )
        gl.addWidget(self.gate)
        root.addWidget(self.gate_host, 1)
        self.gate_host.hide()
        self.loading = LoadingOverlay(self, "正在加载照片…", top_inset=52)

    # ------------------------------------------------------------ 页面生命周期
    def showEvent(self, e) -> None:
        super().showEvent(e)
        # QStackedWidget 在构造时也可能触发一次 showEvent；延后到页面真的可见
        # 再做加载/排版，否则会在 0 高度的 viewport 里把 200 个 tile 压成一列细条。
        if not self._loaded_once:
            self._loaded_once = True
            # 首次进页面先盖住内容，避免 60ms 里闪一下空网格。
            if (
                getattr(self, "loading", None) is not None
                and CFG.perm("gallery")
                and self.app.media_source() is not None
            ):
                self.loading.show_overlay()
            QTimer.singleShot(60, self._load_if_visible)
        else:
            QTimer.singleShot(20, self._refresh_after_show)

    def _load_if_visible(self) -> None:
        if not self.isVisible():
            return
        self.reload()

    def _refresh_after_show(self) -> None:
        if not self.isVisible():
            return
        if self._pending_render or not self.items:
            self._render_grid()
            return
        if any(not it.local for it in self.items):
            src = self.app.media_source()
            if src is not None and self.loader is None:
                self._start_loader(src)

    def hideEvent(self, e) -> None:
        # 离开照片页就停掉缩略图拉取，别让它在投屏时继续占用 ADB / CPU。
        self._stop_loader()
        super().hideEvent(e)

    # ------------------------------------------------------------ 页面外观
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        p.end()

    # ------------------------------------------------------------ 实时推送
    def on_new_photo(self, raw: dict) -> None:
        if not CFG.perm("gallery"):
            return
        try:
            item = PhotoItem(
                id=str(raw.get("id") or ""),
                name=str(raw.get("name") or "IMG"),
                size=int(raw.get("size") or 0),
                date=int(raw.get("date") or 0),
                mime=str(raw.get("mime") or "image/jpeg"),
                extra={"bucket": str(raw.get("album") or raw.get("bucket") or "手机照片")},
            )
        except (TypeError, ValueError):
            return
        if not item.id or any(x.id == item.id for x in self.items):
            return
        self.items.insert(0, item)
        self._rebuild_albums()
        self._render_grid()
        src = self.app.media_source()
        if src is not None:
            cache = appdata_dir() / "cache" / "photos"

            def _done(path) -> None:
                if path:
                    item.local = str(path)
                    tile = self.tiles.get(item.id)
                    if tile is not None:
                        tile.set_pixmap(item.local)
                    self._refresh_album_covers()

            self.app.async_call(
                lambda: src.pull_media(item, cache),
                _done,
                lambda _m: None,
            )

    # ------------------------------------------------------------ 数据加载
    def reload(self) -> None:
        if not CFG.perm("gallery"):
            self.loading.hide_overlay()
            self.body.hide()
            self.gate_host.show()
            return
        self.gate_host.hide()
        self.body.show()
        self.folder_btn.setText(self._folder_name())
        src = self.app.media_source()
        if src is None:
            self.loading.hide_overlay()
            self._stop_loader()
            self.items = []
            self._rebuild_albums()
            self._render_grid()
            self.progress.setText("")
            self._show_empty(
                "还没有连接设备",
                "连上手机后，手机里的照片会按相册和日期排在这里。",
                [("USB 连接", self.app.connect_usb), ("扫码配对", self.app.open_pairing)],
            )
            return
        self.progress.setText("正在读取照片索引…")
        self.loading.show_overlay()
        self.app.async_call(
            lambda: src.images(200),
            lambda items: self._on_index(src, items),
            self._on_error,
        )

    def _on_index(self, src, items) -> None:
        self.items = list(items)
        self.selected.clear()
        self.select_mode = False
        self.current_album = "全部照片"
        self._update_select_ui()
        self._rebuild_albums()
        self._render_grid()
        if not self.items:
            self.loading.hide_overlay()
            self.progress.setText("")
            self._show_empty("还没有照片", "手机尚未授权照片访问，或相册里暂时没有照片。")
            return
        self.loading.hide_overlay()
        self._start_loader(src)

    def _start_loader(self, src) -> None:
        self._stop_loader()
        cache = appdata_dir() / "cache" / "photos"
        self.loader = PhotoLoader(src, list(self.items), cache, self)
        self.loader.ready.connect(self._on_thumb)
        self.loader.progress.connect(self._on_progress)
        self.loader.start()

    def _stop_loader(self) -> None:
        if self.loader and self.loader.isRunning():
            self.loader.stop()
            self.loader.wait(250)
        self.loader = None

    def _on_thumb(self, item_id: str, path: str) -> None:
        item = next((x for x in self.items if x.id == item_id), None)
        if item is None:
            return
        item.local = path
        tile = self.tiles.get(item_id)
        if tile is not None:
            # 单张解码也可能要几十毫秒；放进批次里，别卡住滚动和动画
            self._queue_thumb(path, tile)
        self._refresh_album_covers()

    def _queue_thumb(self, path: str, tile: "PhotoTile") -> None:
        if not path:
            return
        self._thumb_queue.append((str(path), tile))
        if not self._thumb_timer.isActive():
            self._thumb_timer.start(0)

    def _drain_thumbs(self) -> None:
        """每轮只解几张，留出事件循环时间，避免 200 张一起解码把窗口卡成未响应。"""
        for _ in range(6):
            if not self._thumb_queue:
                break
            path, tile = self._thumb_queue.pop(0)
            try:
                tile.set_pixmap(path)
            except RuntimeError:
                # 页面重建时旧 tile 可能已经被 deleteLater
                pass
        if self._thumb_queue:
            self._thumb_timer.start(12)

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setText(f"缩略图 {done}/{total}")
        if done >= total:
            QTimer.singleShot(1200, lambda: self.progress.setText(""))

    def _on_error(self, message: str) -> None:
        self.loading.hide_overlay()
        self.progress.setText("")
        self._show_empty("读取照片失败", message, [("重试", self.reload)])

    # ------------------------------------------------------------ 相册
    def _album_names(self) -> list[str]:
        names = [name for name in self.albums if name != "全部照片"]
        names.sort(key=lambda n: (-len(self.albums[n]), n))
        return ["全部照片"] + names

    def _rebuild_albums(self) -> None:
        self.albums = {"全部照片": list(self.items)}
        for it in self.items:
            self.albums.setdefault(_album_of(it), []).append(it)
        if self.current_album not in self.albums:
            self.current_album = "全部照片"

        while self.album_lay.count():
            item = self.album_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.album_rows.clear()
        for name in self._album_names():
            row = AlbumRow(name, len(self.albums[name]), self)
            row.set_selected(name == self.current_album)
            row.clicked.connect(self.select_album)
            self.album_lay.addWidget(row)
            self.album_rows[name] = row
        self.album_lay.addStretch(1)
        self._refresh_album_covers()

    def _refresh_album_covers(self) -> None:
        for name, row in self.album_rows.items():
            items = self.albums.get(name, [])
            cover = next((it.local for it in items if it.local), "")
            if cover:
                row.set_cover(cover)

    def select_album(self, name: str) -> None:
        if name not in self.albums:
            return
        self.current_album = name
        self.selected.clear()
        self.select_mode = False
        self._update_select_ui()
        for album, row in self.album_rows.items():
            row.set_selected(album == name)
        self._render_grid()
        if not self._visible_items():
            self._show_empty("这个相册还没有照片", "回到「全部照片」看看，或重新读取手机照片。")

    # ------------------------------------------------------------ 网格
    def _visible_items(self) -> list[PhotoItem]:
        items = self.albums.get(self.current_album, self.items)
        return sorted(items, key=lambda m: getattr(m, "date", 0) or 0, reverse=True)

    def _clear_grid(self) -> None:
        self._thumb_timer.stop()
        self._thumb_queue.clear()
        self.tiles.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _render_grid(self) -> None:
        if not self.isVisible():
            # 隐藏时 viewport 尺寸不可信，等 showEvent 后再排一次
            self._pending_render = True
            return
        if self.scroll.viewport().height() < 60:
            # 刚切进照片页时布局还没算完，viewport 会是 0 高；这时排版会把
            # 每张卡片压成一条细线。等布局稳定后再排。
            self._pending_render = True
            QTimer.singleShot(50, self._render_grid)
            return
        self._pending_render = False
        items = self._visible_items()
        self.album_title.setText(self.current_album)
        self.album_count.setText(f"{len(items)} 项")
        self._clear_grid()
        if not items:
            self.grid_host.setMinimumHeight(0)
            self.day_bar.hide()
            self.content_stack.setCurrentWidget(self.empty_host)
            return

        self.content_stack.setCurrentWidget(self.scroll)
        self._grid_items = items
        self.day_bar.show()
        self.day_banner.setText(_day_label(items[0].date))
        width = self.scroll.viewport().width()
        if width < 200:
            width = max(560, self.width() - 270)
        cols = max(2, (width - 8) // 164)
        cell = max(120, min(220, (width - 8) // cols))
        self._cols = cols
        self._cell = cell
        rows = (len(items) + cols - 1) // cols
        # 和上一轮的行数可能不同，先把旧行高清掉，避免切相册后底下留一大片空白。
        for r in range(self.grid.rowCount()):
            self.grid.setRowMinimumHeight(r, 0)
        self.grid_host.setMinimumHeight(rows * cell + 32)
        for r in range(rows):
            self.grid.setRowMinimumHeight(r, cell)
        last_day = ""
        for i, it in enumerate(items):
            tile = PhotoTile(it, self, cell)
            day = _day_label(it.date)
            if day and day != last_day and i > 0:
                tile.set_day_label(day)
            if day:
                last_day = day
            tile.set_selected(it.id in self.selected)
            self.grid.addWidget(tile, i // cols, i % cols, Qt.AlignTop | Qt.AlignLeft)
            self.tiles[it.id] = tile
            if it.local:
                self._queue_thumb(it.local, tile)

    def _sync_day_banner(self, value: int) -> None:
        if not self._grid_items or not self.day_bar.isVisible():
            return
        idx = max(0, min(len(self._grid_items) - 1, int(value) // max(1, self._cell)))
        self.day_banner.setText(_day_label(self._grid_items[idx].date))

    def _show_empty(self, title: str, desc: str, actions=None) -> None:
        self.content_stack.setCurrentWidget(self.empty_host)
        self.day_bar.hide()
        while self.empty_lay.count():
            item = self.empty_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.empty_lay.addWidget(EmptyState("image", title, desc, actions, self.empty_host, 64))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if not self.items:
            return
        width = self.scroll.viewport().width()
        if width < 200:
            return
        cols = max(2, (width - 8) // 164)
        cell = max(120, min(220, (width - 8) // cols))
        if cols != self._cols or abs(cell - self._cell) > 1:
            # 拖动窗口时不要每一帧都重建 200 个 tile，等手停下来再排一次。
            self._resize_timer.start()

    # ------------------------------------------------------------ 选择
    def enter_select(self) -> None:
        if not self._visible_items():
            return
        self.select_mode = True
        self._update_select_ui()
        self._refresh_tile_chrome()

    def exit_select(self) -> None:
        self.select_mode = False
        self.selected.clear()
        for tile in self.tiles.values():
            tile.set_selected(False)
        self._update_select_ui()

    def toggle_select(self, tile: PhotoTile) -> None:
        tid = tile.item.id
        if tid in self.selected:
            self.selected.discard(tid)
            tile.set_selected(False)
        else:
            self.select_mode = True
            self.selected.add(tid)
            tile.set_selected(True)
        self._update_select_ui()
        self._refresh_tile_chrome()

    def toggle_all(self) -> None:
        items = self._visible_items()
        if items and len(self.selected) == len(items):
            self.selected.clear()
            for tile in self.tiles.values():
                tile.set_selected(False)
        else:
            self.select_mode = True
            self.selected = {it.id for it in items}
            for tile in self.tiles.values():
                tile.set_selected(True)
        self._update_select_ui()
        self._refresh_tile_chrome()

    def _update_select_ui(self) -> None:
        active = self.select_mode or bool(self.selected)
        self.toolbar.setCurrentWidget(self.select_bar if active else self.normal_bar)
        self.sel_title.setText(f"已选 {len(self.selected)} 项")
        total = len(self._visible_items())
        self.btn_all.setText("取消全选" if total and len(self.selected) == total else "全选")
        self.btn_delete.setEnabled(bool(self.selected) and not self._deleting)
        self.btn_copy.setEnabled(bool(self.selected))

    def _refresh_tile_chrome(self) -> None:
        for tile in self.tiles.values():
            tile._refresh_chrome()

    def preview(self, tile: PhotoTile) -> None:
        if not tile.item.local:
            self.app.toast("图片还没加载完", "warn")
            return
        PreviewDialog(tile.item.local, tile.item.name, self).exec()

    def copy_paths(self) -> None:
        paths = [self.tiles[t].item.local for t in self.selected if t in self.tiles and self.tiles[t].item.local]
        if not paths:
            self.app.toast("所选照片还没有缓存到本地", "warn")
            return
        self.app.copy_text("\n".join(paths), f"已复制 {len(paths)} 个路径")

    def delete_selected(self) -> None:
        if self._deleting:
            return
        if not self.selected:
            self.app.toast("先选中照片再删除", "warn")
            return
        chosen = [self.tiles[t].item for t in self.selected if t in self.tiles]
        if not chosen:
            return
        dlg = DeletePhotosDialog(self, len(chosen))
        if dlg.exec() != QDialog.Accepted:
            return
        src = self.app.media_source()
        if src is None:
            self.app.toast("设备未连接", "err")
            return
        self._deleting = chosen
        self._update_select_ui()
        self.progress.setText(f"正在删除 {len(chosen)} 张…")
        self.app.async_call(
            lambda: src.delete_media(chosen),
            self._delete_done,
            self._delete_fail,
        )

    def _delete_done(self, result) -> None:
        deleted_ids, err = result
        self._deleting = []
        self.progress.setText("")
        if deleted_ids:
            gone = set(deleted_ids)
            self.items = [it for it in self.items if it.id not in gone]
            self.selected -= gone
            self._rebuild_albums()
            self._render_grid()
            if not self.selected:
                self.select_mode = False
            if not self._visible_items():
                self._show_empty("照片已删除", "这个相册里没有照片了。")
            self._update_select_ui()
            if err:
                self.app.toast(f"已删除 {len(deleted_ids)} 张，部分失败：{err}", "warn")
            else:
                self.app.toast(f"已删除 {len(deleted_ids)} 张", "ok")
        else:
            self._update_select_ui()
            if err in ("cancelled", "已取消删除"):
                self.app.toast("已取消删除", "warn")
            else:
                self.app.toast(f"删除失败：{err or '手机没有删除任何照片'}", "err")

    def _delete_fail(self, message: str) -> None:
        self._deleting = []
        self.progress.setText("")
        self._update_select_ui()
        self.app.toast(f"删除失败：{message}", "err")

    @staticmethod
    def _folder_name() -> str:
        return str(Path(CFG.transfer_dir or default_transfer_dir()))

    def choose_folder(self) -> None:
        """参考项目的文件夹 Chip：点它选默认保存目录，而不是直接打开资源管理器。"""
        start = Path(CFG.transfer_dir or default_transfer_dir())
        chosen = QFileDialog.getExistingDirectory(self, "选择照片保存目录", str(start))
        if not chosen:
            return
        CFG.transfer_dir = chosen
        CFG.save()
        self.folder_btn.setText(self._folder_name())
        self.folder_btn.setToolTip(f"照片和扫描件会保存到这里：{chosen}")
        self.app.toast(f"保存目录已改为 {chosen}", "ok")

    def open_folder(self) -> None:
        dest = Path(CFG.transfer_dir or default_transfer_dir())
        try:
            dest.mkdir(parents=True, exist_ok=True)
            tools.open_url(str(dest))
        except Exception:  # noqa: BLE001
            self.app.toast("打不开照片保存目录", "warn")

    def scan_document(self) -> None:
        fn = getattr(self.app, "start_phone_camera", None)
        if fn is None:
            self.app.toast("当前版本不支持扫描文档", "warn")
            return
        fn("back", scan=True)

    def take_photo(self) -> None:
        fn = getattr(self.app, "start_phone_camera", None)
        if fn is None:
            self.app.toast("当前版本不支持从电脑拍照", "warn")
            return
        fn("back")

    # ------------------------------------------------------------ 传输
    def transfer(self) -> None:
        if not self.selected:
            self.app.toast("先选中照片再传输", "warn")
            return
        src = self.app.media_source()
        if src is None:
            self.app.toast("设备未连接", "err")
            return
        dest = Path(CFG.transfer_dir or default_transfer_dir())
        dest.mkdir(parents=True, exist_ok=True)
        chosen = [self.tiles[t].item for t in self.selected if t in self.tiles]
        self.progress.setText(f"正在传输 0/{len(chosen)}…")

        def work():
            count = 0
            for it in chosen:
                local = it.local
                if not local:
                    p = src.pull_media(it, appdata_dir() / "cache" / "photos")
                    local = str(p) if p else ""
                if local and Path(local).exists():
                    try:
                        shutil.copy2(local, dest / Path(local).name.split("_", 1)[-1])
                        count += 1
                    except OSError:
                        pass
            return count

        self.app.async_call(work, self._transfer_done, lambda m: self.app.toast(f"传输失败：{m}", "err"))

    def _transfer_done(self, count: int) -> None:
        self.progress.setText("")
        self.app.toast(f"已传输 {count} 张到 {CFG.transfer_dir}", "ok")
        self.exit_select()

    def _enable(self) -> None:
        CFG.set_perm("gallery", True)
        self.app.refresh_permission_ui()
        self.reload()
