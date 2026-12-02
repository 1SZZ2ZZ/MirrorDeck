"""伴侣端音频：AAC(ADTS) 帧交给 ffplay 直接解码播放，不引入额外依赖。

手机端用 AudioPlaybackCapture 采集的是“正在播放的媒体流”，
因此在手机静音 / 音量为 0 时，电脑端依然能正常出声。

写管道同样放在独立线程：音频数据量大且密集，直接在 UI 线程写会把界面拖死。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from collections import deque

from PySide6.QtCore import QObject, Signal

from . import tools

MAX_QUEUE_BYTES = 2 * 1024 * 1024


class AudioPlayer(QObject):
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._volume = 0.8
        self._cv = threading.Condition()
        self._queue: deque[bytes] = deque()
        self._queued = 0
        self._closed = False
        self._writer: threading.Thread | None = None
        self._last_start = 0.0

    def available(self) -> bool:
        return tools.locate_ffplay() is not None

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, volume: float = 0.8) -> bool:
        self.stop()
        ffplay = tools.locate_ffplay()
        if ffplay is None:
            self.failed.emit("未找到 ffplay（随 ffmpeg 一起安装），伴侣端声音不可用")
            return False
        self._volume = max(0.0, min(1.0, volume))
        cmd = [
            str(ffplay),
            "-hide_banner", "-loglevel", "quiet",
            "-nodisp", "-autoexit", "-nostats",
            "-volume", str(int(self._volume * 100)),
            "-f", "aac", "-probesize", "65536", "-analyzeduration", "0",
            "pipe:0",
        ]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=tools.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            self._proc = None
            self.failed.emit(str(exc))
            return False
        self._closed = False
        self._last_start = time.time()
        self._writer = threading.Thread(target=self._write_loop, daemon=True)
        self._writer.start()
        return True

    def set_volume(self, value: float) -> None:
        value = max(0.0, min(1.0, value))
        if abs(value - self._volume) < 0.02:
            return
        was_running = self.running()
        self._volume = value
        if was_running:
            # ffplay 不支持运行时改音量，重启一次代价很小
            self.start(value)

    def feed(self, aac: bytes) -> None:
        if not aac or self._closed:
            return
        with self._cv:
            self._queue.append(aac)
            self._queued += len(aac)
            while self._queued > MAX_QUEUE_BYTES and self._queue:
                self._queued -= len(self._queue.popleft())
            self._cv.notify()

    def _write_loop(self) -> None:
        while True:
            with self._cv:
                while not self._queue and not self._closed:
                    self._cv.wait(0.3)
                if self._closed:
                    return
                chunk = self._queue.popleft()
                self._queued -= len(chunk)
            proc = self._proc
            if not proc or not proc.stdin:
                return
            try:
                proc.stdin.write(chunk)
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                # ffplay 挂了：清空积压，等下一次 start() 或重启
                self._closed = True
                return

    def stop(self) -> None:
        self._closed = True
        with self._cv:
            self._queue.clear()
            self._queued = 0
            self._cv.notify_all()
        proc, self._proc = self._proc, None
        self._writer = None
        if not proc:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
