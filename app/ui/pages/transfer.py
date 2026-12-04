"""文件互传页：电脑 ↔ 手机，支持拖拽上传与下载队列。"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDrag, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...paths import default_transfer_dir, human_size
from ...settings import CFG
from .. import icons
from ..theme import ACCENT, OK, TEXT, TEXT2, TEXT3
from ..widgets import Chip, ElidedLabel, HLine, IconButton
from .common import card, h3, mono, mute

REMOTE_DIR = "/sdcard/Download"


class FileList(QListWidget):
    """带居中空态文案的文件列表。"""

    def __init__(self, empty_text: str = "", parent=None):
        super().__init__(parent)
        self.empty_text = empty_text

    def set_empty_text(self, text: str) -> None:
        self.empty_text = text
        self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.count() > 0 or not self.empty_text:
            return
        p = QPainter(self.viewport())
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(TEXT3))
        p.drawText(self.viewport().rect().adjusted(12, 0, -12, 0), Qt.AlignCenter, self.empty_text)


class RemoteList(FileList):
    """手机端文件列表：支持把文件直接拖到资源管理器。"""

    def __init__(self, page: "TransferPage", parent=None):
        super().__init__("", parent)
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


class TransferPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setAcceptDrops(True)
        self.local_dir = Path(CFG.transfer_dir or default_transfer_dir())
        self.local_dir.mkdir(parents=True, exist_ok=True)
        self._busy = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Chip("把文件拖进窗口即可发送"))
        head.addStretch(1)
        self.status = mute("", 12)
        head.addWidget(self.status)
        self.btn_open = QPushButton("打开接收文件夹")
        self.btn_open.setCursor(Qt.PointingHandCursor)
        self.btn_open.clicked.connect(self._open_local)
        head.addWidget(self.btn_open)
        root.addLayout(head)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        # ------------------------------------------------------------- 电脑
        lcard, ll, _ = card(padding=(12, 10, 12, 10), spacing=8)
        lh = QHBoxLayout()
        lh.setSpacing(6)
        lh.addWidget(QLabel("电脑"))
        lh.addWidget(ElidedLabel(str(self.local_dir), color=TEXT3, size=11), 1)
        pick = IconButton("folder", "选择文件夹", 26, 14)
        pick.clicked.connect(self._pick_dir)
        lh.addWidget(pick)
        ref = IconButton("refresh", "刷新", 26, 14)
        ref.clicked.connect(self.refresh_local)
        lh.addWidget(ref)
        ll.addLayout(lh)
        self.local_list = FileList("这个文件夹是空的\n把文件拖进窗口，或点右侧按钮发送")
        self.local_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.local_list.setStyleSheet(
            "QListWidget::item { padding: 7px 6px; border-radius: 6px; color: #A7B0BF; }"
            "QListWidget::item:selected { background: #232B36; color: #E7EAF0; }"
            "QListWidget::item:hover { background: #1B212A; }"
        )
        ll.addWidget(self.local_list, 1)
        self.btn_upload = QPushButton("发送到手机 →")
        self.btn_upload.setCursor(Qt.PointingHandCursor)
        self.btn_upload.clicked.connect(self.upload)
        ll.addWidget(self.btn_upload)
        cols.addWidget(lcard, 1)

        # ------------------------------------------------------ 中间提示列
        mid = QVBoxLayout()
        mid.setSpacing(8)
        mid.addStretch(1)
        arrow = QLabel()
        arrow.setPixmap(icons.pixmap("transfer", 22, TEXT3))
        arrow.setAlignment(Qt.AlignCenter)
        mid.addWidget(arrow)
        tip = QLabel("拖拽到窗口任意位置\n即可发送到手机")
        tip.setAlignment(Qt.AlignCenter)
        tip.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        mid.addWidget(tip)
        mid.addStretch(1)
        cols.addLayout(mid, 0)

        # ------------------------------------------------------------- 手机
        rcard, rl, _ = card(padding=(12, 10, 12, 10), spacing=8)
        rh = QHBoxLayout()
        rh.setSpacing(6)
        rh.addWidget(QLabel("手机"))
        self.remote_path = ElidedLabel(REMOTE_DIR, color=TEXT3, size=11)
        rh.addWidget(self.remote_path, 1)
        self.btn_refresh_remote = IconButton("refresh", "刷新手机目录", 26, 14)
        self.btn_refresh_remote.clicked.connect(self.refresh_remote)
        rh.addWidget(self.btn_refresh_remote)
        rl.addLayout(rh)
        self.remote_list = RemoteList(self)
        self.remote_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.remote_list.setStyleSheet(
            "QListWidget::item { padding: 7px 6px; border-radius: 6px; color: #A7B0BF; }"
            "QListWidget::item:selected { background: #232B36; color: #E7EAF0; }"
            "QListWidget::item:hover { background: #1B212A; }"
        )
        rl.addWidget(self.remote_list, 1)
        self.btn_download = QPushButton("← 下载到电脑")
        self.btn_download.setCursor(Qt.PointingHandCursor)
        self.btn_download.clicked.connect(self.download)
        rl.addWidget(self.btn_download)
        cols.addWidget(rcard, 1)

        root.addLayout(cols, 1)

        # ------------------------------------------------------------- 队列
        qcard, ql, _ = card("传输记录", padding=(12, 10, 12, 8), spacing=6)
        qcard.setFixedHeight(132)
        self.queue = QListWidget()
        self.queue.setStyleSheet("QListWidget::item { padding: 5px 6px; color: #9BA4B4; }")
        hint = QListWidgetItem("还没有传输记录，发送或下载后会在这里列出")
        hint.setFlags(Qt.NoItemFlags)
        self.queue.addItem(hint)
        ql.addWidget(self.queue, 1)
        root.addWidget(qcard)

        QTimer.singleShot(500, self.refresh_local)

    # -------------------------------------------------------------- listing
    def refresh_local(self) -> None:
        self.local_list.clear()
        try:
            entries = sorted(
                os.scandir(self.local_dir),
                key=lambda e: (not e.is_dir(), e.name.lower()),
            )
        except OSError:
            return
        for e in entries[:300]:
            try:
                size = e.stat().st_size
            except OSError:
                size = 0
            item = QListWidgetItem(
                icons.icon("folder" if e.is_dir() else "download", 14, TEXT2),
                f"{e.name}    {human_size(size)}",
            )
            item.setData(Qt.UserRole, e.path)
            self.local_list.addItem(item)
        if not entries:
            self.local_list.set_empty_text("这个文件夹是空的\n把文件拖进窗口，或点右侧按钮发送")
        self.status.setText(f"{len(entries)} 个文件")

    def _is_companion(self) -> bool:
        dev = self.app.active_device()
        return getattr(self.app, "engine", "") == "companion" or bool(
            dev and getattr(dev, "serial", "").startswith("companion:")
        )

    def refresh_remote(self) -> None:
        dev = self.app.active_device()
        self.remote_list.clear()
        if dev is None:
            self.remote_list.set_empty_text("设备未连接\n连上手机后可浏览 Download 目录")
            return
        if self._is_companion():
            # 伴侣通道用自定义 TCP 协议，serial 是 companion:ip，不能拿去做 adb -s。
            # 手机端没有目录浏览协议，发送仍可用，落到手机「下载 / MirrorDeck」。
            self.remote_path.setText("手机 · 下载/MirrorDeck")
            self.remote_list.set_empty_text("伴侣通道不支持浏览手机目录\n发送文件会保存到手机「下载 / MirrorDeck」")
            self.btn_download.setEnabled(False)
            self.btn_refresh_remote.setEnabled(False)
            self.status.setText("伴侣通道 · 可发送文件")
            return
        self.remote_path.setText(REMOTE_DIR)
        self.btn_download.setEnabled(True)
        self.btn_refresh_remote.setEnabled(True)
        self.remote_list.set_empty_text("正在读取手机目录…")
        self.status.setText("读取手机目录…")
        self.app.async_call(
            lambda: self.app.adb.list_dir(dev.serial, REMOTE_DIR),
            self._on_remote,
            lambda m: self.app.toast(f"读取失败：{m}", "err"),
        )

    def _on_remote(self, items) -> None:
        self.remote_list.clear()
        for it in items:
            icon = "folder" if it["dir"] else "download"
            item = QListWidgetItem(icons.icon(icon, 14, TEXT2), f"{it['name']}    {human_size(it['size'])}")
            item.setData(Qt.UserRole, it["path"])
            self.remote_list.addItem(item)
        if not items:
            self.remote_list.set_empty_text("手机 Download 目录是空的")
        self.status.setText(f"手机 {len(items)} 个文件")

    # -------------------------------------------------------------- actions
    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择电脑端文件夹", str(self.local_dir))
        if d:
            self.local_dir = Path(d)
            self.refresh_local()

    def _open_local(self) -> None:
        try:
            os.startfile(str(self.local_dir))  # type: ignore[attr-defined]
        except Exception:
            pass

    def upload(self) -> None:
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接", "err")
            return
        paths = [i.data(Qt.UserRole) for i in self.local_list.selectedItems()]
        if not paths:
            self.app.toast("先在左侧选中文件", "warn")
            return
        self._run_transfers([(Path(p), "up") for p in paths], dev)

    def download(self) -> None:
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接", "err")
            return
        if self._is_companion():
            self.app.toast("伴侣通道暂不支持从手机下载，请用数据线连接", "warn")
            return
        remotes = [i.data(Qt.UserRole) for i in self.remote_list.selectedItems()]
        if not remotes:
            self.app.toast("先在右侧选中文件", "warn")
            return
        self._run_transfers([(Path(r), "down") for r in remotes], dev)

    def send_files(self, paths: list[Path]) -> None:
        """供主窗口拖拽调用。"""
        dev = self.app.active_device()
        if dev is None:
            self.app.toast("设备未连接，无法发送文件", "err")
            return
        self._run_transfers([(Path(p), "up") for p in paths], dev)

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

    def _run_transfers(self, jobs: list[tuple[Path, str]], dev) -> None:
        if self._busy:
            self.app.toast("已有传输任务在进行", "warn")
            return
        self._busy = True
        dest = Path(CFG.transfer_dir or default_transfer_dir())
        dest.mkdir(parents=True, exist_ok=True)

        if self._is_companion():
            # 扫码/附近的电脑走伴侣通道：上传走 PairingServer.send_file，
            # 不能再把 companion:ip 塞给 adb，否则就是 unknown host service。
            results = []
            for path, direction in jobs:
                if direction == "up":
                    ok = bool(self.app.server.send_file(str(path)))
                    results.append((f"↑ {path.name}", ok, "" if ok else "伴侣通道未连接"))
                else:
                    results.append((f"↓ {path.name}", False, "伴侣通道暂不支持下载"))
            self._on_done(results)
            return

        def work():
            results = []
            for path, direction in jobs:
                if direction == "up":
                    ok, msg = self.app.adb.push(dev.serial, path, REMOTE_DIR)
                    results.append((f"↑ {path.name}", ok, msg))
                else:
                    ok, msg = self.app.adb.pull(dev.serial, str(path), dest)
                    results.append((f"↓ {path.name}", ok, msg))
            return results

        self.status.setText(f"传输中 0/{len(jobs)}…")
        self.app.async_call(work, self._on_done, self._on_fail)

    def _on_done(self, results) -> None:
        self._busy = False
        if self.queue.count() and self.queue.item(0).flags() == Qt.NoItemFlags:
            self.queue.clear()
        ok_count = sum(1 for _, ok, _ in results if ok)
        for name, ok, msg in results:
            item = QListWidgetItem(
                icons.icon("check" if ok else "close", 12, OK if ok else "#E5625E"),
                f"{name}    {'完成' if ok else msg[:80]}",
            )
            self.queue.insertItem(0, item)
        self.status.setText(f"传输完成 {ok_count}/{len(results)}")
        self.refresh_local()
        self.refresh_remote()
        self.app.toast(f"传输完成 {ok_count}/{len(results)}", "ok" if ok_count else "err")

    def _on_fail(self, message: str) -> None:
        self._busy = False
        self.status.setText("传输失败")
        self.app.toast(f"传输失败：{message}", "err")

    # ---------------------------------------------------------- drag & drop
    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.send_files(paths)
            e.acceptProposedAction()
