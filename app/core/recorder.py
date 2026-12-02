"""录制与快照：帧序列交给 ffmpeg 编码为 mp4，快照支持水印烧录。"""
from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from ..paths import default_picture_dir, default_video_dir
from . import tools


class FrameRecorder(QObject):
    stats = Signal(int, float)  # frames, seconds
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._queue: queue.Queue = queue.Queue(maxsize=90)
        self._thread: threading.Thread | None = None
        self._writer: threading.Thread | None = None
        self._path: Path | None = None
        self._size = (0, 0)
        self._frames = 0
        self._t0 = 0.0
        self._running = False

    def running(self) -> bool:
        return self._running

    def start(self, path: Path, width: int, height: int, fps: int = 25) -> tuple[bool, str]:
        ffmpeg = tools.locate_ffmpeg()
        if ffmpeg is None:
            return False, "未找到 ffmpeg，无法录制"
        if width < 16 or height < 16:
            return False, "画面尺寸异常"
        path.parent.mkdir(parents=True, exist_ok=True)
        w = width - (width % 2)
        h = height - (height % 2)
        cmd = [
            str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb32", "-s", f"{w}x{h}", "-r", str(fps),
            "-i", "pipe:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(path),
        ]
        try:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=tools.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            return False, str(exc)
        self._path = path
        self._size = (w, h)
        self._frames = 0
        self._t0 = time.time()
        self._running = True
        self._queue = queue.Queue(maxsize=90)
        self._writer = threading.Thread(target=self._write_loop, daemon=True)
        self._writer.start()
        return True, ""

    def push(self, image: QImage) -> None:
        if not self._running:
            return
        w, h = self._size
        if image.width() != w or image.height() != h:
            image = image.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        if image.format() != QImage.Format_RGB32:
            image = image.convertToFormat(QImage.Format_RGB32)
        try:
            self._queue.put_nowait(bytes(image.constBits()))
            self._frames += 1
        except queue.Full:
            pass

    def _write_loop(self) -> None:
        proc = self._proc
        if not proc or not proc.stdin:
            return
        while True:
            try:
                data = self._queue.get(timeout=0.5)
            except queue.Empty:
                if not self._running:
                    break
                continue
            if data is None:
                break
            try:
                proc.stdin.write(data)
            except (BrokenPipeError, OSError, ValueError):
                break
        try:
            proc.stdin.close()
        except Exception:
            pass

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        proc = self._proc
        if proc:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate()
        self._proc = None
        elapsed = max(0.1, time.time() - self._t0)
        if self._path:
            self.finished.emit(str(self._path))


def record_path() -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return default_video_dir() / f"投屏录制_{stamp}.mp4"


def snapshot_path() -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return default_picture_dir() / f"投屏快照_{stamp}.png"


def draw_watermark(image: QImage, wm: dict) -> QImage:
    """在图像上烧录水印，返回新图。"""
    if not wm.get("enabled"):
        return image
    text = str(wm.get("text", "")).strip()
    if not text:
        return image
    img = QImage(image)
    p = QPainter(img)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setRenderHint(QPainter.Antialiasing, True)
    scale = max(0.6, img.width() / 1280.0)
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(max(9, int(wm.get("size", 15) * scale)))
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    alpha = int(255 * max(10, min(100, int(wm.get("opacity", 55)))) / 100)
    margin = int(22 * scale)
    metrics = p.fontMetrics()
    tw = metrics.horizontalAdvance(text)
    th = metrics.height()
    pos = str(wm.get("position", "br"))
    x = margin if pos in ("tl", "bl") else img.width() - tw - margin
    y = margin + th if pos in ("tl", "tr") else img.height() - margin
    # 阴影保证任何底色上都可读
    p.setPen(QColor(0, 0, 0, int(alpha * 0.55)))
    p.drawText(int(x) + 1, int(y) + 1, text)
    p.setPen(QColor(255, 255, 255, alpha))
    p.drawText(int(x), int(y), text)
    p.end()
    return img


def save_snapshot(image: QImage, wm: dict) -> Path:
    path = snapshot_path()
    draw_watermark(image, wm).save(str(path), "PNG")
    return path


def overlay_rect(container_w: int, container_h: int, aspect: float) -> QRectF:
    """按比例居中，返回画面实际绘制区域。"""
    if aspect <= 0:
        return QRectF(0, 0, container_w, container_h)
    w = container_w
    h = w / aspect
    if h > container_h:
        h = container_h
        w = h * aspect
    return QRectF((container_w - w) / 2, (container_h - h) / 2, w, h)


__all__ = [
    "FrameRecorder",
    "record_path",
    "snapshot_path",
    "draw_watermark",
    "save_snapshot",
    "overlay_rect",
]
