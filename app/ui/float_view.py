"""独立画面窗口：连上手机后单独弹一个窗口，里面只有手机画面。

刻意做得没有多余东西：没有侧栏、没有状态卡、没有按钮条。
双击画面进/出全屏，右键切填充方式，Esc 退出全屏（第一次按），再按一次关窗口。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from ..settings import CFG
from .video_canvas import VideoCanvas

FILL_ITEMS = (
    ("width", "宽度铺满（左右不留边）"),
    ("smart", "自适应填充"),
    ("fit", "原始比例"),
    ("crop", "铺满裁切"),
)


class FloatView(QWidget):
    """顶层窗口，由 MainWindow 持有；关闭只是隐藏，下次连接还能直接复用。"""

    hidden_by_user = Signal()

    def __init__(self, app, parent=None):
        super().__init__(None)
        self.app = app
        self.setWindowTitle("MirrorDeck · 手机画面")
        self.setStyleSheet("background: #05060A;")
        self.setMinimumSize(240, 240)
        self._auto_sized = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.canvas = VideoCanvas(self)
        # 没有卡片边框，画面直接贴到窗口边缘
        self.canvas.set_bare(True)
        # 默认「宽度铺满」+ 自动裁掉手机播放器自带的黑边：
        # 竖屏手机看横屏视频时，画面左右会各挂一条 180px 左右的黑杠，裁掉之后才能真正铺满。
        self.canvas.set_trim_black(True)
        self.canvas.set_fill(CFG.cinema.float_fill, CFG.cinema.subtitle_safe)
        self.canvas.set_idle()
        lay.addWidget(self.canvas)

        self.canvas.double_clicked.connect(self.toggle_fullscreen)
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._menu)

    # ------------------------------------------------------------------ 状态
    def set_frame(self, image: QImage) -> None:
        if image.isNull():
            return
        self.canvas.set_frame(image)

    def set_fill(self, mode: str, subtitle_safe: bool = True) -> None:
        self.canvas.set_fill(mode, subtitle_safe)

    def show_for_session(self) -> None:
        """每次新连接调用：重置一次性自适应尺寸，然后把窗口亮出来。"""
        self._auto_sized = False
        self.canvas.set_placeholder("正在接收手机画面…")
        self.show()
        self.raise_()
        self.activateWindow()

    def reset_auto_size(self) -> None:
        """转屏后允许再按新比例摆一次窗格。"""
        self._auto_sized = False

    def fit_to_video(self, width: int, height: int) -> None:
        """按手机画面的长宽比定一个合适的初始窗口大小（每段连接只做一次）。"""
        if self._auto_sized or width <= 0 or height <= 0:
            return
        self._auto_sized = True
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        max_h = int((area.height() if area else 1080) * 0.82)
        max_w = int((area.width() if area else 1920) * 0.6)
        scale = min(max_h / height, max_w / width, 1.35)
        w = max(240, int(width * scale))
        h = max(240, int(height * scale))
        self.resize(w, h)
        if area is not None:
            self.move(
                area.center().x() - w // 2 + 80,
                area.center().y() - h // 2,
            )

    # ------------------------------------------------------------- 全屏/菜单
    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _menu(self, pos) -> None:
        menu = QMenu(self)
        full = menu.addAction("退出全屏" if self.isFullScreen() else "全屏观看")
        full.triggered.connect(self.toggle_fullscreen)
        menu.addSeparator()
        mode = CFG.cinema.float_fill
        for key, label in FILL_ITEMS:
            act = menu.addAction(("● " if key == mode else "    ") + label)
            act.triggered.connect(lambda _=False, k=key: self._set_fill(k))
        trim = menu.addAction("自动裁掉手机黑边")
        trim.setCheckable(True)
        trim.setChecked(self.canvas._trim_on)
        trim.toggled.connect(self.canvas.set_trim_black)
        remeasure = menu.addAction("重新检测黑边")
        remeasure.setEnabled(self.canvas._trim_on)
        remeasure.triggered.connect(self.canvas.retrim)
        sharp = menu.addAction("画面锐化")
        sharp.setCheckable(True)
        sharp.setChecked(CFG.cinema.sharpen)
        sharp.toggled.connect(self._set_sharpen)
        menu.addSeparator()
        top = menu.addAction("窗口置顶")
        top.setCheckable(True)
        top.setChecked(bool(self.windowFlags() & Qt.WindowStaysOnTopHint))
        top.toggled.connect(self._set_on_top)
        menu.addSeparator()
        close = menu.addAction("关闭画面窗口")
        close.triggered.connect(self.close)
        menu.exec(self.canvas.mapToGlobal(pos))

    def _set_fill(self, mode: str) -> None:
        # 弹窗的填充方式单独记，不动主界面那套
        CFG.cinema.float_fill = mode
        CFG.save()
        self.set_fill(mode, CFG.cinema.subtitle_safe)

    def _set_sharpen(self, on: bool) -> None:
        CFG.cinema.sharpen = bool(on)
        CFG.save()
        self.app.decoder.set_cinema(CFG.cinema)

    def _set_on_top(self, on: bool) -> None:
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.show()

    # ---------------------------------------------------------------- events
    def changeEvent(self, e) -> None:
        # Windows 上「最大化」仍然会露出任务栏，只有真全屏才盖得住。
        # 用户点标题栏的最大化按钮时，直接切到真全屏，别让人看半截任务栏。
        if e.type() == QEvent.WindowStateChange and self.isMaximized() and not self.isFullScreen():
            QTimer.singleShot(0, self.showFullScreen)
        super().changeEvent(e)
    def keyPressEvent(self, e) -> None:
        key = e.key()
        if key == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.close()
            return
        if key in (Qt.Key_F, Qt.Key_F11):
            self.toggle_fullscreen()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e) -> None:
        # 关掉只是藏起来，解码器照常跑，主窗口里还有画面
        e.ignore()
        if self.isFullScreen():
            self.showNormal()
        self.hide()
        self.hidden_by_user.emit()
