"""scrcpy 会话：参数拼装、进程管理、窗口内嵌与运行日志。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from . import tools

GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
SW_SHOW = 5


def build_args(
    serial: str,
    hd: dict,
    perms: dict,
    title: str,
    max_side: int,
    record_path: Path | None = None,
    audio_source: str = "output",
    borderless: bool = True,
) -> list[str]:
    args: list[str] = ["--serial", serial, f"--window-title={title}"]
    if max_side > 0:
        args += ["--max-size", str(max_side)]
    args += ["--max-fps", str(int(hd.get("fps", 30)))]
    args += ["--video-bit-rate", f"{int(hd.get('bitrate_mbps', 16))}M"]
    args += ["--video-codec", str(hd.get("codec", "h264"))]
    # 让 scrcpy 每秒把真实帧率写进日志文件，首页状态卡用它显示实时 FPS。
    args += ["--print-fps"]
    # 编码器出错时 scrcpy 默认会"自动降一档分辨率再试"，画质就这么被悄悄砍掉了。
    # 我们要的是真清晰：宁可报错让用户看见，也不要无声无息地变糊。
    args += ["--no-downsize-on-error"]
    if not perms.get("audio", True):
        args += ["--no-audio"]
    else:
        # output      → 转发整机输出，手机这一路不出声（Android 12 及以下只有这一种）
        # playback    → Android 13+ 才有，采集点在系统音量之前，手机静音也不影响电脑
        # 两种都是 scrcpy 默认把手机静音、退出时自己还原
        args += [f"--audio-source={audio_source}"]
        # 默认音频目标缓冲 50ms，加上 Opus 编解码一帧 20ms，短视频上下滑时
        # 上一段声音会明显拖在画面后面。压到 20ms；不录像时直接走 raw PCM，
        # 省掉编码器和解码器的帧缓冲（约 1.5 Mbps，相对视频码率可以忽略）。
        args += ["--audio-buffer=20"]
        if not record_path:
            args += ["--audio-codec=raw"]
    if not perms.get("control", True):
        args += ["--no-control"]
    if not perms.get("clipboard", True):
        # scrcpy 默认开启剪贴板自动同步，只有关闭时才需要显式参数
        args += ["--no-clipboard-autosync"]
    if record_path:
        args += ["--record", str(record_path)]
    if borderless:
        args += ["--window-borderless"]
    return args


class ScrcpySession(QObject):
    log = Signal(str)
    started = Signal()
    stopped = Signal(int)
    stats = Signal(float)  # fps

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: subprocess.Popen | None = None
        self.title = ""
        self._buf = ""
        self._embed_hwnd: int | None = None
        self._last_stat = 0.0
        self._adb: Path | None = None
        self._serial = ""
        self._vol_restore: int | None = None
        # 不在后台线程里读 scrcpy 的 stdout：Windows 上这条管道和 Qt 的
        # 输入同步调用撞在一起时，会以 0x8001010d 把整个进程带走。
        # 画面由 scrcpy 窗口自己画，进程状态用定时器轮询就够了。
        self._watch = QTimer(self)
        self._watch.setInterval(300)
        self._watch.timeout.connect(self._watch_proc)
        # scrcpy 的 stdout 不接到管道，而是落到临时文件；只读文件，不碰管道，
        # 既避开 0x8001010d，又能拿到 --print-fps 的真实帧率。
        self._stats_path: Path | None = None
        self._stats_pos = 0
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(900)
        self._stats_timer.timeout.connect(self._read_stats_file)

    # --------------------------------------------------------------- state
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _device_sdk(self, adb: Path, serial: str) -> int:
        """读手机的 API 等级：playback 音频源只有 Android 13（SDK 33）以上才有。"""
        try:
            proc = tools.run([str(adb), "-s", serial, "shell", "getprop", "ro.build.version.sdk"], timeout=4)
            text = (proc.stdout or b"").decode("utf-8", "replace").strip()
            return int(text.splitlines()[-1].strip()) if text else 0
        except Exception:
            return 0

    def _native_panel(self, adb: Path, serial: str) -> tuple[int, int]:
        """手机当前实际分辨率（`wm size`）。

        注意 Override size：有的机型/ROM 把显示分辨率覆盖过（例如 1224×2700 被覆盖成
        1088×2400），投屏拿到的是覆盖后的画面，判断有没有缩放必须用这一档，
        否则日志会把"1:1"误报成"缩到 89%"。
        """
        try:
            proc = tools.run([str(adb), "-s", serial, "shell", "wm", "size"], timeout=4)
            text = (proc.stdout or b"").decode("utf-8", "replace")
            m = re.search(r"Override size:\s*(\d+)x(\d+)", text)
            if m:
                return int(m.group(1)), int(m.group(2))
            m = re.search(r"Physical size:\s*(\d+)x(\d+)", text)
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception:
            pass
        return 0, 0

    @staticmethod
    def _stream_size(native: tuple[int, int], max_side: int) -> tuple[int, int]:
        """按 scrcpy 的 −−max-size 规则算出发出去的画面尺寸。"""
        w, h = native
        if w <= 0 or h <= 0 or max_side <= 0:
            return w, h
        long_side = max(w, h)
        if long_side <= max_side:
            return w, h
        scale = max_side / float(long_side)
        return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)

    def _log_quality(self, native: tuple[int, int], max_side: int, hd: dict) -> None:
        fps, mbps = int(hd.get("fps", 30)), int(hd.get("bitrate_mbps", 16))
        codec = str(hd.get("codec", "h264")).upper()
        if native[0] <= 0:
            self.log.emit(f"画质：{fps}fps · {mbps} Mbps · {codec}（手机没报屏幕尺寸）")
            return
        sw, sh = self._stream_size(native, max_side)
        if (sw, sh) == native:
            self.log.emit(f"画质：原生 {native[0]}×{native[1]} · {fps}fps · {mbps} Mbps · {codec}（1:1 不缩放）")
            return
        pct = int(round(sw * 100.0 / max(1, native[0])))
        self.log.emit(
            f"画质：{sw}×{sh}（手机原生 {native[0]}×{native[1]}，缩到 {pct}%）"
            f" · {fps}fps · {mbps} Mbps · {codec}"
        )
        self.log.emit("想要手机原样的清晰度：设置 → 画质 → 分辨率选「原生」，码率 32 Mbps 起")

    # ------------------------------------------------------- 媒体音量兜底
    def _media_volume(self, adb: Path, serial: str) -> tuple[int | None, int]:
        try:
            proc = tools.run(
                [str(adb), "-s", serial, "shell", "cmd media_session volume --stream 3 --get"], timeout=4
            )
            text = (proc.stdout or b"").decode("utf-8", "replace")
            m = re.search(r"volume is (\d+) in range \[0\.\.(\d+)\]", text)
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception:
            pass
        return None, 0

    def _set_media_volume(self, adb: Path, serial: str, value: int) -> None:
        try:
            tools.run(
                [str(adb), "-s", serial, "shell", f"cmd media_session volume --stream 3 --set {value}"], timeout=4
            )
        except Exception:
            pass

    def _prepare_volume(self, adb: Path, serial: str) -> int | None:
        """音量为 0 时临时抬到中间档，返回需要在断开后还原的值。"""
        vol, vmax = self._media_volume(adb, serial)
        if vol is None or vmax <= 0 or vol > 0:
            return None
        target = max(1, vmax // 2)
        self._set_media_volume(adb, serial, target)
        self.log.emit(f"手机媒体音量为 0，投屏期间临时提到 {target}/{vmax}，断开后还原")
        return 0

    def _restore_volume(self) -> None:
        if self._vol_restore is None or self._adb is None:
            return
        value, self._vol_restore = self._vol_restore, None
        self._set_media_volume(self._adb, self._serial, value)

    # --------------------------------------------------------------- start
    def _kill_stale(self, adb: Path, serial: str) -> None:
        """清掉上一次没退干净的 scrcpy / 手机端 server。

        残留会话会占着手机编码器，新会话一连上就 code=2；先把它们清掉，
        再做一次连接，比让用户看到“连不上”更好。
        """
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "scrcpy.exe"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=tools.CREATE_NO_WINDOW if os.name == "nt" else 0,
                timeout=5,
            )
        except Exception:
            pass
        try:
            tools.run(
                [str(adb), "-s", serial, "shell", "pkill -f com.genymobile.scrcpy.Server"],
                timeout=3,
            )
        except Exception:
            pass

    def start(
        self,
        serial: str,
        hd: dict,
        perms: dict,
        max_side: int,
        title: str,
        record_path: Path | None = None,
        borderless: bool = True,
    ) -> tuple[bool, str]:
        exe = tools.locate_scrcpy()
        if exe is None:
            return False, "未找到 scrcpy.exe"
        adb = tools.locate_adb()
        if adb is None:
            return False, "未找到 adb.exe"
        self.title = title
        self._kill_stale(adb, serial)
        sdk = self._device_sdk(adb, serial)
        audio_source = "playback" if sdk >= 33 else "output"
        args = build_args(serial, hd, perms, title, max_side, record_path, audio_source, borderless)
        native = self._native_panel(adb, serial)
        self._log_quality(native, max_side, hd)
        if perms.get("audio", True):
            self.log.emit(f"音频通道：{audio_source}（Android SDK {sdk or '未知'}）")
        self._adb, self._serial = adb, serial
        if perms.get("audio", True) and sdk < 33:
            # Android 12 及以下只能采整机输出（output），媒体音量为 0 时电脑端会完全没声。
            # 投屏期间临时抬到中间档，设备经 scrcpy 路由本来就不出声，断开再还原 0。
            self._vol_restore = self._prepare_volume(adb, serial)
        env = os.environ.copy()
        env["ADB"] = str(adb)
        cmd = [str(exe)] + args
        self.log.emit("$ scrcpy " + " ".join(args))
        self._stats_pos = 0
        self._stats_timer.stop()
        self._stats_path = Path(tempfile.gettempdir()) / "mirrordeck-scrcpy-fps.log"
        stats_stream = None
        try:
            self._stats_path.write_bytes(b"")
            stats_stream = open(self._stats_path, "wb", buffering=0)
            self.proc = subprocess.Popen(
                cmd,
                stdout=stats_stream,
                stderr=subprocess.DEVNULL,
                cwd=str(exe.parent),
                env=env,
                creationflags=tools.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            self.proc = None
            if stats_stream is not None:
                stats_stream.close()
            return False, str(exc)
        finally:
            if stats_stream is not None:
                stats_stream.close()
        # 4K 投屏时 scrcpy 自己也要解码/渲染，和主界面抢 CPU 会让按钮、滚动发涩。
        # 把投屏进程降到「低于正常」，主界面优先，画面本身仍然按 30fps 跑。
        if os.name == "nt" and self.proc is not None:
            try:
                k32 = ctypes.windll.kernel32
                handle = k32.OpenProcess(0x0200, False, self.proc.pid)  # PROCESS_SET_INFORMATION
                if handle:
                    k32.SetPriorityClass(handle, 0x00004000)  # BELOW_NORMAL_PRIORITY_CLASS
                    k32.CloseHandle(handle)
            except Exception:
                pass
        self.started.emit()
        self._watch.start()
        self._stats_timer.start()
        return True, ""

    # ---------------------------------------------------------------- pump
    def _spawn_reader(self, proc: subprocess.Popen) -> None:
        """保留给旧调用方；当前不再读 scrcpy 的 stdout。"""
        return

    def _watch_proc(self) -> None:
        """轮询 scrcpy 进程；不碰 stdout 管道，避免 Windows 输入同步异常。"""
        proc = self.proc
        if proc is None:
            self._watch.stop()
            return
        code = proc.poll()
        if code is None:
            return
        self._watch.stop()
        self._stats_timer.stop()
        self.proc = None
        self._embed_hwnd = None
        if code > 2**31 - 1:
            code -= 2**32
        self.stopped.emit(code)
        self._restore_volume()

    def _read_stats_file(self) -> None:
        path = self._stats_path
        if path is None:
            return
        try:
            with open(path, "rb") as fh:
                fh.seek(self._stats_pos)
                data = fh.read()
                self._stats_pos = fh.tell()
            if not data:
                return
            text = data.decode("utf-8", "replace")
            # scrcpy 的格式是「INFO: 30 fps」，旧版本也有「fps: 30」的写法
            hits = re.findall(r"fps:\s*([\d.]+)|([\d.]+)\s+fps", text)
            if hits:
                self.stats.emit(float(hits[-1][0] or hits[-1][1]))
        except (OSError, ValueError):
            pass

    def _read_stream(self, proc: subprocess.Popen) -> None:
        try:
            for raw in proc.stdout or ():
                text = raw.decode("utf-8", "replace").strip()
                if not text:
                    continue
                self._buf = (self._buf + " " + text)[-600:]
                self.log.emit(text)
                m = re.search(r"fps:\s*([\d.]+)", text)
                if m:
                    try:
                        self.stats.emit(float(m.group(1)))
                    except ValueError:
                        pass
        except (OSError, ValueError):
            pass
        finally:
            try:
                code = proc.wait(timeout=2)
            except Exception:
                code = proc.poll()
            if code is None:
                code = -1
            elif code > 2**31 - 1:  # Windows 的异常退出码是无符号的，直接 emit 会溢出
                code -= 2**32
            if self.proc is proc:  # stop() 主动清空的就不再报“意外停止”
                self.proc = None
                self._embed_hwnd = None
                self.stopped.emit(code)
            self._restore_volume()

    def _pump(self) -> None:
        if self.proc is not None:
            self._spawn_reader(self.proc)

    def stop(self) -> None:
        if not self.proc:
            self._watch.stop()
            self._stats_timer.stop()
            return
        self._watch.stop()
        self._stats_timer.stop()
        proc, self.proc = self.proc, None
        self._embed_hwnd = None
        try:
            proc.terminate()
        except Exception:
            pass
        self._restore_volume()
        # 收尸也放后台：以前在主线程 sleep 轮询最多 3 秒，断开时会卡一下
        threading.Thread(target=_reap, args=(proc,), daemon=True, name="scrcpy-reap").start()


def _find_window(title: str) -> int:
    """按标题找窗口。restype 必须显式设成 HWND，否则 64 位句柄会被截成 32 位。"""
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wt.HWND
    user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
    try:
        hwnd = user32.FindWindowW(None, title)
    except Exception:
        return 0
    return int(hwnd or 0)


def _reap(proc: subprocess.Popen) -> None:
    """后台等进程退出，3 秒还不走就强杀。"""
    try:
        proc.wait(timeout=3)
        return
    except Exception:
        pass
    try:
        proc.kill()
        proc.wait(timeout=2)
    except Exception:
        pass


class WindowEmbedder(QObject):
    """把 scrcpy 的 SDL 窗口挂进 Qt 控件里，实现“画面就在界面中”。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hwnd: int | None = None
        self.host: int | None = None
        self._old_style: int | None = None
        self._aspect: float = 0.0
        self._pending: tuple[str, object, float, object] | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll_window)

    def attach_async(self, title: str, host_widget, timeout: float = 6.0, on_done=None) -> None:
        """异步等 scrcpy 窗口出现再挂进来。

        同步版会 sleep 轮询好几秒，主线程一起冻住；这里改成定时器轮询。
        """
        if os.name != "nt":
            if on_done:
                on_done(False)
            return
        self._pending = (title, host_widget, time.time() + timeout, on_done)
        self._timer.start()

    def _poll_window(self) -> None:
        if not self._pending:
            self._timer.stop()
            return
        title, host_widget, deadline, on_done = self._pending
        hwnd = _find_window(title)
        if hwnd:
            self._timer.stop()
            self._pending = None
            ok = self._attach_hwnd(int(hwnd), host_widget)
            if on_done:
                on_done(ok)
        elif time.time() > deadline:
            self._timer.stop()
            self._pending = None
            if on_done:
                on_done(False)

    def cancel(self) -> None:
        self._timer.stop()
        self._pending = None

    def attach(self, title: str, host_widget, timeout: float = 8.0) -> bool:
        if os.name != "nt":
            return False
        t0 = time.time()
        hwnd = 0
        while time.time() - t0 < timeout:
            hwnd = _find_window(title)
            if hwnd:
                break
            time.sleep(0.12)
        if not hwnd:
            return False
        return self._attach_hwnd(int(hwnd), host_widget)

    def _attach_hwnd(self, hwnd: int, host_widget) -> bool:
        user32 = ctypes.windll.user32
        host = int(host_widget.winId())
        style = user32.GetWindowLongW(wt.HWND(hwnd), GWL_STYLE) & 0xFFFFFFFF
        self._old_style = style
        new_style = ((style & ~WS_POPUP & ~WS_CAPTION & ~WS_THICKFRAME) | WS_CHILD | WS_VISIBLE) & 0xFFFFFFFF
        user32.SetWindowLongW(wt.HWND(hwnd), GWL_STYLE, new_style)
        if not user32.SetParent(wt.HWND(hwnd), wt.HWND(host)):
            return False
        self.hwnd = int(hwnd)
        self.host = host
        self._aspect = 0.0
        user32.ShowWindow(wt.HWND(hwnd), SW_SHOW)
        cw, ch = self.content_size()
        if cw > 0 and ch > 0:
            self._aspect = cw / ch
        self.resize(host_widget.width(), host_widget.height())
        return True

    def content_size(self) -> tuple[int, int]:
        """scrcpy 窗口客户区尺寸，也就是视频流本身的尺寸。"""
        if not self.hwnd or os.name != "nt":
            return (0, 0)
        rc = wt.RECT()
        try:
            if ctypes.windll.user32.GetClientRect(wt.HWND(self.hwnd), ctypes.byref(rc)):
                return (max(0, rc.right - rc.left), max(0, rc.bottom - rc.top))
        except Exception:
            pass
        return (0, 0)

    def resize(self, w: int, h: int, aspect: float | None = None) -> None:
        """等比放进宿主区域，多出来的地方留黑，绝不能拉伸画面。"""
        if not self.hwnd or os.name != "nt":
            return
        w, h = max(2, int(w)), max(2, int(h))
        try:
            if aspect and aspect > 0:
                # 上游知道手机此刻的真实比例（旋转后窗口自己的客户区已经不可信了）
                self._aspect = aspect
            else:
                cw, ch = self.content_size()
                if cw > 0 and ch > 0:
                    a = cw / ch
                    if self._aspect <= 0 or abs(a / self._aspect - 1.0) > 0.2:
                        self._aspect = a
            a = self._aspect
            if a > 0:
                if w / h > a:
                    nw, nh = int(round(h * a)), h
                else:
                    nw, nh = w, int(round(w / a))
            else:
                nw, nh = w, h
            x, y = (w - nw) // 2, (h - nh) // 2
            ctypes.windll.user32.MoveWindow(wt.HWND(self.hwnd), x, y, max(2, nw), max(2, nh), True)
        except Exception:
            pass

    def detach(self) -> None:
        if not self.hwnd or os.name != "nt":
            return
        try:
            user32 = ctypes.windll.user32
            user32.SetParent(wt.HWND(self.hwnd), None)
            if self._old_style is not None:
                user32.SetWindowLongW(wt.HWND(self.hwnd), GWL_STYLE, self._old_style)
        except Exception:
            pass
        self.hwnd = None


def parse_fps_line(text: str) -> float | None:
    m = re.search(r"fps:\s*([\d.]+)", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None
