"""应用入口。"""
from __future__ import annotations

import ctypes
import faulthandler
import os
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from .core import logbook
from .paths import APP_ID, APP_NAME, VERSION
from .ui.main_window import MainWindow, app_icon
from .ui.theme import apply_theme


def _install_crash_log() -> None:
    """把未捕获异常和原生崩溃都写进日志文件，出问题时能拿到第一手信息。"""
    try:
        fh = open(logbook.path_str(), "a", buffering=1, encoding="utf-8")
        faulthandler.enable(file=fh, all_threads=True)
    except Exception:
        pass

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        logbook.write("crash", text)
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook
    logbook.write("app", f"启动 v{VERSION} · python {sys.version.split()[0]}")


_mutex_handle = None


def _take_single_mutex() -> bool:
    """Windows 命名互斥体：比 300ms 的本地 socket 探测可靠，启动慢也不会开出第二个窗口。"""
    global _mutex_handle
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Local\\MirrorDeck_SingleInstance_v1")
        if not handle:
            return True
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _mutex_handle = handle
        return True
    except Exception:
        return True


def _wake_existing_window() -> None:
    """老实例忙得没空回 socket 时，直接把主窗口叫出来，别让用户以为没启动。"""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        title = f"MirrorDeck {VERSION} - {APP_NAME} · 手机投屏"
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def main() -> int:
    # 打包后没法开控制台，留一个自检入口：MirrorDeck.exe --toast-test
    if "--toast-test" in sys.argv:
        from .core import logbook, wintoast
        from .paths import project_root

        win_icon = project_root() / "app" / "assets" / "mti-cast.ico"
        started = wintoast.init(str(win_icon))
        posted = wintoast.test() if started else False
        logbook.write(
            "toast", f"自检 init={started} post={posted} err={wintoast.failure()!r} icon={win_icon.exists()}"
        )
        return 0 if posted else 2
    # 打包后排查「手机作为扬声器」采集链路：结果写日志，窗口版也能跑
    if "--audio-selftest" in sys.argv:
        from PySide6.QtCore import QCoreApplication, QTimer
        from .core import logbook
        from .core.pc_audio import PcAudioStreamer

        qapp = QCoreApplication(sys.argv)
        streamer = PcAudioStreamer()
        result = {"chunks": 0, "bytes": 0, "error": ""}

        def on_chunk(data: bytes):
            result["chunks"] += 1
            result["bytes"] += len(data)
            return True

        def finish():
            streamer.stop()
            qapp.quit()

        streamer.set_callback(on_chunk)
        streamer.failed.connect(lambda msg: result.update(error=msg))
        ok = streamer.start()
        QTimer.singleShot(1800, finish)
        qapp.exec()
        logbook.write("audio-test", f"start={ok} {result}")
        return 0 if result["chunks"] > 0 else 2
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    if os.name == "nt":
        # 让任务栏使用应用自己的图标，而不是 python.exe 的图标
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_ID}.Studio")
        except Exception:
            pass
    _install_crash_log()
    app = QApplication(sys.argv)
    # 投屏时主窗口会藏起来，只留画面窗；手机一断，画面窗关掉时不能把整个 App 一起退掉。
    # 退出走托盘菜单，避免用户看到“电脑端自己消失了”。
    app.setQuitOnLastWindowClosed(False)

    # 只允许一个实例：两个实例会抢同一个配对端口、互相覆盖 config.json，
    # 表现就是二维码口令忽好忽坏、画质自己在 4K/1080p 之间跳。
    single_key = "MirrorDeck-single-1.7.3"
    probe = QLocalSocket()
    probe.connectToServer(single_key)
    if probe.waitForConnected(1500):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(800)
        return 0
    # 老实例可能正忙，不能再 removeServer 把它的监听端踢掉；
    # 先拿命名互斥体，只有确实是唯一实例时才建服务。
    if not _take_single_mutex():
        _wake_existing_window()
        return 0
    QLocalServer.removeServer(single_key)
    single = QLocalServer(app)
    single.listen(single_key)
    app._mirrordeck_single = single  # 保持引用，别被 GC
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(f"{APP_NAME} · 手机投屏")
    app.setOrganizationName(APP_ID)
    app.setApplicationVersion(VERSION)
    apply_theme(app)
    app.setWindowIcon(app_icon())

    win = MainWindow()
    win.setWindowIcon(app_icon())
    win.show()

    def _show_existing() -> None:
        while single.hasPendingConnections():
            conn = single.nextPendingConnection()
            if conn is not None:
                conn.readAll()
                conn.disconnectFromServer()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    single.newConnection.connect(_show_existing)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
