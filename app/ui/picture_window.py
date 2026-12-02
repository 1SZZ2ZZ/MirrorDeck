"""独立的手机画面窗口。

主界面只做状态与操作，画面单独放一个窗口：可以拖到副屏、随时收起。
这个窗口没有「关闭但不断开」这条路径——关掉它就等于断开连接，避免出现
"画面没了但手机还在传"的僵尸状态。
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from ..settings import CFG
from .confirm import ConfirmDialog
from .video_canvas import VideoCanvas


class PictureWindow(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(None, Qt.Window)
        self.app = app
        self._shutting = False
        self._cinema = False
        self.setWindowTitle("MirrorDeck · 手机画面")
        self.setStyleSheet("background: #05070A;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.canvas = VideoCanvas(self)
        lay.addWidget(self.canvas, 1)
        # 手机播放器自带的黑边一律裁掉：竖屏手机里播横屏片子时，
        # 不裁就会在电脑上变成"上下大片虚化 + 中间一条画面"。
        self.canvas.set_trim_black(True)
        self.resize(430, 892)
        # 首次打开按画面真实比例定尺：整块屏幕是竖的，内容却是横的，窗口不能按屏幕来
        self._auto_resizing = False
        self._user_sized = False
        self._fit_tries = 0
        self._auto_guard = 0.0
        # 打开后按画面真实比例摆窗口：手机竖着就一个竖窗，追剧横屏就铺满整块屏幕
        self._immersive = False
        self._user_layout = False   # 用户自己拖过窗口或按过 Esc，就不再自动摆
        self._last_aspect = None
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._auto_fit)
        # 画面形态会变（竖屏桌面 → 追剧横屏），窗口得跟着换形状
        self._look_timer = QTimer(self)
        self._look_timer.setInterval(700)
        self._look_timer.timeout.connect(self._watch_content)
        QShortcut(QKeySequence("F"), self, self.toggle_cinema)
        QShortcut(QKeySequence("Escape"), self, self._escape)

    # ------------------------------------------------------------ 外观同步
    def sync_look(self) -> None:
        # 铺满整屏看片时：等比铺满 + 上下纯黑边，不要虚化补边（那圈糊光很出戏）
        if self._immersive:
            self.canvas.set_fill("fit", CFG.cinema.subtitle_safe)
        else:
            self.canvas.set_fill(CFG.cinema.fill_mode, CFG.cinema.subtitle_safe)
        # 两种形态都不留虚化糊光：多余的边就是纯黑
        self.canvas.set_pure_black(True)
        self.canvas.set_watermark(CFG.watermark.to_dict())

    def open_for(self, title: str = "") -> None:
        if title:
            self.setWindowTitle(f"MirrorDeck · {title}")
        self._user_layout = False
        self._last_aspect = None
        self.show()
        self.raise_()
        self.activateWindow()
        self._watch_content()
        self._look_timer.start()

    # ------------------------------------------------------------ 随画面变形
    def _watch_content(self) -> None:
        """内容比例变了就重摆窗口：竖屏是竖窗，横屏才铺满整屏。"""
        if not self.isVisible() or self._cinema:
            return
        a = self.app.picture_aspect()
        if a is None or a < 0.1:
            return
        if self._last_aspect and abs(a / self._last_aspect - 1.0) < 0.06:
            return
        self._last_aspect = a
        if self._user_layout:
            return
        self._apply_layout(a)

    def refresh_layout(self) -> None:
        """上游（主窗口）量到新比例时叫一声，立刻重摆，不等下一个 700ms。"""
        self._watch_content()

    def _apply_layout(self, aspect: float) -> None:
        scr = self.screen().availableGeometry() if self.screen() else None
        if scr is None or scr.width() <= 0 or scr.height() <= 0:
            return
        screen_aspect = scr.width() / max(1, scr.height())
        if aspect >= screen_aspect - 0.06:
            # 内容跟屏幕差不多宽或更宽（追剧横屏）：铺满整屏，任务栏一起盖住
            self.enter_immersive()
        else:
            # 竖屏手机：窗口就做成一扇竖窗，高度顶满，宽度按比例，画面里不留一条黑边
            self._fit_window(aspect, scr)

    def _fit_window(self, aspect: float, scr, depth: int = 0) -> None:
        if self._immersive or self.isFullScreen():
            self._immersive = False
            self._auto_resizing = True
            self._auto_guard = time.monotonic() + 1.2
            self.showNormal()
            self.canvas.set_bare(False)
            self.sync_look()
            # showNormal() 会在下一轮事件里把旧几何恢复回来，紧接着 resize 会被它盖掉，
            # 之前从全屏退回竖窗就一直卡在全屏宽的那个矩形上。等它摆完再设一次。
            if depth < 4:
                QTimer.singleShot(80, lambda: self._fit_window(aspect, scr, depth + 1))
            return
        h = int(scr.height())
        w = int(round(h * aspect))
        if w > int(scr.width() * 0.98):
            w = int(scr.width() * 0.98)
            h = int(round(w / max(0.1, aspect)))
        w, h = max(240, w), max(300, h)
        self._auto_resizing = True
        self.resize(w, h)
        # move() 定的是带标题栏的整个框架，得把标题栏和边框的高度算进去，
        # 否则客户区底边会顶到任务栏底下，画面底下被切掉一条
        extra = max(0, self.frameGeometry().height() - self.height())
        if extra:
            h = max(300, int(scr.height()) - extra)
            w = int(round(h * aspect))
            if w > int(scr.width() * 0.98):
                w = int(scr.width() * 0.98)
                h = int(round(w / max(0.1, aspect)))
            self.resize(w, h)
        self.move(scr.center().x() - w // 2, max(scr.top(), scr.bottom() - h - extra + 1))
        self._auto_resizing = False

    # ------------------------------------------------------------ 尺寸自适应
    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().resizeEvent(event)
        # 窗口换了形状就得把内嵌的 scrcpy 重新等比摆一次，否则它停在旧位置（画面贴左上、下面一条黑）
        if self.isVisible():
            QTimer.singleShot(0, self._sync_embed_now)
        # 用户自己拖过窗口就尊重用户的尺寸，不再自动改
        if self.isVisible() and not self._auto_resizing and time.monotonic() > self._auto_guard:
            self._user_sized = True

    def _sync_embed_now(self) -> None:
        app = getattr(self, "app", None)
        if app is not None and hasattr(app, "on_canvas_resize"):
            app.on_canvas_resize(self.canvas.host)

    def _auto_fit(self) -> None:
        """按裁掉黑边后的画面比例把窗口摆好（底边贴住任务栏上沿）。"""
        if not self.isVisible() or self._cinema or self._immersive:
            return
        scr = self.screen().availableGeometry() if self.screen() else None
        aspect = self.canvas.content_aspect()
        if scr is None or aspect is None:
            return
        canvas = self.canvas
        # 黑边还没量稳就先别定尺，否则会按整块竖屏算成一条窄窗
        if not canvas._trim_locked and not any(canvas._trim) and self._fit_tries < 3:
            self._fit_tries += 1
            self._fit_timer.start(1000)
            return
        self._fit_window(aspect, scr)

    # ------------------------------------------------------------ 铺满整屏
    def enter_immersive(self) -> None:
        """铺满整块屏幕：普通大窗口压不住任务栏，只有全屏才盖得住。"""
        if self._immersive and self.isFullScreen():
            return
        self._immersive = True
        self._auto_resizing = True
        self._auto_guard = time.monotonic() + 1.0
        self._fit_timer.stop()
        self.canvas.set_bare(True)
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self._auto_resizing = False
        self.sync_look()

    def exit_immersive(self) -> None:
        """Esc：退回普通窗口，可以拖到副屏或缩着看，底边仍贴任务栏。"""
        if not self._immersive:
            return
        self._user_layout = True
        self._immersive = False
        self._auto_resizing = True
        self._auto_guard = time.monotonic() + 0.8
        self.canvas.set_bare(False)
        self.showNormal()
        self._auto_resizing = False
        self.sync_look()
        self._fit_tries = 0
        self._auto_fit()

    def _escape(self) -> None:
        if self._cinema:
            self.app.exit_cinema()
            return
        if self._immersive:
            self.exit_immersive()

    # ------------------------------------------------------------ 全屏观影
    def enter_cinema(self) -> None:
        self._cinema = True
        self._immersive = True
        self.canvas.set_bare(True)
        self.showFullScreen()

    def toggle_cinema(self) -> None:
        """F 键：观影模式由主窗口统一切换（主窗口会一起隐藏/恢复）。"""
        if self._cinema:
            self.app.exit_cinema()
        else:
            self.app.enter_cinema()

    def _escape_cinema(self) -> None:
        if self._cinema:
            self.app.exit_cinema()

    def exit_cinema(self) -> None:
        if not self._cinema:
            return
        self._cinema = False
        self.canvas.set_bare(False)
        # 退出观影就退回普通窗口，主界面这时候也回来了，别再挡着整块屏幕
        self._immersive = False
        self._user_layout = False
        self._last_aspect = None
        self._auto_resizing = True
        self._auto_guard = time.monotonic() + 0.8
        self.showNormal()
        self._auto_resizing = False
        self.sync_look()
        self._fit_tries = 0
        self._auto_fit()

    # ------------------------------------------------------------ 生命周期
    def shutdown(self) -> None:
        """断开连接时由主窗口调用；不能再反过来触发一次断开。"""
        self._shutting = True
        self._cinema = False
        self._immersive = False
        self._look_timer.stop()
        self._user_layout = False
        self._last_aspect = None
        self.showNormal()
        self.hide()
        self._shutting = False

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        self._fit_timer.stop()
        self._look_timer.stop()
        if self._shutting or not self.app.engine:
            super().closeEvent(event)
            return
        items = [
            "手机画面与声音立即停止",
            "反向控制、剪贴板同步一起失效",
        ]
        rec = getattr(self.app, "recorder", None)
        if rec is not None and rec.running():
            items.append("正在录制会中断，已录的部分保留")
        items.append("要再看画面，得回主界面重新连接")
        dlg = ConfirmDialog(
            self,
            title="关闭画面窗口？",
            message="关掉这个窗口等于断开投屏，\n不是把画面收起来。",
            items=tuple(items),
            ok_text="关闭并断开",
            cancel_text="继续投屏",
        )
        if dlg.exec() != QDialog.Accepted:
            event.ignore()
            return
        self.app.disconnect_device()
        super().closeEvent(event)
