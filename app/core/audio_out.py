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

# ffplay 自己还会缓冲一小段；这里只留约 0.5 秒（128 kbps AAC）的应急队列。
# 之前给到 2 MB，网络/解码一卡就会把十几秒前的声音排在后面，
# 表现就是「已经翻到下一个视频，电脑还在放上一个视频的声音」。
MAX_QUEUE_BYTES = 8 * 1024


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
        # 每次 start/stop 递增；旧写线程看到代数变了就退出，
        # 避免重启 ffplay 后两个线程同时抢同一个队列。
        self._generation = 0
        self._last_start = 0.0
        self._last_flush = 0.0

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
            # 只做解码器低延迟，不加 -fflags nobuffer：
            # 后者会让 ffplay 在管道/文件上读到 EOF 就提前退出。
            "-flags", "low_delay",
            "-avioflags", "direct",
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
        self._generation += 1
        self._last_start = time.time()
        gen = self._generation
        proc = self._proc
        self._writer = threading.Thread(
            target=self._write_loop, args=(gen, proc), daemon=True
        )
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

    def _write_loop(self, gen: int, proc: subprocess.Popen | None) -> None:
        while True:
            with self._cv:
                while not self._queue and not self._closed:
                    self._cv.wait(0.3)
                if self._closed or gen != self._generation:
                    return
                chunk = self._queue.popleft()
                self._queued -= len(chunk)
            if not proc or not proc.stdin:
                return
            try:
                proc.stdin.write(chunk)
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                # 只结束自己这一代；不能把刚重启的新 ffplay 一起判死。
                if gen == self._generation:
                    self._closed = True
                return

    def flush(self) -> None:
        """丢弃已经排队但还没放出来的旧声音，并从当前这一帧重新起播。

        短视频上下滑时，画面立刻切到新视频，音频却可能还在 ffplay 的管道/设备
        缓冲里，听起来就是「上一个视频的声音还没断」。这里直接重启 ffplay，
        用几十毫秒的接缝换掉整段旧音频。
        """
        if self._closed or not self.running():
            return
        now = time.time()
        # 连续滑动时不要每一帧都重启，避免把新视频的开头也切碎。
        if now - self._last_flush < 0.45:
            return
        self._last_flush = now
        self.start(self._volume)

    def stop(self) -> None:
        self._closed = True
        self._generation += 1
        with self._cv:
            self._queue.clear()
            self._queued = 0
            self._cv.notify_all()
        proc, self._proc = self._proc, None
        writer, self._writer = self._writer, None
        if proc:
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
        # 等旧写线程真正退出再返回，否则 start() 会立刻把 _closed 置回 False，
        # 旧线程可能继续从同一个队列里取数据，造成重启后声音重复/丢帧。
        if writer is not None and writer is not threading.current_thread():
            writer.join(timeout=0.6)
