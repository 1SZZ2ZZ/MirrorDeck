"""相册页：缩略图网格、选择、传输到电脑。"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.adb import PhotoItem
from ...paths import appdata_dir, default_transfer_dir, human_size
from ...settings import CFG
from .. import icons
from ..theme import ACCENT, BORDER, BORDER2, TEXT, TEXT2, TEXT3
from ..widgets import Chip, EmptyState, IconButton
from .common import card, h3, mono, mute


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


class PhotoTile(QFrame):
    def __init__(self, item, page, size: int = 148, parent=None):
        super().__init__(parent)
        self.item = item
        self.page = page
        self._size = size
        self._path = ""
        self.setFixedSize(size, size + 30)
        self.selected = False
        self.setObjectName("Tile")
        self.setStyleSheet(
            f"QFrame#Tile {{ background: #14181E; border: 1px solid {BORDER}; border-radius: 10px; }}"
            f"QFrame#Tile:hover {{ border-color: {BORDER2}; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 5)
        lay.setSpacing(4)

        self.image = QLabel()
        self.image.setFixedSize(size - 12, size - 12)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setStyleSheet("background: #0E1216; border-radius: 7px;")
        self.image.setPixmap(icons.pixmap("image", 26, "#3A424E"))
        lay.addWidget(self.image)

        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 2, 0)
        foot.setSpacing(4)
        name = QLabel(self._elide(item.name, size - 26))
        name.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        foot.addWidget(name, 1)
        self.mark = QLabel("")
        self.mark.setFixedSize(14, 14)
        foot.addWidget(self.mark)
        lay.addLayout(foot)
        self.setToolTip(f"{item.name}\n{human_size(item.size)}")

    @staticmethod
    def _elide(text: str, width: int) -> str:
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(11)
        return QFontMetrics(f).elidedText(text, Qt.ElideMiddle, max(40, width))

    def set_size(self, size: int) -> None:
        """列宽变化时跟着放大缩小，图片跟着重新裁一次。"""
        if size == self._size:
            return
        self._size = size
        self.setFixedSize(size, size + 30)
        self.image.setFixedSize(size - 12, size - 12)
        if self._path:
            self.set_pixmap(self._path)

    def set_pixmap(self, path: str) -> None:
        self._path = path
        pm = QPixmap(path)
        if pm.isNull():
            return
        target = self.image.size()
        scaled = pm.scaled(target, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        x = max(0, (scaled.width() - target.width()) // 2)
        y = max(0, (scaled.height() - target.height()) // 2)
        cropped = scaled.copy(x, y, target.width(), target.height())
        # 圆角遮罩，否则图片是直角，会把卡片的圆角盖掉
        rounded = QPixmap(target)
        rounded.fill(Qt.transparent)
        p = QPainter(rounded)
        p.setRenderHint(QPainter.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, target.width(), target.height(), 7, 7)
        p.setClipPath(clip)
        p.drawPixmap(0, 0, cropped)
        p.end()
        self.image.setPixmap(rounded)

    def set_selected(self, on: bool) -> None:
        self.selected = on
        if on:
            self.setStyleSheet(
                f"QFrame#Tile {{ background: #191E25; border: 1px solid {ACCENT}; border-radius: 10px; }}"
            )
            self.mark.setStyleSheet(f"background: {ACCENT}; border-radius: 7px;")
        else:
            self.setStyleSheet(
                f"QFrame#Tile {{ background: #14181E; border: 1px solid {BORDER}; border-radius: 10px; }}"
                f"QFrame#Tile:hover {{ border-color: {BORDER2}; }}"
            )
            self.mark.setStyleSheet("")

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.page.toggle_select(self)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.page.preview(self)


class PreviewDialog(QDialog):
    def __init__(self, path: str, title: str, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(900, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setStyleSheet("background: #0E1014; border: 1px solid #2A323D; border-radius: 12px;")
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

    def mousePressEvent(self, e) -> None:
        self.accept()


class PhotosPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.items: list = []
        self.tiles: dict[str, PhotoTile] = {}
        self.selected: set[str] = set()
        self.loader: PhotoLoader | None = None
        self._pending: list = []
        self._cols = 5

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.count_chip = Chip("—", "plain")
        bar.addWidget(self.count_chip)
        bar.addStretch(1)
        self.sel_label = mute("已选 0 项", 12)
        bar.addWidget(self.sel_label)
        self.btn_all = QPushButton("全选")
        self.btn_all.setCursor(Qt.PointingHandCursor)
        self.btn_all.clicked.connect(self.toggle_all)
        bar.addWidget(self.btn_all)
        self.btn_transfer = QPushButton("传输到电脑")
        self.btn_transfer.setObjectName("Primary")
        self.btn_transfer.setIcon(icons.icon("download", 14, "#20180A"))
        self.btn_transfer.setCursor(Qt.PointingHandCursor)
        self.btn_transfer.clicked.connect(self.transfer)
        bar.addWidget(self.btn_transfer)
        self.btn_copy = IconButton("copy", "复制所选文件路径", 30, 15)
        self.btn_copy.clicked.connect(self.copy_paths)
        bar.addWidget(self.btn_copy)
        self.btn_refresh = IconButton("refresh", "重新读取相册", 30, 15)
        self.btn_refresh.clicked.connect(self.reload)
        bar.addWidget(self.btn_refresh)
        root.addLayout(bar)

        self.stack_host = QWidget()
        hl = QVBoxLayout(self.stack_host)
        hl.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.stack_host, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        hl.addWidget(self.scroll, 1)

        self.hint_host = QWidget()
        hh = QVBoxLayout(self.hint_host)
        hh.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.hint_host, 1)
        self.hint_host.hide()

        self.gate_host = QWidget()
        gl = QVBoxLayout(self.gate_host)
        gl.setContentsMargins(0, 0, 0, 0)
        self.gate = EmptyState(
            "image",
            "相册访问已关闭",
            "开启后可以在电脑上浏览手机照片缩略图，选中即可传输到电脑。",
            [("开启相册访问", self._enable)],
            self.gate_host,
            68,
        )
        gl.addWidget(self.gate)
        hl.addWidget(self.gate_host)
        self.gate_host.hide()

        self.progress = mute("", 11)
        self.progress.setFixedHeight(16)
        root.addWidget(self.progress)

        QTimer.singleShot(400, self.reload)

    # ------------------------------------------------------------ 实时推送
    def on_new_photo(self, raw: dict) -> None:
        """手机拍完照推过来的新图：插到最前面，缩略图单独拉一张。"""
        if not CFG.perm("gallery"):
            return
        try:
            item = PhotoItem(
                id=str(raw.get("id") or ""),
                name=str(raw.get("name") or "IMG"),
                size=int(raw.get("size") or 0),
                date=int(raw.get("date") or 0),
                mime=str(raw.get("mime") or "image/jpeg"),
            )
        except (TypeError, ValueError):
            return
        if not item.id or any(x.id == item.id for x in self.items):
            return
        self.items.insert(0, item)
        count = len(self.items)
        self.count_chip.setText(f"{count} 张")
        tile = PhotoTile(item, self)
        self.tiles[item.id] = tile
        if self.hint_host.isVisible():
            self.hint_host.hide()
            self.scroll.show()
            self._set_actions_visible(True)
        self._relayout()
        src = self.app.media_source()
        if src is not None:
            cache = appdata_dir() / "cache" / "photos"
            def _done(path) -> None:
                # 页面可能已经重载过，旧 tile 被销毁就别再碰它
                if path and self.tiles.get(item.id) is tile:
                    tile.set_pixmap(str(path))

            self.app.async_call(
                lambda: src.pull_media(item, cache),
                _done,
                lambda _m: None,
            )

    # -------------------------------------------------------------- loading
    def _set_actions_visible(self, visible: bool) -> None:
        for w in (self.sel_label, self.btn_all, self.btn_transfer, self.btn_copy, self.btn_refresh):
            w.setVisible(visible)

    def reload(self) -> None:
        if not CFG.perm("gallery"):
            self.gate_host.show()
            self.scroll.hide()
            self.hint_host.hide()
            self.count_chip.setText("已关闭")
            self.count_chip.set_tone("plain")
            self._set_actions_visible(False)
            return
        self.gate_host.hide()
        src = self.app.media_source()
        if src is None:
            self.count_chip.setText("未连接")
            self._clear_grid()
            self._set_actions_visible(False)
            self._show_hint(
                "还没有连接设备",
                "连上手机后即可在这里浏览相册，选中照片直接传到电脑。",
                [("USB 连接", self.app.connect_usb), ("扫码配对", lambda: self.app.set_page("pair"))],
            )
            return
        self._set_actions_visible(True)
        self.hint_host.hide()
        self.scroll.show()
        self.count_chip.setText("读取中…")
        self.progress.setText("正在读取相册索引…")
        self.app.async_call(
            lambda: src.images(60),
            lambda items: self._on_index(src, items),
            self._on_error,
        )

    def _on_index(self, src, items) -> None:
        self.items = items
        self.selected.clear()
        self.count_chip.setText(f"{len(items)} 张")
        self._clear_grid()
        if not items:
            self._show_hint("相册里没有照片", "或手机尚未授权媒体访问")
            self.progress.setText("")
            self._set_actions_visible(False)
            return
        for it in items:
            tile = PhotoTile(it, self)
            self.tiles[it.id] = tile
            self._pending.append(it)
        self._relayout()
        self._start_loader(src)

    def _start_loader(self, src) -> None:
        if self.loader:
            self.loader.stop()
            self.loader.wait(300)
        cache = appdata_dir() / "cache" / "photos"
        self.loader = PhotoLoader(src, list(self._pending), cache, self)
        self.loader.ready.connect(self._on_thumb)
        self.loader.progress.connect(self._on_progress)
        self.loader.start()

    def _on_thumb(self, item_id: str, path: str) -> None:
        tile = self.tiles.get(item_id)
        if tile:
            tile.set_pixmap(path)

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setText(f"缩略图 {done}/{total}")
        if done >= total:
            QTimer.singleShot(1500, lambda: self.progress.setText(""))

    def _on_error(self, message: str) -> None:
        self.progress.setText("")
        self._show_hint("读取相册失败", message)

    # ---------------------------------------------------------------- grid
    def _clear_grid(self) -> None:
        self.tiles.clear()
        self._pending.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _show_hint(self, title: str, desc: str, actions=None) -> None:
        self.scroll.hide()
        self.hint_host.show()
        lay = self.hint_host.layout()
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        hint = EmptyState("image", title, desc, actions, self.hint_host, 64)
        lay.addWidget(hint)

    def _relayout(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
        width = max(600, self.scroll.viewport().width())
        gap = 12
        cols = max(3, (width + gap) // (148 + gap))
        tile_w = max(120, min(190, (width - (cols - 1) * gap) // cols))
        self._cols = cols
        for i, it in enumerate(self.items):
            tile = self.tiles.get(it.id)
            if tile is None:
                continue
            tile.set_size(tile_w)
            self.grid.addWidget(tile, i // cols, i % cols)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.items:
            self._relayout()

    # ------------------------------------------------------------- actions
    def toggle_select(self, tile: PhotoTile) -> None:
        tid = tile.item.id
        if tid in self.selected:
            self.selected.discard(tid)
            tile.set_selected(False)
        else:
            self.selected.add(tid)
            tile.set_selected(True)
        self.sel_label.setText(f"已选 {len(self.selected)} 项")
        self.btn_all.setText("取消全选" if len(self.selected) == len(self.items) and self.items else "全选")

    def toggle_all(self) -> None:
        if self.selected and len(self.selected) == len(self.items):
            for tile in self.tiles.values():
                tile.set_selected(False)
            self.selected.clear()
        else:
            for tid, tile in self.tiles.items():
                tile.set_selected(True)
                self.selected.add(tid)
        self.sel_label.setText(f"已选 {len(self.selected)} 项")
        self.btn_all.setText("取消全选" if len(self.selected) == len(self.items) and self.items else "全选")

    def preview(self, tile: PhotoTile) -> None:
        if not tile.item.local:
            self.app.toast("图片还没加载完", "warn")
            return
        dlg = PreviewDialog(tile.item.local, tile.item.name, self)
        dlg.exec()

    def copy_paths(self) -> None:
        paths = [self.tiles[t].item.local for t in self.selected if self.tiles[t].item.local]
        if not paths:
            self.app.toast("所选照片还没有缓存到本地", "warn")
            return
        self.app.copy_text("\n".join(paths), f"已复制 {len(paths)} 个路径")

    def transfer(self) -> None:
        if not self.selected:
            self.app.toast("先选中照片再传输", "warn")
            return
        src = self.app.media_source()
        dev = self.app.active_device()
        if dev is None:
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

    def _enable(self) -> None:
        CFG.set_perm("gallery", True)
        self.app.refresh_permission_ui()
        self.reload()
