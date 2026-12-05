"""伴侣端音频：优先走参考项目 NectarLink 的 PCM + 抖动缓冲方案。

手机端把播放流采成 48 kHz / 16-bit / 双声道 PCM，每 10ms 一包发过来。
电脑端不再把 AAC 交给 ffplay（ffplay 自带几百毫秒缓冲，上一段视频的声音
会跟着缓冲拖到下一段），而是照 NectarLink 的 `audio_out.rs` 做一个小抖动
缓冲：默认攒 100ms 开始播，网络一卡就按参考项目的规则把起步缓冲翻倍
（最多 300ms），积压时裁到刚够播的一段，稳定 60 秒后再降回 100ms。
旧版手机仍发 AAC，这时保留原来的 ffplay 路径做兼容。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from collections import deque

from PySide6.QtCore import QObject, Signal

from . import tools

# 旧版 AAC 路径的应急队列：约 0.5 秒（128 kbps）。
MAX_QUEUE_BYTES = 8 * 1024


def _pcm_available() -> bool:
    try:
        import numpy  # noqa: F401
        import soundcard  # noqa: F401
        return True
    except Exception:
        return False


class _PcmSink:
    """NectarLink `audio_out.rs` 里 Jitter 的 Python 版。

    只做三件事：按整帧存取、攒够一小段才开口、积压时丢最旧的一段。
    参考项目默认 40ms 起步，但 Python/WASAPI 的调度没有 Rust 事件回调那么准，
    这里从 100ms 起步，网络一卡就按参考项目的规则翻倍（最多 300ms），
    稳定 60 秒后再降回来，避免“每几秒咔一下”。
    """

    SETTING_MS = 100
    MIN_START_MS = 40
    MAX_START_MS = 300
    STALLS_WITHIN_MS = 20_000
    STEADY_MS = 60_000

    def __init__(self, rate: int, channels: int, volume: float, on_failed):
        self._rate = max(8000, int(rate))
        self._channels = max(1, int(channels))
        self._frame = 2 * self._channels
        self._per_ms = max(1, self._frame * self._rate // 1000)
        self._volume = max(0.0, min(1.0, float(volume)))
        self._on_failed = on_failed
        self._buf = bytearray()
        self._cv = threading.Condition()
        self._running = True
        self._waiting = True
        self._thread: threading.Thread | None = None
        # 自适应缓冲：start 是“攒多少才开口”，most/trim 是积压上限和裁回目标。
        self._apply_start(self.SETTING_MS)
        self._stalls = 0
        self._last_stall_ms: int | None = None
        self._steady_from_ms = 0
        self._played = 0

    def _apply_start(self, start_ms: int) -> None:
        start_ms = max(self.MIN_START_MS, min(self.MAX_START_MS, int(start_ms)))
        self._start_ms = start_ms
        self._trim_ms = start_ms + max(start_ms // 2, 20)
        self._most_ms = self._trim_ms + 140

    def _played_ms(self) -> int:
        return self._played // self._per_ms

    def _stalled(self) -> None:
        """缓冲被抽干：短时间内再次抽干，就把起步缓冲翻倍。"""
        self._stalls += 1
        now = self._played_ms()
        again = self._last_stall_ms is not None and now - self._last_stall_ms <= self.STALLS_WITHIN_MS
        self._last_stall_ms = now
        self._steady_from_ms = now
        if again and self._start_ms < self.MAX_START_MS:
            self._apply_start(min(self._start_ms * 2, self.MAX_START_MS))

    def _steady(self) -> None:
        """稳定一段时间后，把之前为抗卡顿涨上去的缓冲降回默认。"""
        if self._start_ms <= self.SETTING_MS:
            return
        now = self._played_ms()
        if now - self._steady_from_ms >= self.STEADY_MS:
            self._apply_start(max(self.SETTING_MS, self._start_ms // 2))
            self._steady_from_ms = now

    def start(self) -> bool:
        self._thread = threading.Thread(target=self._run, name="pcm-out", daemon=True)
        self._thread.start()
        return True

    def set_volume(self, value: float) -> None:
        self._volume = max(0.0, min(1.0, float(value)))

    def push(self, data: bytes) -> None:
        if not data:
            return
        with self._cv:
            if not self._running:
                return
            self._buf.extend(data)
            limit = self._per_ms * self._most_ms
            if len(self._buf) > limit:
                keep = self._per_ms * self._trim_ms
                drop = (len(self._buf) - keep) // self._frame * self._frame
                if drop > 0:
                    del self._buf[:drop]
            self._cv.notify()

    def flush(self) -> None:
        with self._cv:
            self._buf.clear()
            self._waiting = True
            self._cv.notify_all()

    def stop(self) -> None:
        self._running = False
        with self._cv:
            self._cv.notify_all()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=0.6)

    def _pull(self, nbytes: int) -> bytes:
        nbytes = max(self._frame, nbytes // self._frame * self._frame)
        with self._cv:
            if not self._running:
                return b"\x00" * nbytes
            if self._waiting:
                if len(self._buf) >= self._per_ms * self._start_ms:
                    self._waiting = False
                else:
                    self._played += nbytes
                    return b"\x00" * nbytes
            if not self._buf:
                # 已经开播后又被抽干：和参考项目一样用静音顶住，重新攒缓冲。
                self._waiting = True
                self._stalled()
                self._played += nbytes
                return b"\x00" * nbytes
            take = min(nbytes, len(self._buf))
            take = take // self._frame * self._frame
            if take <= 0:
                self._waiting = True
                self._stalled()
                self._played += nbytes
                return b"\x00" * nbytes
            out = bytes(self._buf[:take])
            del self._buf[:take]
            if take < nbytes:
                # 缓冲区被抽干：这一块用静音补齐，并重新攒起步缓冲。
                self._waiting = True
                out += b"\x00" * (nbytes - take)
                self._stalled()
            self._played += nbytes
            if not self._waiting:
                self._steady()
            return out

    def _run(self) -> None:
        try:
            import numpy as np
            import soundcard as sc

            speaker = sc.default_speaker()
            if speaker is None:
                raise RuntimeError("没有可用的扬声器")
            # 10ms 一块，和手机发来的 PCM 包同尺寸：少一层 20ms 的补齐，
            # 缓冲里的声音能更连续地送进扬声器。
            block_frames = max(240, self._rate // 100)
            block_bytes = block_frames * self._frame
            with speaker.player(
                samplerate=self._rate,
                channels=self._channels,
                blocksize=block_frames,
            ) as player:
                while self._running:
                    raw = self._pull(block_bytes)
                    samples = np.frombuffer(raw, dtype="<i2").reshape(-1, self._channels)
                    # soundcard 只吃 float32，范围 [-1, 1]。
                    samples = samples.astype(np.float32) * (self._volume / 32768.0)
                    player.play(samples)
        except Exception as exc:  # 设备被拔掉、WASAPI 初始化失败等
            if self._running:
                self._running = False
                self._on_failed(f"电脑音频输出失败：{exc}")
        finally:
            self._running = False


class AudioPlayer(QObject):
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "aac"  # 未收到 audio_cfg 前按旧版 AAC 走
        self._rate = 48000
        self._channels = 2
        self._pcm: _PcmSink | None = None
        self._proc: subprocess.Popen | None = None
        self._volume = 0.8
        self._cv = threading.Condition()
        self._queue: deque[bytes] = deque()
        self._queued = 0
        self._closed = True
        self._want = False
        self._writer: threading.Thread | None = None
        # 每次 start/stop 递增；旧写线程看到代数变了就退出。
        self._generation = 0
        self._last_start = 0.0
        self._last_flush = 0.0
        self._drop_until = 0.0

    def available(self) -> bool:
        if self._mode == "pcm":
            return _pcm_available()
        return tools.locate_ffplay() is not None

    def codec(self) -> str:
        return self._mode

    def reset_format(self) -> None:
        """新会话开始：先回到 AAC 默认，等手机发 audio_cfg 再切 PCM。

        否则上一台手机是 PCM、下一台是旧版 AAC 时，会把 AAC 字节当 PCM 播。
        """
        self.stop()
        self._mode = "aac"
        self._rate = 48000
        self._channels = 2

    def running(self) -> bool:
        if self._mode == "pcm":
            return self._pcm is not None
        return self._proc is not None and self._proc.poll() is None

    def set_format(self, codec: str, rate: int = 48000, channels: int = 2) -> None:
        """手机端声明音频格式。收到 pcm 时切到低延迟抖动缓冲。"""
        target = "pcm" if str(codec).lower() == "pcm" else "aac"
        rate = int(rate or 48000)
        channels = int(channels or 2)
        if target == self._mode and rate == self._rate and channels == self._channels:
            return
        want = self._want or self.running()
        self.stop()
        self._mode = target
        self._rate = max(8000, rate)
        self._channels = 1 if channels < 2 else 2
        if want:
            self.start(self._volume)

    def start(self, volume: float = 0.8) -> bool:
        self.stop()
        self._want = True
        self._volume = max(0.0, min(1.0, volume))
        if self._mode == "pcm":
            return self._start_pcm()
        # 旧版 AAC 先不急着拉 ffplay：新版手机会立刻发 audio_cfg 切 PCM，
        # 先起一个 ffplay 再停掉会白等它退出；等第一帧 AAC 真到了再起。
        return True

    def _start_pcm(self) -> bool:
        if not _pcm_available():
            self._want = False
            self.failed.emit("电脑端缺少 numpy / soundcard，PCM 音频不可用")
            return False
        self._pcm = _PcmSink(
            self._rate,
            self._channels,
            self._volume,
            lambda msg: self._on_pcm_failed(msg),
        )
        if not self._pcm.start():
            self._pcm = None
            self._want = False
            return False
        return True

    def _on_pcm_failed(self, message: str) -> None:
        self._pcm = None
        self._want = False
        self.failed.emit(message)

    def _start_aac(self) -> bool:
        ffplay = tools.locate_ffplay()
        if ffplay is None:
            # 不把 _want 清掉：新版手机会紧接着发 audio_cfg 切到 PCM，
            # 那时要能直接用声音，而不是因为这里没 ffplay 就永远不启动。
            self.failed.emit("未找到 ffplay（随 ffmpeg 一起安装），伴侣端声音不可用")
            return False
        cmd = [
            str(ffplay),
            "-hide_banner", "-loglevel", "quiet",
            "-nodisp", "-autoexit", "-nostats",
            "-volume", str(int(self._volume * 100)),
            # 只做解码器低延迟；不要加 -avioflags direct：
            # 它会让 ffplay 在管道上探测不到 AAC 参数，直接报
            # “Could not find codec parameters / Failed to open file”，表现就是完全没声。
            "-flags", "low_delay",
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
        self._volume = value
        if self._mode == "pcm":
            if self._pcm is not None:
                self._pcm.set_volume(value)
            return
        if self.running():
            # ffplay 不支持运行时改音量，重启一次代价很小
            self.start(value)

    def feed(self, data: bytes) -> None:
        if not data or not self._want:
            return
        if self._mode == "pcm":
            if self._pcm is not None:
                self._pcm.push(data)
            return
        # 第一帧 AAC 到了才起 ffplay；之后复用同一个进程。
        if self._proc is None or self._proc.poll() is not None:
            if not self._start_aac():
                return
        if self._closed:
            return
        # 旧版 AAC 路径保留原来的翻页丢包门控。
        if time.monotonic() < self._drop_until:
            return
        with self._cv:
            self._queue.append(data)
            self._queued += len(data)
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
                if gen == self._generation:
                    self._closed = True
                return

    def flush(self, force: bool = False) -> None:
        """丢弃还没放出来的旧声音。"""
        if not self.running():
            return
        if self._mode == "pcm":
            if self._pcm is not None:
                self._pcm.flush()
            return
        now = time.time()
        if not force and now - self._last_flush < 0.45:
            return
        self._last_flush = now
        self.start(self._volume)

    def sync(self, drop_ms: int = 320) -> None:
        """翻页时强同步：PCM 直接清缓冲，AAC 仍重启 ffplay。"""
        if not self.running():
            return
        if self._mode == "pcm":
            # PCM 包只有 10ms，抖动窗口最多 200ms；清掉缓冲即可，不需要
            # 再按固定时长丢新视频开头的声音。
            if self._pcm is not None:
                self._pcm.flush()
            return
        self._drop_until = max(self._drop_until, time.monotonic() + drop_ms / 1000.0)
        self.flush(force=True)

    def stop(self) -> None:
        self._want = False
        self._closed = True
        self._generation += 1
        pcm, self._pcm = self._pcm, None
        if pcm is not None:
            pcm.stop()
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
        if writer is not None and writer is not threading.current_thread():
            writer.join(timeout=0.6)
