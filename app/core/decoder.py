"""视频流解码：把手机推来的 Annex-B 码流交给 ffmpeg，解成 RGB 帧。

要点：
- 写管道放到独立线程，UI 线程只负责入队，ffmpeg 卡住也不会冻结界面；
- 队列有上限，网络抖动时丢旧帧而不是无限堆积；
- 解码器意外退出或 3 秒不出画面，自动重启（最多 3 次）；
- stop() 先 kill 再收尾，绝不等待可能卡在 write 上的线程。
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from . import tools
from .cinema import CinemaConfig

DEMUX = {"h264": "h264", "h265": "hevc", "av1": "av1"}

MAX_QUEUE_BYTES = 2 * 1024 * 1024
# 队列里最多压 16 个访问单元：1080p60 下约 260ms，对齐参考项目的 250ms 最大滞后。
# 只按字节限不够——静态画面 P 帧很小，2MB 能堆好几秒。
MAX_QUEUE_FRAMES = 16
STALL_SECONDS = 2.5
MAX_RESTARTS = 40
RESTART_GAP = 1.5


def _err_log_path() -> Path:
    return Path(tempfile.gettempdir()) / "yingchuang-decoder.log"


class StreamDecoder(QObject):
    frame = Signal(QImage)
    failed = Signal(str)
    ready = Signal()
    stalled = Signal()
    needs_keyframe = Signal()
    _frame_ready = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._gen = 0
        self._w = 0
        self._h = 0
        self._codec = "h264"
        self._fps = 30
        self._cv = threading.Condition()
        self._queue: deque[bytes] = deque()
        self._queued_bytes = 0
        self._closed = True
        self._last_frame = 0.0
        self._last_feed = 0.0
        self._restarts = 0
        self._last_restart = 0.0
        self._dropped = 0
        # 丢过帧之后必须从关键帧重新接，不能把半截 GOP 喂给 ffmpeg：
        # 缺 SPS/PPS 的 P 帧会让 ffmpeg 一直报 "non-existing PPS 0 referenced"，
        # 画面看起来就是卡死，还会被误判成解码器无输出反复重启。
        self._need_key = True
        self._have_params = False
        self._last_key_request = 0.0
        # 只保留“最新一帧”：界面来不及画时丢中间帧，而不是把队列越堆越长
        self._latest: QImage | None = None
        self._latest_lock = threading.Lock()
        self._frame_pending = threading.Event()
        self._frame_ready.connect(self._deliver)
        self._annexb: bool | None = None
        self._tail = b""
        # 观影向的画面处理（色彩增强 / 降噪去块 / HDR 映射）交给 ffmpeg 做，
        # Python 侧一张张改像素在 1080p30 下根本跟不上。
        self._cinema: CinemaConfig | None = None
        self._vf_extra = ""
        self._restarting = False

        self._watch = QTimer(self)
        self._watch.setInterval(1000)
        self._watch.timeout.connect(self._check_stall)

    # ---------------------------------------------------------------- deliver
    def _deliver(self) -> None:
        with self._latest_lock:
            img, self._latest = self._latest, None
        self._frame_pending.clear()
        if img is not None:
            self.frame.emit(img)

    # ---------------------------------------------------------------- state
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def dropped_frames(self) -> int:
        return self._dropped

    # ---------------------------------------------------------------- start
    def set_cinema(self, cfg: CinemaConfig) -> None:
        """更新画面处理开关；正在跑且参数变了就先停下，等下一条码流重启。"""
        self._cinema = cfg
        if not self.running():
            return
        want = cfg.vf_chain(
            self._w, self._h, self._codec, tools.ffmpeg_has_filter("libplacebo")
        )
        if want == self._vf_extra:
            return
        # 就地重启：stop() 里会 kill 掉进程，start() 会重新拉起
        self._restarting = True
        try:
            self.start(self._w, self._h, self._codec, self._fps)
        finally:
            self._restarting = False

    def _vf(self) -> str:
        if self._cinema is not None:
            return self._cinema.vf_chain(
                self._w, self._h, self._codec, tools.ffmpeg_has_filter("libplacebo")
            )
        # 双线性放大在 1.2 倍以上会明显发软，bicubic 在同尺寸下吞吐一样，直接换
        return f"scale={self._w}:{self._h}:flags=bicubic"

    def start(self, width: int, height: int, codec: str = "h264", fps: int = 30) -> bool:
        self.stop()
        ffmpeg = tools.locate_ffmpeg()
        if ffmpeg is None:
            self.failed.emit("未找到 ffmpeg，无法解码伴侣端画面")
            return False
        if width <= 0 or height <= 0:
            self.failed.emit("手机未上报画面尺寸，无法建立解码器")
            return False
        self._w, self._h = int(width), int(height)
        self._codec = codec or "h264"
        self._fps = max(5, min(90, fps or 30))
        fmt = DEMUX.get(self._codec, "h264")
        vf = self._vf()
        self._vf_extra = vf
        # probesize 给太小（例如 32 字节）时，真实手机的码流常常认不出 SPS/PPS 而直接退出
        cmd = [
            str(ffmpeg), "-hide_banner", "-loglevel", "error",
            "-flags", "low_delay",
            "-probesize", "131072", "-analyzeduration", "0",
            "-f", fmt, "-i", "pipe:0",
            "-vf", vf,
            "-f", "rawvideo", "-pix_fmt", "rgb32", "pipe:1",
        ]
        try:
            err = open(_err_log_path(), "ab")
        except OSError:
            err = subprocess.DEVNULL
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err,
                creationflags=tools.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            self._proc = None
            self.failed.emit(str(exc))
            return False
        finally:
            if err is not subprocess.DEVNULL:
                try:
                    err.close()
                except OSError:
                    pass

        self._gen += 1
        gen = self._gen
        self._closed = False
        self._annexb = None
        self._tail = b""
        self._need_key = True
        self._have_params = False
        self._last_key_request = 0.0
        self._last_frame = time.time()
        self._last_feed = time.time()
        self._last_restart = time.time()
        threading.Thread(target=self._read_loop, args=(self._proc, gen), daemon=True).start()
        threading.Thread(target=self._write_loop, args=(self._proc, gen), daemon=True).start()
        self._watch.start()
        self.ready.emit()
        return True

    # ----------------------------------------------------------------- feed
    @staticmethod
    def _nal_types(buf: bytes) -> set[int]:
        """扫 Annex-B 起始码，返回本包里出现的 NAL 类型。"""
        out: set[int] = set()
        i, n = 0, len(buf)
        while i + 3 <= n:
            if buf[i:i + 3] == b"\x00\x00\x01":
                j = i + 3
            elif i + 4 <= n and buf[i:i + 4] == b"\x00\x00\x00\x01":
                j = i + 4
            else:
                i += 1
                continue
            if j < n:
                out.add(buf[j] & 0x1F)
            i = j
        return out

    def _is_sync(self, payload: bytes) -> bool:
        types = self._nal_types(payload)
        if self._codec == "h265":
            if 33 in types or 34 in types:
                self._have_params = True
            return 19 in types or 20 in types
        # AV1 的"关键帧"不在 Annex-B 语义里，交给 ffmpeg 自己判断
        if self._codec == "av1":
            return True
        if 7 in types or 8 in types:
            self._have_params = True
        return 5 in types

    def feed(self, data: bytes) -> None:
        """只入队，不碰管道 —— 保证调用方（UI 线程）永远不阻塞。"""
        if not data or self._closed:
            return
        # 少数机型的 MediaCodec 输出的是长度前缀（AVCC）而不是 Annex-B 起始码，
        # 直接喂给 ffmpeg 的 h264 demuxer 会"认不出"并立刻退出。首包嗅一下再决定。
        if self._annexb is None and len(data) >= 4:
            self._annexb = data[:4] == b"\x00\x00\x00\x01" or data[:3] == b"\x00\x00\x01"
        if self._annexb is False:
            data, self._tail = self._avcc_to_annexb(self._tail + data)
            if not data:
                return
        if self._need_key:
            key = self._is_sync(data)
            types = self._nal_types(data)
            params = (33 in types or 34 in types) if self._codec == "h265" else (7 in types or 8 in types)
            if not key or not self._have_params:
                # 参数集单独一包时也要先送进去，否则后面的 IDR 仍然没有 PPS。
                if params and not self._have_params:
                    with self._cv:
                        self._queue.append(data)
                        self._queued_bytes += len(data)
                        self._cv.notify()
                now = time.time()
                if now - self._last_key_request > 1.0:
                    self._last_key_request = now
                    self.needs_keyframe.emit()
                return
            self._need_key = False
        self._last_feed = time.time()
        payload = data
        overflow = False
        with self._cv:
            self._queue.append(payload)
            self._queued_bytes += len(payload)
            while (self._queued_bytes > MAX_QUEUE_BYTES or len(self._queue) > MAX_QUEUE_FRAMES) \
                    and len(self._queue) > 1:
                self._queued_bytes -= len(self._queue.popleft())
                self._dropped += 1
                overflow = True
            if overflow:
                # 队列已经压到 250ms 左右：整队清空，等手机补关键帧。
                # 只丢队首会留下没有 SPS/PPS 的 P 帧，ffmpeg 会永久报 PPS 缺失。
                self._queue.clear()
                self._queued_bytes = 0
                self._need_key = True
            self._cv.notify()
        if overflow:
            self.needs_keyframe.emit()


    @staticmethod
    def _avcc_to_annexb(buf: bytes) -> tuple[bytes, bytes]:
        out = bytearray()
        i, n = 0, len(buf)
        while i + 4 <= n:
            ln = int.from_bytes(buf[i:i + 4], "big")
            if ln <= 0 or i + 4 + ln > n:
                break
            out += b"\x00\x00\x00\x01"
            out += buf[i + 4:i + 4 + ln]
            i += 4 + ln
        return bytes(out), buf[i:]

    def _write_loop(self, proc: subprocess.Popen, gen: int) -> None:
        stdin = proc.stdin
        if stdin is None:
            return
        while True:
            with self._cv:
                while not self._queue and not self._closed and self._gen == gen:
                    self._cv.wait(0.3)
                if self._closed or self._gen != gen:
                    return
                chunk = self._queue.popleft()
                self._queued_bytes -= len(chunk)
            try:
                stdin.write(chunk)
                stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                return

    # ----------------------------------------------------------------- read
    def _read_loop(self, proc: subprocess.Popen, gen: int) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        size = self._w * self._h * 4
        while True:
            try:
                chunk = stdout.read(size)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            if self._gen != gen or self._closed:
                return
            self._last_frame = time.time()
            # 出过画面就说明码流是对得上的，重启计数清零：
            # 否则转屏/切清晰度两次抖动就能把重启额度烧光，之后永久黑屏。
            self._restarts = 0
            if len(chunk) < size:
                continue
            img = QImage(chunk, self._w, self._h, self._w * 4, QImage.Format_RGB32).copy()
            with self._latest_lock:
                self._latest = img
            if not self._frame_pending.is_set():
                self._frame_pending.set()
                self._frame_ready.emit()

    # ----------------------------------------------------------------- watch
    def _check_stall(self) -> None:
        if self._closed or self._proc is None:
            return
        proc = self._proc
        now = time.time()
        # 两次重启之间留一点空档：ffmpeg 崩溃也不会把 CPU 拉满
        gap_ok = now - self._last_restart > RESTART_GAP
        if proc.poll() is not None:
            if not gap_ok or self._restarts >= MAX_RESTARTS:
                return
            self._restarts += 1
            self._last_restart = now
            self.failed.emit("解码器意外退出，正在重启（请查看 %TEMP%\\yingchuang-decoder.log）")
            self.start(self._w, self._h, self._codec, self._fps)
            return
        fed_recently = now - self._last_feed < 2.0
        if fed_recently and now - self._last_frame > STALL_SECONDS and gap_ok \
                and self._restarts < MAX_RESTARTS:
            # 码流在到、画面不出来：多半是中途重建编码器导致参数集对不上
            # （转屏、改清晰度、开 HDR 都会触发），重开一次 ffmpeg 就能接上。
            self._restarts += 1
            self._last_restart = now
            self.stalled.emit()
            self.start(self._w, self._h, self._codec, self._fps)

    def reset_restarts(self) -> None:
        self._restarts = 0

    def stop(self) -> None:
        self._closed = True
        self._gen += 1
        self._watch.stop()
        with self._cv:
            self._queue.clear()
            self._queued_bytes = 0
            self._cv.notify_all()
        with self._latest_lock:
            self._latest = None
        self._frame_pending.clear()
        proc, self._proc = self._proc, None
        if proc is None:
            return
        # 先 kill：让卡在 write() 上的写线程立刻拿到 EPIPE，而不是阻塞在锁里
        try:
            proc.kill()
        except Exception:
            pass
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
