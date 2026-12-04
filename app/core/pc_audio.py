"""电脑声音回传到手机。

「手机作为扬声器」用的就是这一路：WASAPI 回环抓默认扬声器正在播放的声音，
转成 48 kHz / 16-bit / 立体声 PCM，按 20 ms 一块交给伴侣通道发到手机。
手机端用 AudioTrack 直接写扬声器，不再重新编码，延迟比 AAC 更低。

这里只负责采集，不碰 UI；采集线程里发生任何异常都通过 failed 信号报出去，
由主窗口把开关拨回去并提示原因，避免开关亮着但没有声音。
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal


class PcAudioStreamer(QObject):
    failed = Signal(str)
    started = Signal()
    send_failed = Signal()

    SAMPLE_RATE = 48000
    CHANNELS = 2
    # 20 ms 一块：再小会让 TCP 帧太碎，再大延迟会明显起来
    BLOCK_FRAMES = 960

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._running = False
        self._callback = None
        self._send_failed = False

    def running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running():
            return True
        try:
            import soundcard  # noqa: F401
        except Exception as exc:
            self.failed.emit(f"缺少系统声音采集组件：{exc}")
            return False
        self._stop.clear()
        self._send_failed = False
        self._thread = threading.Thread(target=self._run, name="pc-audio", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.8)
        self._running = False

    def _run(self) -> None:
        try:
            import numpy as np
            import soundcard as sc
        except Exception as exc:
            self.failed.emit(f"系统声音组件加载失败：{exc}")
            return

        try:
            speaker = sc.default_speaker()
            if speaker is None:
                self.failed.emit("没有找到电脑的扬声器，无法采集系统声音")
                return
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            if mic is None:
                loops = sc.all_microphones(include_loopback=True)
                mic = next((m for m in loops if getattr(m, "isloopback", False)), None)
            if mic is None:
                self.failed.emit("这台电脑没有可用的扬声器回环，无法把电脑声音送到手机")
                return

            with mic.recorder(
                samplerate=self.SAMPLE_RATE,
                channels=self.CHANNELS,
                blocksize=self.BLOCK_FRAMES,
            ) as recorder:
                self._running = True
                self.started.emit()
                while not self._stop.is_set():
                    try:
                        data = recorder.record(numframes=self.BLOCK_FRAMES)
                    except Exception as exc:
                        # 设备切换 / 独占模式会抛一次，能继续就继续，连续失败才退出
                        if self._stop.is_set():
                            break
                        self.failed.emit(f"系统声音采集中断：{exc}")
                        break
                    if data is None:
                        continue
                    if data.ndim == 1:
                        data = data[:, None]
                    if data.shape[1] == 1:
                        data = np.repeat(data, 2, axis=1)
                    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype(np.int16)
                    self._emit(pcm.tobytes())
        except Exception as exc:
            if not self._stop.is_set():
                self.failed.emit(f"系统声音采集失败：{exc}")
        finally:
            self._running = False

    def _emit(self, pcm: bytes) -> None:
        callback = getattr(self, "_callback", None)
        if callback is None:
            return
        try:
            ok = callback(pcm)
        except Exception:
            ok = False
        if ok is False and not self._send_failed:
            self._send_failed = True
            self.send_failed.emit()
            self._stop.set()

    def set_callback(self, callback) -> None:
        self._callback = callback
