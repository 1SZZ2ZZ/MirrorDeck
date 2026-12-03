"""应用入口。"""
from __future__ import annotations

import ctypes
import faulthandler
import os
import sys
import traceback

from PySide6.QtCore import Qt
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
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(f"{APP_NAME} · 手机投屏")
    app.setOrganizationName(APP_ID)
    app.setApplicationVersion(VERSION)
    apply_theme(app)
    app.setWindowIcon(app_icon())

    win = MainWindow()
    win.setWindowIcon(app_icon())
    win.show()

    from .settings import CFG

    if not CFG.onboarded:
        win.open_onboarding()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
