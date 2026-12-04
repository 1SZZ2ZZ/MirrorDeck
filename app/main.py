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
    single_key = "MirrorDeck-single-1.7.1"
    probe = QLocalSocket()
    probe.connectToServer(single_key)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(300)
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
