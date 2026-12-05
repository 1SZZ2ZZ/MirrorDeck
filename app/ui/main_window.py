"""主窗口：导航、状态编排、收藏与投屏会话的调度中心。"""
from __future__ import annotations

import ctypes
import os
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QSystemTrayIcon,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..constants import SAFE_HD, hd_summary, max_side_of
from ..core import tools
from ..core import logbook
from ..core import notify
from ..core import appicons
from ..core import wintoast
from ..core import winclip
from ..core.adb import ADB, Device
from ..core.async_task import AsyncBridge
from ..core.audio_out import AudioPlayer
from ..core.cinema import DENOISE_LABELS, FILL_LABELS, KeepAwake
from ..core.decoder import StreamDecoder
from ..core.docscan import save_scanned
from ..core.pairing import PairServer
from ..core.pc_audio import PcAudioStreamer
from ..core.playback import AdbPlayback
from ..core.recorder import FrameRecorder, draw_watermark, record_path, save_snapshot
from ..core.scroll_watch import ScrollWatcher
from ..core.scrcpy_session import ScrcpySession, WindowEmbedder
from ..paths import default_transfer_dir
from ..paths import VERSION, config_path, project_root
from ..settings import CFG, DeviceRecord, HDConfig
from .device_menu import DeviceChip, DeviceMenu
from . import icons
from .camera_window import CameraWindow
from .float_view import FloatView
from .pages.cast import CastPage
from .pages.messages import SmsPage
from .pages.notifications import NotificationsPage
from .pages.photos import PhotosPage
from .pages.prefs import PrefsPage
from .pages.transfer import TransferPage
from .pages.wireless import PairPage
from .picture_window import PictureWindow
from .theme import ACCENT, BG, BORDER, ERR, HOVER, OK, PANEL, TEXT, TEXT2, TEXT3, WARN
from .widgets import Chip, IconButton, StatusDot, Toast


ICON_FILE = Path(__file__).resolve().parent.parent / "assets" / "mti-cast.ico"


def logo_pixmap(size: int = 64) -> QPixmap:
    """品牌标记：用 app/assets 里的图标文件，拿不到再退回内置画法。"""
    if ICON_FILE.exists():
        pm = QIcon(str(ICON_FILE)).pixmap(QSize(size, size))
        if not pm.isNull():
            pm.setDevicePixelRatio(1.0)
            out = QPixmap(size, size)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.drawPixmap(0, 0, size, size, pm)
            p.end()
            return out
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    radius = size * 0.26
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ACCENT))
    p.drawRoundedRect(0, 0, size, size, radius, radius)
    p.setBrush(QColor("#1C1305"))
    p.drawRoundedRect(int(size * 0.24), int(size * 0.28), int(size * 0.52), int(size * 0.34), size * 0.05, size * 0.05)
    p.drawRoundedRect(int(size * 0.24), int(size * 0.66), int(size * 0.30), int(size * 0.10), size * 0.04, size * 0.04)
    p.end()
    return pm


def app_icon() -> QIcon:
    if ICON_FILE.exists():
        ic = QIcon(str(ICON_FILE))
        if not ic.isNull():
            return ic
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(logo_pixmap(s))
    return ic


class PairFab(QWidget):
    """参考项目导航栏底部的「配对新设备」：一颗圆形的 + 按钮。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(60, 44)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("配对新设备")
        self._hover = False
        self._on = False

    def set_active(self, on: bool) -> None:
        self._on = on
        self.update()

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF((self.width() - 34) / 2, (self.height() - 34) / 2, 34, 34)
        bg = "#4A3A24" if self._hover else ("#44351F" if self._on else "#3A2F1F")
        p.setPen(QPen(QColor("#6B5327"), 1) if self._on else Qt.NoPen)
        p.setBrush(QColor(bg))
        p.drawEllipse(r)
        p.drawPixmap(int(r.center().x() - 8), int(r.center().y() - 8), icons.pixmap("plus", 16, ACCENT))


class LogoMark(QWidget):
    def __init__(self, size: int = 34, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._pm = logo_pixmap(size * 2)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if not self._pm.isNull():
            p.drawPixmap(self.rect(), self._pm)
            return
        r = self.rect().adjusted(0, 0, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(r, 9, 9)


class StatusPill(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Pill")
        self.setStyleSheet(
            f"QFrame#Pill {{ background: #161A21; border: 1px solid {BORDER}; border-radius: 15px; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 12, 0)
        lay.setSpacing(7)
        self.dot = StatusDot(TEXT3, size=8)
        lay.addWidget(self.dot)
        self.text = QLabel("未连接")
        self.text.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        lay.addWidget(self.text)
        self.setFixedHeight(30)

    def set_state(self, text: str, color: str = TEXT3, pulse: bool = False) -> None:
        self.text.setText(text)
        self.text.setStyleSheet(f"color: {color if color != TEXT3 else TEXT2}; font-size: 12px;")
        self.dot.set_color(color, pulse)


class _BlankTopLevelGuard(QObject):
    """兜住误变成顶层窗口的普通 QWidget：这种窗口没有标题，在 Windows 上就是白框。"""

    def __init__(self, host: "MainWindow"):
        super().__init__(host)
        self.host = host

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Show and isinstance(obj, QWidget) and obj is not self.host:
            try:
                if (obj.isWindow() and obj.windowType() in (Qt.Widget, Qt.Window)
                        and not obj.windowTitle()):
                    logbook.write("ui", f"收起空白顶层窗口：{type(obj).__name__} {obj.objectName()!r}")
                    obj.hide()
                    obj.setParent(self.host)
                    return True
            except Exception:
                pass
        return False


class MainWindow(QMainWindow):
    PAGES = (
        ("cast", "首页", "home"),
        ("notif", "通知", "bell"),
        ("sms", "消息", "chat"),
        ("photos", "照片", "image"),
    )
    TITLES = {
        "cast": ("屏幕投送", "把手机画面与声音实时送到这台电脑"),
        "notif": ("通知", "手机通知会集中显示在电脑上"),
        "pair": ("连接手机", "手机扫码，或从「附近的电脑」里点这台电脑"),
        "sms": ("消息", "在电脑上查看与复制手机短信"),
        "photos": ("照片", "浏览手机照片并传输到电脑"),
        "transfer": ("文件传输", "电脑与手机之间，拖拽即传"),
        "prefs": ("设置", "权限、水印、已配对设备与组件"),
    }

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"MirrorDeck {VERSION}")
        self.resize(1360, 860)
        self.setMinimumSize(1120, 700)

        # ---- 运行时
        self.adb = ADB
        self.scrcpy = ScrcpySession(self)
        self.embedder = WindowEmbedder(self)
        self.server = PairServer(self)
        self.server.display_name = CFG.pc_name
        self.decoder = StreamDecoder(self)
        self.cam_decoder = StreamDecoder(self)
        # 手机端编码器可能比它的 "start" 消息先吐出几帧（含 SPS/PPS）。
        # 解码器还没按最终尺寸起来时先把这些帧压住，等 start 到了再按顺序喂，
        # 否则首包被丢掉，只能等下一个关键帧，表现就是"刚连上静止一两秒"。
        self._pending_frames: list[bytes] = []
        self._awaiting_stream_start = False
        self.camera_window = CameraWindow(self)
        self._camera_on = False
        self._camera_busy = False
        self._pending_camera = ""
        self._pending_camera_scan = False
        self._pending_camera_timer = QTimer(self)
        self._pending_camera_timer.setSingleShot(True)
        self._pending_camera_timer.timeout.connect(self._on_pending_camera_timeout)
        # 剪贴板变更信号可能是在 Windows OLE 的输入同步回调里发出的，
        # 这时马上读剪贴板会触发 RPC_E_CANTCALLOUT_ININPUTSYNCCALL（0x8001010d）直接闪退。
        # 延后到事件循环里再读，既避开重入，也能把连续几次变更合并成一次发送。
        self._clip_timer = QTimer(self)
        self._clip_timer.setSingleShot(True)
        self._clip_timer.setInterval(120)
        self._clip_timer.timeout.connect(self._push_pc_clipboard)
        self.audio = AudioPlayer(self)
        self._scroll_watch = ScrollWatcher()
        self.pc_audio = PcAudioStreamer(self)
        self.pc_audio.failed.connect(self._on_pc_audio_failed)
        self.pc_audio.send_failed.connect(self._on_pc_audio_send_failed)
        self.recorder = FrameRecorder(self)
        self.bridge = AsyncBridge(self)
        self.float_view: FloatView | None = None
        self.device: Device | None = None
        self.engine = ""
        self.serial = ""
        self._focus = False
        self._cinema_mode = False
        self._awake = KeepAwake()
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(40)
        self._rec_timer.timeout.connect(self._record_tick)
        self._session_title = ""
        self._last_clip = ""
        self._last_control_hint = 0.0
        self._await_first_frame = 0.0
        self._connected_at = 0.0
        self._frames_this_session = 0
        self._media_ready = False
        self._media_hinted = False
        # 伴侣通道用来判断「是不是换了一条视频」，换视频时清掉音频积压。
        self._media_sig: tuple | None = None
        self._media_pos = 0
        # ADB 通道没有长连接，只能定时去查手机上的播放会话
        self.playback: AdbPlayback | None = None
        self._media_busy = False
        self._media_timer = QTimer(self)
        self._media_timer.setInterval(3000)
        self._media_timer.timeout.connect(self._media_tick)
        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(1000)
        self._frame_timer.timeout.connect(self._check_first_frame)

        # 画质护栏：_hd_good 是最近一次「真的出过画面」的参数，用来兜底回退
        from ..core.hdguard import clamp_hd as _clamp  # 局部导入，避免循环

        self._clamp_hd = _clamp
        self._native_size: tuple[int, int] | None = None
        # 启动先把上次存的画质过一遍护栏：4K60/原生90 这类组合会让手机编码器
        # 在第一帧就卡死，必须在建窗口之前降成能跑的 1600px 高帧率档。
        safe, _ = self._clamp_hd(CFG.hd, "adb", self._native_size)
        CFG.hd = safe
        CFG.save()
        # 兜底基准用刚过完护栏的配置，不能再用出厂 4K30：
        # 否则 60 档第一次没出画面会被“回退”回 4K30，下次连接又撞卡死。
        self._hd_good = replace(CFG.hd)
        self._hd_pending = False
        self._hd_fallback_used = False
        self._hd_guard = QTimer(self)
        self._hd_guard.setSingleShot(True)
        self._hd_guard.timeout.connect(self._hd_rollback)

        # 链路健康：手机还在发心跳、画面却不来了（切 4K、播受保护内容、编码器卡住），
        # 以前是画面定住、日志一行没有，只能靠用户猜。现在能自己发现、自己拉一把。
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(2000)
        self._health_timer.timeout.connect(self._check_stream_health)
        self._stall_since = 0.0
        self._stall_pokes = 0
        self._stall_last_poke = 0.0
        self._stall_dead = False
        self._beat_lost = False

        self._build_ui()
        # 兜住误变成顶层窗口的内部控件，避免 Windows 上闪出没有标题的白色空窗。
        self._top_guard = _BlankTopLevelGuard(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._top_guard)
        self._wire_engine()
        self._apply_dark_titlebar()
        # 不用 Qt 的 clipboard().dataChanged：它走 OLE，复制时偶尔会在输入同步回调里
        # 抛 0x8001010d 把整个进程带走。改成 Win32 轮询，慢半拍但不会闪退。
        self._clip_poll = QTimer(self)
        self._clip_poll.setInterval(900)
        self._clip_poll.timeout.connect(self._push_pc_clipboard)
        self._clip_poll.start()

        self._poll = QTimer(self)
        self._poll.setInterval(5000)
        self._poll.timeout.connect(self.poll_devices)
        self._poll.start()

        # USB 通道的画面是 scrcpy 自己的窗口，没有解码帧可量比例，
        # 只能问手机"现在屏幕是竖的还是横的"，窗口形状才能跟着追剧横屏走
        self._screen_aspect = 0.0
        self._screen_busy = False
        self._screen_timer = QTimer(self)
        self._screen_timer.setInterval(2400)
        self._screen_timer.timeout.connect(self._poll_screen)

        # 手机通知：伴侣通道是手机主动推，USB 通道没有推送口，只能定时问一次
        self._notif_timer = QTimer(self)
        self._notif_timer.setInterval(8000)
        self._notif_timer.timeout.connect(self._poll_notifications)
        self._notif_busy = False
        self._notif_seen: dict[str, tuple] = {}
        self._notif_dumped = False

        # Windows 系统通知：WinRT 的 Toast 会在这台机器的 OLE 输入同步上下文里
        # 抛 0x8001010d（RPC_E_CANTCALLOUT_ININPUTSYNCCALL），Python 侧接不住，
        # 整个进程会直接消失。先走 QSystemTrayIcon 的原生气泡，连接稳定优先。
        self._toast_ready = False
        self._toast_device = ""
        self._tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._tray_status_action = None
        self._tray_hint_shown = False
        self._really_quit = False

        QTimer.singleShot(400, self.poll_devices)
        QTimer.singleShot(600, self._boot_server)
        QTimer.singleShot(0, self._setup_tray)

    # ================================================================== UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ------------------------------------------------------------ 导航条
        self.nav = QFrame()
        self.nav.setFixedWidth(76)
        self.nav.setStyleSheet(f"QFrame {{ background: #101318; border-right: 1px solid {BORDER}; }}")
        nl = QVBoxLayout(self.nav)
        nl.setContentsMargins(8, 12, 8, 12)
        nl.setSpacing(6)
        logo = LogoMark(36)
        nl.addWidget(logo, 0, Qt.AlignHCenter)
        nl.addSpacing(14)

        self.nav_buttons: dict[str, QWidget] = {}
        self._badges: dict[str, int] = {}
        from .widgets import NavButton

        for key, label, icon_name in self.PAGES:
            nb = NavButton(key, label, icon_name)
            nb.clicked.connect(lambda _=False, k=key: self.set_page(k))
            self.nav_buttons[key] = nb
            nl.addWidget(nb, 0, Qt.AlignHCenter)
        nl.addStretch(1)

        # 参考项目导航栏底部：当前设备圆片 → 配对新设备 + → 设置。
        self.device_chip = DeviceChip()
        self.device_chip.clicked.connect(self.open_device_menu)
        nl.addWidget(self.device_chip, 0, Qt.AlignHCenter)
        nl.addSpacing(8)

        self.pair_fab = PairFab()
        self.pair_fab.clicked.connect(self.open_pairing)
        nl.addWidget(self.pair_fab, 0, Qt.AlignHCenter)
        nl.addSpacing(4)

        settings_btn = NavButton("prefs", "设置", "sliders")
        settings_btn.clicked.connect(lambda: self.set_page("prefs"))
        self.nav_buttons["prefs"] = settings_btn
        nl.addWidget(settings_btn, 0, Qt.AlignHCenter)
        outer.addWidget(self.nav)

        # ------------------------------------------------------------ 内容区
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        outer.addWidget(content, 1)

        self.topbar = QWidget()
        self.topbar.setObjectName("TopBar")
        self.topbar.setFixedHeight(58)
        self.topbar.setStyleSheet(
            f"QWidget#TopBar {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}"
        )
        tl = QHBoxLayout(self.topbar)
        tl.setContentsMargins(18, 0, 18, 0)
        tl.setSpacing(12)
        tbox = QVBoxLayout()
        tbox.setSpacing(0)
        self.page_title = QLabel("屏幕投送")
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(16)
        f.setWeight(QFont.DemiBold)
        self.page_title.setFont(f)
        tbox.addWidget(self.page_title)
        self.page_desc = QLabel("把手机画面与声音实时送到这台电脑")
        self.page_desc.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        tbox.addWidget(self.page_desc)
        tl.addLayout(tbox, 1)

        self.pill = StatusPill()
        tl.addWidget(self.pill)

        self.connect_btn = QPushButton("连接设备")
        self.connect_btn.setObjectName("Primary")
        self.connect_btn.setCursor(Qt.PointingHandCursor)
        self.connect_btn.setFixedHeight(30)
        self.connect_btn.setMinimumWidth(96)
        self.connect_btn.clicked.connect(self.connect_usb)
        tl.addWidget(self.connect_btn)

        more = IconButton("more", "更多", 30, 16)
        more.clicked.connect(self._show_more)
        self.more_btn = more
        tl.addWidget(more)
        cl.addWidget(self.topbar)

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        self.cast_page = CastPage(self)
        self.picture = PictureWindow(self)
        self.cast_page.extra_canvas = self.picture.canvas
        self.picture.canvas.installEventFilter(self.cast_page)
        self.pair_page = PairPage(self)
        self.sms_page = SmsPage(self)
        self.notif_page = NotificationsPage(self)
        self.photos_page = PhotosPage(self)
        self.transfer_page = TransferPage(self)
        self.prefs_page = PrefsPage(self)
        self.cast_page.notificationsChanged.connect(self.notif_page.refresh)
        for key, page in (
            ("cast", self.cast_page),
            ("pair", self.pair_page),
            ("notif", self.notif_page),
            ("sms", self.sms_page),
            ("photos", self.photos_page),
            ("transfer", self.transfer_page),
            ("prefs", self.prefs_page),
        ):
            self.pages[key] = page
            self.stack.addWidget(page)
        cl.addWidget(self.stack, 1)

        self.toast_widget = Toast(self)
        self.set_page("cast")
        self._sync_device_chip()

        QShortcut(QKeySequence("Ctrl+S"), self, self.snapshot)
        QShortcut(QKeySequence("Ctrl+R"), self, self.toggle_record)
        QShortcut(QKeySequence("F11"), self, self.toggle_focus)
        QShortcut(QKeySequence("F"), self, self.toggle_cinema_mode)
        QShortcut(QKeySequence("Ctrl+H"), self, self.toggle_clean_ui)
        QShortcut(QKeySequence("Ctrl+J"), self, self.open_cinema_panel)
        QShortcut(QKeySequence("Space"), self, self.cinema_play_pause)
        QShortcut(QKeySequence("Left"), self, lambda: self.cinema_skip(-10))
        QShortcut(QKeySequence("Right"), self, lambda: self.cinema_skip(10))
        QShortcut(QKeySequence("Escape"), self, self._escape)
        self.setAcceptDrops(True)

    def _apply_dark_titlebar(self) -> None:
        if os.name != "nt":
            return
        try:
            hwnd = int(self.winId())
            value = ctypes.c_int(1)
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
        except Exception:
            pass

    # ============================================================== 引擎
    def _wire_engine(self) -> None:
        self.scrcpy.log.connect(self.cast_page.append_log)
        self.scrcpy.stopped.connect(self._on_scrcpy_stopped)
        self.scrcpy.stats.connect(lambda fps: self.cast_page.set_stats(fps=fps))
        self.server.video_frame.connect(self._on_video_frame)
        self.server.camera_frame.connect(self.cam_decoder.feed)
        self.server.camera_state.connect(self._on_camera_state)
        self.camera_window.stop_requested.connect(self.stop_phone_camera)
        self.camera_window.switch_requested.connect(self.switch_phone_camera)
        self.camera_window.captured.connect(self._on_camera_capture)
        self.cam_decoder.frame.connect(self.camera_window.set_frame)
        self.cam_decoder.failed.connect(self._on_camera_decode_error)
        self.server.audio_frame.connect(self.audio.feed)
        self.server.client_connected.connect(self._on_companion)
        self.server.client_disconnected.connect(self._on_companion_lost)
        # 手机端后台待命：只用来发手机控制，不改投屏状态
        self.server.idle_connected.connect(self._on_idle_connected)
        self.server.log.connect(self.pair_page.append_log)
        self.server.log.connect(lambda m: logbook.write("pair", m))
        self.server.client_connected.connect(lambda info: logbook.write(
            "pair", f"connected {info.name} {info.address} {info.width}x{info.height} {info.codec}"))
        self.server.client_disconnected.connect(lambda: logbook.write("pair", "disconnected"))
        self.server.message.connect(self._on_companion_message)
        self.server.stats.connect(self._on_companion_stats)
        self.decoder.frame.connect(self.picture.canvas.set_frame)
        self.decoder.frame.connect(self._feed_float)
        self.decoder.frame.connect(self._watch_scroll)
        self.decoder.frame.connect(lambda *_: self._on_frame())
        self.decoder.failed.connect(lambda m: self.toast(m, "err"))
        self.decoder.failed.connect(lambda m: logbook.write("decode", m))
        self.decoder.stalled.connect(self._on_decoder_stalled)
        self.decoder.needs_keyframe.connect(self._request_video_keyframe)
        self.audio.failed.connect(lambda m: self.log(m))
        self.recorder.failed.connect(lambda m: self.toast(m, "err"))
        self.recorder.finished.connect(self._on_record_done)

    def _boot_server(self) -> None:
        ok, err = self.server.start(CFG.server_port)
        if not ok:
            self.toast(err, "err")

    # =========================================================== 设备发现
    def poll_devices(self) -> None:
        if self.engine:
            return
        self.bridge.call(self.adb.devices, self._on_devices)

    def _on_devices(self, devices: list) -> None:
        ready = [d for d in devices if d.state == "device"]
        unauthorized = [d for d in devices if d.state == "unauthorized"]
        if ready:
            d = ready[0]
            self.pill.set_state(f"{d.display_name} · {'无线' if d.is_wireless else '有线'}", OK, True)
            self.connect_btn.setText("连接")
        elif unauthorized:
            self.pill.set_state("等待手机确认调试", WARN, True)
            self.connect_btn.setText("连接")
        else:
            self.pill.set_state("未连接", TEXT3)
            self.connect_btn.setText("连接设备")

    def active_device(self) -> Device | None:
        return self.device

    def media_source(self):
        """短信 / 相册的数据源：扫码走伴侣通道，数据线走 ADB。

        以前这两个页面写死走 adb，扫码连上时 serial 是 companion:ip，
        adb 不认识，页面就永远是空的。
        """
        from ..core.media import AdbMedia, CompanionMedia

        if self.engine == "companion":
            return CompanionMedia(self.server)
        if self.device is None:
            return None
        return AdbMedia(self.adb, self.device.serial)

    # ============================================================== 连接
    def connect_usb(self) -> None:
        self.bridge.call(self.adb.devices, self._on_usb_devices, lambda m: self.toast(f"检查设备失败：{m}", "err"))

    def _on_usb_devices(self, devs: list) -> None:
        ready = [d for d in devs if d.state == "device"]
        if not ready:
            if any(d.state == "unauthorized" for d in devs):
                self.toast("请在手机上点“允许 USB 调试”", "warn")
            else:
                self.toast("没有发现设备，请检查数据线或改用扫码连接", "warn")
                self.open_pairing()
            return
        d = ready[0]
        self.connect_serial(d.serial, d.kind)

    def connect_serial(self, serial: str, kind: str = "usb") -> None:
        st = tools.status()
        if st.adb is None:
            self.toast("缺少 adb，请先在设置中下载 platform-tools", "err")
            self.set_page("prefs")
            return
        if st.scrcpy is None:
            self.toast("缺少 scrcpy，请先在设置中下载", "err")
            self.set_page("prefs")
            return
        if self.engine:
            self.disconnect_device(silent=True)
        # 启动连接也走一遍护栏：上次存的 4K60/原生90 不能原样扔给编码器，
        # 否则一上来就是 MediaCodec 卡死，用户连设置页都进不去。
        safe, _notes = self._clamp_hd(CFG.hd, "adb", self._native_size)
        CFG.hd = safe
        CFG.save()
        cfg = CFG.hd.to_dict()
        side = max_side_of(cfg["resolution"], cfg.get("custom_side", 1440))
        title = f"MirrorDeck-{serial.replace(':', '_')}-{int(time.time())}"
        self._session_title = title
        ok, err = self.scrcpy.start(
            serial,
            cfg,
            CFG.permissions,
            side,
            title,
            borderless=CFG.embed_window,
        )
        if not ok:
            self.toast(f"启动投屏失败：{err}", "err")
            return
        self.engine = "adb"
        self.serial = serial
        self.device = Device(serial=serial, model=serial)
        # 页面如果正好停在「消息」，设备刚连上就要把“未连接”提示换成真实会话。
        if getattr(self, "sms_page", None) is not None:
            QTimer.singleShot(700, self.sms_page.reload)
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.apply_channel_limits("adb")
        self._start_notif_watch()
        self.playback = AdbPlayback(self.adb, serial)
        self._media_timer.start()
        QTimer.singleShot(900, self._media_tick)
        self._connect_ts = time.time()
        self.set_page("cast")
        self.cast_page.set_connected(True, serial, "正在建立画面…", kind)
        self.picture.sync_look()
        if CFG.embed_window:
            self.picture.open_for(serial)
        else:
            # 独立画面窗口由 scrcpy 自己打开；不要再盖一层空的 Qt 画面窗。
            self.picture.shutdown()
        self.pill.set_state("正在投屏", OK, True)
        self.connect_btn.setText("断开")
        try:
            self.connect_btn.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.connect_btn.clicked.connect(self.disconnect_device)
        QTimer.singleShot(1100, lambda: self._try_embed(title))
        self._fetch_device_info(serial)
        self._screen_aspect = 0.0
        self._screen_timer.start()
        self._poll_screen()
        if kind == "wifi":
            self.toast("无线投屏已连接", "ok")

    def _try_embed(self, title: str) -> None:
        if self.engine != "adb" or not self.scrcpy.running():
            return
        if not CFG.embed_window:
            self.picture.shutdown()
            return
        host = self.picture.canvas.set_embed_host()
        # 原生分辨率启动比 1080p 慢：手机要先建 2400p 编码器、PC 再建 D3D 纹理，
        # 实测窗口要 4–8 秒才出现，原来 6 秒的窗口刚好卡在边上。
        self.embedder.attach_async(title, host, 12.0, self._on_embed_done)

    def _on_embed_done(self, ok: bool) -> None:
        if not ok:
            # 再等一轮：首帧还没出来时窗口尺寸为 0，也会被当成失败
            if getattr(self, "_embed_tries", 0) < 2 and self.scrcpy.running():
                self._embed_tries = getattr(self, "_embed_tries", 0) + 1
                self.log(f"画面窗口还没出现，再等一轮（第 {self._embed_tries} 次）")
                QTimer.singleShot(2500, lambda: self._try_embed(self._session_title))
                return
            self.picture.shutdown()
            self.toast("未能内嵌画面窗口，已使用独立窗口", "warn")
            return
        self._embed_tries = 0
        self.cast_page.set_connected(
            True,
            self.device.display_name if self.device else self.serial,
            f"{hd_summary(CFG.hd.to_dict())}",
            "wifi" if ":" in self.serial else "usb",
        )

    # ------------------------------------------------------- 画面形状（USB）
    def _poll_screen(self) -> None:
        """问手机当前屏幕方向，用来给画面窗口定形状。"""
        if self.engine != "adb" or not self.serial or self._screen_busy:
            return
        serial = self.serial
        self._screen_busy = True

        def done(size):
            self._screen_busy = False
            if self.serial != serial or not size:
                return
            w, h = size
            self._native_size = (int(w), int(h))
            a = w / max(1, h)
            if abs(a - self._screen_aspect) < 0.02:
                return
            self._screen_aspect = a
            self.picture.refresh_layout()
            self._sync_embed()

        def fail(_msg):
            self._screen_busy = False

        self.bridge.call(lambda: self.adb.screen_size(serial), done, fail)

    def picture_aspect(self) -> float | None:
        """画面内容此刻的真实比例：无线看解码帧，USB 看手机屏幕方向。"""
        if self.engine == "adb" and self._screen_aspect > 0:
            return self._screen_aspect
        return self.picture.canvas.content_aspect()

    def _fetch_device_info(self, serial: str) -> None:
        def done(info: dict):
            model = info.get("model") or serial
            brand = info.get("brand") or ""
            name = f"{brand} {model}".strip()
            self.device = Device(serial=serial, model=model)
            self.cast_page.set_connected(True, name, f"{model} · Android {info.get('android','?')}", "wifi" if ":" in serial else "usb")
            self.cast_page.set_stats(battery=info.get("battery", ""))
            CFG.touch_device(serial, name, "wifi" if ":" in serial else "usb", model, serial.split(":")[0] if ":" in serial else "")
            self.prefs_page.refresh_history()
            self._sync_device_chip()

        self.bridge.call(lambda: self.adb.device_info(serial), done, lambda m: None)

    def _on_scrcpy_stopped(self, code: int) -> None:
        if self.engine != "adb":
            return
        quick = time.time() - getattr(self, "_connect_ts", 0) < 6
        self.log(f"投屏进程结束（code={code}）")
        self._reset_connection()
        # 投屏失败时主窗口可能还藏在画面窗后面；一定要把它放回来，
        # 否则用户看到的是“App 没反应/窗口消失”，而不是一条错误提示。
        self.picture.shutdown()
        if not self.isVisible():
            self.showNormal()
            self.raise_()
            self.activateWindow()
        if quick:
            self.toast("连接没有建立起来：请检查手机上的 USB 调试授权，或改用扫码连接", "err")
        elif code not in (0, 1):
            self.toast("投屏意外中断，请重新连接", "err")

    def disconnect_device(self, silent: bool = False) -> None:
        if self.engine == "adb":
            self.embedder.detach()
            self.scrcpy.stop()
        elif self.engine == "companion":
            # 先让手机收到 bye，让手机把这次当成“用户主动断开”销毁会话；
            # 立刻 close 会和 bye 抢跑，手机反而会当作网络断线保留会话。
            self.server.send_json({"t": "bye"})
            self.decoder.stop()
            self.audio.stop()
            QTimer.singleShot(1200, self._close_if_still_disconnected)
        self._reset_connection()
        if not silent:
            self.toast("已断开连接")

    def _close_if_still_disconnected(self) -> None:
        """主动断开后给手机 1.2 秒收 bye；手机没关连接再由电脑兜底关闭。"""
        if self.engine or not self.server.is_connected():
            return
        try:
            self.server._close_conn()
        except Exception:
            pass

    def _reset_connection(self) -> None:
        self._stop_notif_watch()
        self._media_timer.stop()
        self.playback = None
        self._media_sig = None
        self._media_pos = 0
        self._scroll_watch.reset()
        if self._cinema_mode:
            self.exit_cinema()
        self._screen_timer.stop()
        self._screen_aspect = 0.0
        self.picture.shutdown()
        self._hd_guard.stop()
        self._hd_pending = False
        self._health_timer.stop()
        self._notice("")
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.apply_channel_limits("companion")
        self.cast_page.set_clean_ui(False)
        self._media_ready = False
        self._media_hinted = False
        self._awake.set(False)
        self.engine = ""
        self.device = None
        self.serial = ""
        self._set_tray_status("未连接")
        self._sync_device_chip()
        self.hide_float_view()
        self.cast_page.set_connected(False)
        self.pill.set_state("未连接", TEXT3)
        if getattr(self, "sms_page", None) is not None:
            QTimer.singleShot(500, self.sms_page.reload)
        self.connect_btn.setText("连接设备")
        try:
            self.connect_btn.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.connect_btn.clicked.connect(self.connect_usb)
        self.connect_btn.setObjectName("Primary")
        self.connect_btn.setStyleSheet("")
        if self.recorder.running():
            self.toggle_record()

    # ========================================================== 手机通知
    def _start_notif_watch(self) -> None:
        self._notif_seen = {}
        self._notif_dumped = False
        self._notif_busy = False
        self._notif_timer.start()

    def _stop_notif_watch(self) -> None:
        self._notif_timer.stop()
        self._notif_busy = False

    def _poll_notifications(self) -> None:
        if self._notif_busy or self.engine != "adb" or not self.serial:
            return
        serial = self.serial
        self._notif_busy = True
        # 通知栏全量 dump 有近 800KB，先在手机上筛掉不用的行，只传十几 KB 回来
        cmd = (
            "dumpsys notification --noredact | grep -E 'NotificationRecord\\(|"
            "android\\.(title|text|bigText)=|^[[:space:]]+flags=0x|^[[:space:]]+when='"
        )
        self.bridge.call(
            lambda: self.adb.shell(serial, cmd, timeout=15),
            self._on_notif_dump,
            lambda _m: setattr(self, "_notif_busy", False),
        )

    def _on_notif_dump(self, out) -> None:
        self._notif_busy = False
        if self.engine != "adb" or out is None:
            return
        items = notify.parse(out or "")
        # 手机通知栏清空了就跟着清空，别留一堆过期消息在首页
        self.cast_page.sync_notifications(items)
        # 刚连上的第一批是"历史遗留"，只记账不弹窗，免得一插线就炸出五条
        first = not self._notif_dumped
        self._notif_dumped = True
        fresh = [
            it
            for it in reversed(items)
            if str(it.get("key") or "")
            and self._notif_seen.get(str(it.get("key"))) != (str(it.get("title") or ""), str(it.get("text") or ""))
        ]
        # 一口气来太多就只弹最新的三条，其余收进首页，别糊满整个右下角
        for idx, item in enumerate(fresh):
            self._toast_notification(item, backfill=first, quiet=idx >= 3)
        if not first and len(fresh) > 3 and CFG.notify_toast:
            more = len(fresh) - 3
            self._toast_device = self._phone_label()
            if self._toast_ready:
                wintoast.post(
                    f"还有 {more} 条通知",
                    "都收在首页「通知」卡里了",
                    app="MirrorDeck",
                    device=self._toast_device,
                    key="summary",
                )

    # ------------------------------------------------------------ 系统通知
    def _phone_label(self) -> str:
        name = ""
        try:
            name = self.cast_page.dev_name.text().strip()
        except Exception:
            name = ""
        return "" if name in ("", "未连接") else name

    def _toast_notification(self, item: dict, backfill: bool = False, quiet: bool = False) -> None:
        """把一条手机通知弹成 Windows 通知；同一条内容只弹一次。"""
        key = str(item.get("key") or "")
        title = str(item.get("title") or "").strip()
        text = str(item.get("text") or "").strip()
        if not key or (not title and not text):
            return
        sig = (title, text)
        if self._notif_seen.get(key) == sig:
            return
        self._notif_seen[key] = sig
        if len(self._notif_seen) > 400:
            for old in list(self._notif_seen)[:150]:
                self._notif_seen.pop(old, None)
        if backfill or quiet or not CFG.notify_toast:
            return
        app = str(item.get("app") or "通知").strip()
        pkg = str(item.get("pkg") or "")
        if str(getattr(CFG, "notify_rules", {}).get(pkg, "show") or "show") != "show":
            return
        self._toast_device = self._phone_label()
        icon = appicons.cached(str(item.get("pkg") or ""))
        icon_path = str(icon) if icon is not None else ""
        ok = False
        if self._toast_ready:
            ok = wintoast.post(
                title or app,
                text,
                app=app,
                device=self._toast_device,
                icon=icon_path,
                key=key,
            )
            if not ok:
                self._toast_ready = False
        if not ok:
            # 托盘气泡在 Windows 上也走 Shell 通知链路，偶尔会在 OLE 输入同步
            # 回调里抛 0x8001010d。这里宁可不弹系统通知，也不让主线程被 COM 打崩。
            self.toast(f"{app} · {title or text}", "plain")

    def _setup_tray(self) -> None:
        """常驻托盘：关主窗口只收进托盘，真正退出走托盘菜单。"""
        if self._tray is not None:
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        ico = project_root() / "app" / "assets" / "mti-cast.ico"
        icon = QIcon(str(ico)) if ico.exists() else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("MirrorDeck · 手机投屏")

        menu = QMenu(self)
        status = menu.addAction("未连接")
        status.setEnabled(False)
        menu.addSeparator()
        menu.addAction("显示 MirrorDeck", self._show_from_tray)
        menu.addAction("退出", self.quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.messageClicked.connect(self._on_toast_clicked)
        tray.show()
        self._tray = tray
        self._tray_menu = menu
        self._tray_status_action = status

    def _set_tray_status(self, text: str) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        tray.setToolTip(f"MirrorDeck · {text}")
        if self._tray_status_action is not None:
            self._tray_status_action.setText(text)

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._really_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _balloon(self, title: str, body: str) -> None:
        """WinRT 不可用时的兜底：走托盘气泡，Windows 一样收进通知中心。"""
        self._setup_tray()
        if self._tray is None:
            return
        self._tray.showMessage(title, body, QSystemTrayIcon.Information, 6000)

    def _on_toast_clicked(self, _key: str = "") -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def test_toast(self) -> None:
        """设置页的「发一条测试通知」。"""
        ok = False
        if self._toast_ready:
            try:
                ok = wintoast.test()
            except Exception:
                ok = False
        if not ok:
            self.toast("通知已接通，手机来消息时会在这里提示", "ok")
        self.toast("已发一条测试通知，看右下角", "ok")


    def dismiss_notification(self, key: str) -> None:
        wintoast.remove(key, getattr(self, "_toast_device", ""))
        if self.engine == "companion" and self.server.is_connected():
            self.server.send_json({"t": "notif-dismiss", "key": key})

    def dismiss_all_notifications(self) -> None:
        wintoast.clear()
        if self.engine == "companion" and self.server.is_connected():
            self.server.send_json({"t": "notif-dismiss-all"})

    def request_notification_icons(self, pkgs: list[str]) -> None:
        """USB 通道没有图标信息：让手机端把图标画成 PNG，再拉回来存到本地缓存。"""
        pkgs = [p for p in dict.fromkeys(pkgs) if p]
        if not pkgs:
            return
        if self.engine != "adb" or not self.serial:
            self.cast_page.clear_icon_pending(pkgs)
            return
        serial = self.serial

        def done(found: dict) -> None:
            self.cast_page.set_icons(found)
            self.cast_page.clear_icon_pending(pkgs)

        self.bridge.call(
            lambda: appicons.fetch(self.adb, serial, pkgs),
            done,
            lambda _m: self.cast_page.clear_icon_pending(pkgs),
        )

    def _expected_stream_size(self, native: tuple[int, int]) -> tuple[int, int]:
        """按手机端 computeOutSize 的同一规则算首帧尺寸。"""
        w, h = native
        if CFG.hd.resolution == "native" or w <= 0 or h <= 0:
            return w, h
        long_side = max_side_of(CFG.hd.resolution, CFG.hd.custom_side)
        if not long_side:
            return w, h
        scale = long_side / max(w, h)
        return (
            max(2, int(w * scale) // 2 * 2),
            max(2, int(h * scale) // 2 * 2),
        )

    # ========================================================== 伴侣通道
    def _on_companion(self, info) -> None:
        self._reset_phone_audio()
        # 新会话先回 AAC 默认；手机随后会用 audio_cfg 声明 PCM。
        self.audio.reset_format()
        self._connected_at = time.time()
        self._frames_this_session = 0
        self._stall_since = 0.0
        self._stall_pokes = 0
        self._stall_last_poke = 0.0
        self._stall_dead = False
        self._beat_lost = False
        self._health_timer.start()
        self.engine = "companion"
        # 刚连上时不要立刻把电脑剪贴板推过去：那是用户之前复制的内容，可能很私密。
        # 先把当前内容作为基线，只有连上之后新复制的才同步。
        try:
            self._last_clip = winclip.get_text() if winclip.available() else ""
        except Exception:
            self._last_clip = ""
        self._stop_notif_watch()
        self._notif_seen = {}
        self._media_timer.stop()
        self.playback = None
        self._media_sig = None
        self._media_pos = 0
        self._scroll_watch.reset()
        self.log(f"手机端 App 版本：{getattr(info, 'app_ver', '') or '未知（1.5.0 之前的包）'}")
        self.serial = f"companion:{info.address}"
        self.device = Device(serial=self.serial, model=info.model or info.name)
        self._set_tray_status(f"已连接 · {info.name}")
        if getattr(self, "sms_page", None) is not None:
            QTimer.singleShot(700, self.sms_page.reload)
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.apply_channel_limits("companion")
        self.set_page("cast")
        self.cast_page.set_connected(
            True,
            info.name,
            f"{info.width}×{info.height} · {info.codec.upper()} · 局域网",
            "wifi",
        )
        self.pill.set_state(f"{info.name} · 无线", OK, True)
        self.connect_btn.setText("断开")
        try:
            self.connect_btn.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.connect_btn.clicked.connect(self.disconnect_device)
        self.decoder.reset_restarts()
        self._pending_frames.clear()
        self._awaiting_stream_start = True
        conn_native = (
            (int(info.width), int(info.height))
            if info.width and info.height
            else self._native_size
        )
        # 连上先按通道上限收一遍参数，避免上次存下的"拉满"配置一上来就把链路顶死
        safe, notes = self._clamp_hd(CFG.hd, "companion", conn_native)
        if safe != CFG.hd:
            CFG.hd = safe
            CFG.save()
            self.prefs_page.hd_panel.sync_from_cfg()
            self.prefs_page.hd_panel.show_notes(notes)
            self.cast_page.refresh()
            for n in notes:
                self.log(f"画质已收窄：{n}")
        # 真 4K 至少给到 50 Mbps，否则 3840 长边只有 24 Mbps，画面会糊成“假 4K”。
        if CFG.hd.resolution == "4k" and CFG.hd.bitrate_mbps < 50:
            CFG.hd = replace(CFG.hd, bitrate_mbps=50)
            CFG.save()
            self.prefs_page.hd_panel.sync_from_cfg()
            self.log("4K 码率已提升到 50 Mbps")
        self._hd_good = replace(CFG.hd)
        # 配置越早下发越好：手机端在拿到录屏授权后会等这份配置再起第一个编码器。
        self.server.send_config(CFG.hd.to_dict())
        self.server.send_cinema(CFG.cinema.to_dict())
        if info.width and info.height:
            native = (int(info.width), int(info.height))
            self._native_size = native
            # 不能拿手机屏幕尺寸当解码尺寸：手机会按清晰度档位先缩放再编码。
            # 这里按同一套规则算出手机真正要输出的尺寸，让解码器和第一帧对齐，
            # 避免"先用屏幕尺寸起解码器、收到 start 又重建"造成首连静止。
            w, h = self._expected_stream_size(native)
            self.decoder.set_cinema(CFG.cinema)
            self.decoder.start(w, h, info.codec, CFG.hd.fps)
            self.log(f"解码器已启动：{w}×{h} · {info.codec}")
        else:
            self.log("手机没有上报画面尺寸，等第一个关键帧再启动解码器")
        self._hd_pending = False
        self._hd_fallback_used = False
        if CFG.perm("audio"):
            self.audio.start(1.0 if not CFG.cinema.audio_independent else CFG.audio_volume / 100.0)
        self.picture.sync_look()
        self.picture.open_for(info.name)
        self._apply_keep_awake()
        CFG.touch_device(self.serial, info.name, "companion", info.model, info.address)
        self.prefs_page.refresh_history()
        self._sync_device_chip()
        self.toast("手机已连接，等待画面…", "ok")
        self._await_first_frame = time.time()
        self._frame_timer.start()
        # 画面已经有独立窗口，不再自动叠一个悬浮小窗（设置里仍可手动打开）

    def _request_video_keyframe(self) -> None:
        """PC 端解码队列压满时，让手机补一个关键帧，而不是继续丢帧黑屏。"""
        if self.engine == "companion" and self.server.is_connected():
            self.server.send_json({"t": "keyframe"})

    def _on_decoder_stalled(self) -> None:
        if self.engine == "companion":
            self.log("解码器 2.5 秒无输出，已自动重启")
            self.toast("画面卡住了，正在自动恢复…", "warn")

    # ------------------------------------------------------------ 链路健康
    def _notice(self, text: str) -> None:
        """画面顶上那条提示，主界面和独立窗口都要挂。"""
        self.cast_page.canvas.set_notice(text)
        self.picture.canvas.set_notice(text)
        fv = self.float_view
        if fv is not None:
            fv.canvas.set_notice(text)

    def _check_stream_health(self) -> None:
        if self.engine != "companion" or not self.server.is_connected():
            return
        # 用户在手机上按了暂停：画面本来就不来，别提示"卡住了"
        if getattr(self.server, "paused_by_phone", False):
            if self._stall_since or self._stall_pokes or self._stall_dead:
                self._stall_since = 0.0
                self._stall_pokes = 0
                self._stall_last_poke = 0.0
                self._stall_dead = False
                self._notice("")
            self._beat_lost = False
            return
        now = time.monotonic()
        beat_age = now - (self.server.last_beat or now)
        video_age = now - (self.server.last_video or now)

        # ① 心跳也没了：手机端整条连接不在了（后台被杀、Wi-Fi 断了、App 崩了）
        if beat_age > 10.0:
            if not self._beat_lost:
                self._beat_lost = True
                self._notice("手机端没有回应：可能被系统清了后台，或 Wi-Fi 断了")
                self.log(f"手机端 {beat_age:.0f} 秒连心跳都没有了")
                self.toast("手机端没响应了，看一眼手机是不是还在投屏", "warn")
            return
        self._beat_lost = False

        # ② 画面回来了：把提示撤掉
        # 静态画面时编码器本来就可能不再吐包（不是所有机型都支持重复上一帧），
        # 阈值放长到 10 秒，别把“没变化”误判成“卡死”反复重启编码器。
        if video_age < 10.0:
            if self._stall_since:
                self.log("画面恢复")
            self._stall_since = 0.0
            self._stall_pokes = 0
            self._stall_last_poke = 0.0
            self._stall_dead = False
            self._notice("")
            return

        # ③ 心跳在、画面 10 秒不来：采集/编码可能真卡住了。只重启一次编码器。
        if not self._stall_since:
            self._stall_since = now
            self.log(f"手机端 {video_age:.1f} 秒没有画面（心跳正常），准备重启它的编码器")
        if self._stall_pokes < 1 and now - self._stall_last_poke > 1.0:
            self._stall_pokes += 1
            self._stall_last_poke = now
            self._notice("手机端画面停住了，正在让它补关键帧…")
            self.server.send_json({"t": "keyframe"})
            self.log("已请求手机补一个关键帧")
            return
        if video_age > 22 and not self._stall_dead:
            self._stall_dead = True
            self._notice("画面一直没回来：多半是 4K / 受保护内容录不了，试着切回 1080p 或关掉 HDR")
            self.log("重启编码器后仍无画面：4K、HDR 或版权保护画面（DRM）无法被录屏")
            self.toast("这段画面录不下来，切回 1080p 或关掉 HDR 再试", "warn")

    def _check_first_frame(self) -> None:
        if self.engine != "companion" or not self._await_first_frame:
            self._frame_timer.stop()
            return
        if time.time() - self._await_first_frame < 8:
            return
        self._frame_timer.stop()
        self._await_first_frame = 0.0
        # 一帧都没出来：先把画质降回出厂档再试一次，很多"连上就卡死"都是参数下太重
        if not self._hd_fallback_used:
            self._hd_fallback_used = True
            heavy = replace(CFG.hd)
            from ..settings import HDConfig as _HD

            safe = _HD(
                resolution=SAFE_HD["resolution"],
                fps=SAFE_HD["fps"],
                bitrate_mbps=SAFE_HD["bitrate_mbps"],
                codec=SAFE_HD["codec"],
            )
            if heavy != safe:
                CFG.hd = safe
                CFG.save()
                self.prefs_page.hd_panel.sync_from_cfg()
                self.prefs_page.hd_panel.show_notes(
                    [f"8 秒没有画面，已把画质从 {heavy.fps}fps·{heavy.bitrate_mbps}Mbps 降回 1080p·30fps·16Mbps"]
                )
                self.cast_page.refresh()
                self.log(
                    f"8 秒没有画面，画质回退：{heavy.to_dict()} → {safe.to_dict()}"
                )
                if self.server.is_connected():
                    self.server.send_config(CFG.hd.to_dict())
                self._await_first_frame = time.time()
                self._frame_timer.start()
                self.toast("这套画质手机扛不住，已自动降回 1080p·30fps·16Mbps 重试", "warn")
                return
        if self.decoder.running():
            self.log("已连接但 8 秒没有画面：多半是手机端编码没起来，或 PC 防火墙拦了 UDP 之外的回包")
            self.toast("连上了但没有画面，点「断开」后重新扫码试试", "warn")


    # ============================================================== 手机相机
    def _on_idle_connected(self, info) -> None:
        self.log(f"手机端后台待命已就绪：{info.name}（{info.address}）")
        self._set_tray_status(f"后台待命 · {info.name}")
        if not self._pending_camera:
            return
        facing = self._pending_camera
        scan = self._pending_camera_scan
        self._pending_camera = ""
        self._pending_camera_scan = False
        self._pending_camera_timer.stop()
        # 给 PairServer 一点时间把 info.idle 落稳，再发相机指令
        QTimer.singleShot(250, lambda: self.start_phone_camera(facing, scan=scan))

    def _on_pending_camera_timeout(self) -> None:
        if not self._pending_camera:
            return
        self._pending_camera = ""
        self._pending_camera_scan = False
        self.toast("手机没有重新连上，点「连接设备」扫码后再试相机", "err")

    def open_phone_camera_page(self) -> None:
        """电脑端「接续相机」：让已经打开的手机 App 直接切到相机页。

        这条路不再让手机后台推流，镜头和拍照都由手机 App 自己接管；
        手机 App 没打开时手机端会明确回一条提示，不会假装成功。
        """
        if not self.server.is_connected():
            self.toast("手机端 App 没连上，先在「连接手机」里扫码连一次", "err")
            return
        # 如果电脑这边正在看手机相机，先收掉推流，等手机释放摄像头再切页面
        if self._camera_on or self._camera_busy:
            self.stop_phone_camera()
            self._camera_busy = False
            QTimer.singleShot(1600, self._request_phone_camera_page)
            return
        self._request_phone_camera_page()

    def _request_phone_camera_page(self) -> None:
        def run():
            return self.server.request("phone", 8.0, act="camera-page")

        def ok(msg) -> None:
            if msg.get("ok"):
                self.toast("已在手机打开相机", "ok")
                self.log("已让手机切到相机页")
                return
            self.toast(
                str(msg.get("msg") or "手机 App 没打开，先在手机上打开 MirrorDeck"),
                "err",
            )
            self.log(f"打开手机相机页失败：{msg.get('msg') or msg}")

        def err(message: str) -> None:
            self.toast(f"手机没响应：{message}", "err")
            self.log(f"打开手机相机页失败：{message}")

        self.bridge.call(run, ok, err)

    def start_phone_camera(self, facing: str = "back", scan: bool = False) -> None:
        """让手机在后台上开摄像头，画面走同一条连接送到这台电脑。

        scan=True 时窗口变成文档扫描取景：多一个「拍下文档」按钮，电脑端自动
        裁边、透视拉平、增强后保存到照片保存目录。
        """
        if self._camera_busy:
            return
        if not self.server.is_connected():
            self.toast("手机端 App 没连上，先在「连接手机」里扫码连一次", "err")
            return
        facing = "front" if facing == "front" else "back"
        if not getattr(self.server.info, "idle", False):
            # 正在投屏：相机会推不了，直接停掉投屏让后台待命接回来，
            # 用户点在「接续相机」上时想要的就是相机画面，不该再让他手动断一次。
            self._pending_camera = facing
            self._pending_camera_scan = bool(scan)
            self.toast("已停止投屏，正在切换到手机相机…")
            self.disconnect_device(silent=True)
            self._pending_camera_timer.start(12000)
            return
        self._camera_busy = True
        self.camera_window.set_scan_mode(scan)
        self.camera_window.set_status(
            "正在启动手机相机…", "手机若停在相机页会自动退出，改由后台采集"
        )
        self.camera_window.show()
        self.camera_window.raise_()
        self.camera_window.activateWindow()

        def run():
            return self.server.request("phone", 10.0, act="camera", on=True, facing=facing)

        def ok(msg) -> None:
            self._camera_busy = False
            if msg.get("ok"):
                self.camera_window.set_status("相机已启动，等待画面…")
                self.log(f"手机相机已启动（{facing}）")
                return
            need = msg.get("need")
            hint = "手机已弹出相机授权，点「允许」后再点一次" if need == "camera" else ""
            self.camera_window.set_status(
                str(msg.get("msg") or "手机没有打开相机"), hint, error=True
            )
            self.log(f"手机相机启动失败：{msg.get('msg') or msg}")

        def err(message: str) -> None:
            self._camera_busy = False
            self.camera_window.set_status(f"手机没响应：{message}", "", error=True)
            self.log(f"手机相机启动失败：{message}")

        self.bridge.call(run, ok, err)

    def switch_phone_camera(self) -> None:
        if not self.server.is_connected():
            self.toast("手机端 App 没连上", "err")
            return
        if not getattr(self.server.info, "idle", False):
            self.toast("正在投屏，先断开投屏再用手机相机", "warn")
            return
        facing = "front" if self.camera_window._facing == "back" else "back"
        self.camera_window.set_status(
            f"正在切到{'前置' if facing == 'front' else '后置'}摄像头…"
        )

        def run():
            return self.server.request("phone", 10.0, act="camera", on=True, facing=facing)

        def ok(msg) -> None:
            if not msg.get("ok"):
                msg_text = str(msg.get("msg") or "切换失败")
                self.camera_window.set_status(msg_text, "", error=True)
                return
            self.log(f"手机相机切到{'前置' if facing == 'front' else '后置'}")

        self.bridge.call(run, ok, lambda m: self.camera_window.set_status(
            f"切换失败：{m}", "", error=True
        ))

    def stop_phone_camera(self) -> None:
        """用户点停止或关窗口：先通知手机收相机，再停本地解码。"""
        self.cam_decoder.stop()
        self.camera_window.finish()
        self.camera_window.set_scan_mode(False)
        if not self.server.is_connected():
            return

        def run():
            return self.server.request("phone", 6.0, act="camera", on=False)

        self.bridge.call(run, lambda _m: None, lambda _m: None)
        self.log("手机相机已停止")

    def _on_camera_capture(self, img) -> None:
        """扫描窗口按下快门：电脑端裁边/拉平/增强，保存到照片保存目录。"""
        dest = Path(CFG.transfer_dir or default_transfer_dir())
        name = time.strftime("scan-%Y%m%d-%H%M%S.jpg")
        target = dest / name
        self.camera_window.set_status("正在生成扫描件…", "自动裁边 · 拉平 · 增强")

        def work():
            return save_scanned(img, target)

        def done(result) -> None:
            path, size = result
            self.camera_window.capture_done(
                f"扫描件已保存：{path.name}", f"{path} · {size[0]}×{size[1]}"
            )
            self.toast(f"扫描件已保存到 {path}", "ok")
            self.log(f"扫描文档已保存：{path} · {size[0]}×{size[1]}")

        def fail(message: str) -> None:
            self.camera_window.capture_done("扫描保存失败", message)
            self.toast(f"扫描保存失败：{message}", "err")

        self.bridge.call(work, done, fail)

    def _on_camera_state(self, msg: dict) -> None:
        state = str(msg.get("state", ""))
        if state in ("on", "switch"):
            w = int(msg.get("w", 0) or 0)
            h = int(msg.get("h", 0) or 0)
            rot = int(msg.get("rot", 0) or 0)
            facing = str(msg.get("facing", "back"))
            same = (
                self.cam_decoder.running()
                and getattr(self.cam_decoder, "_w", 0) == w
                and getattr(self.cam_decoder, "_h", 0) == h
            )
            if not same:
                self.cam_decoder.start(w, h, "h264", 30)
            self._camera_on = True
            self.camera_window.begin(w, h, rot, facing)
            self.log(f"手机相机画面已接入：{w}×{h} · 旋转 {rot}° · {facing}")
        elif state == "error":
            self._camera_on = False
            self.cam_decoder.stop()
            self.camera_window.set_status(
                str(msg.get("msg") or "手机相机启动失败"),
                "授权后回电脑再点一次「手机作为摄像头」",
                error=True,
            )
            self.log(f"手机相机出错：{msg.get('msg')}")
        elif state == "off":
            if self._camera_on:
                self.log("手机相机已断开")
            self._camera_on = False
            self.cam_decoder.stop()
            self.camera_window.finish()

    def _on_camera_decode_error(self, message: str) -> None:
        self.camera_window.set_status(message, "解码器没起来，请看日志", error=True)
        self.log(f"相机解码失败：{message}")

    def _on_companion_lost(self) -> None:
        self._reset_phone_audio()
        self._pending_frames.clear()
        self._awaiting_stream_start = False
        if self.engine != "companion":
            return
        self._health_timer.stop()
        self._stall_since = 0.0
        self._stall_pokes = 0
        self._stall_dead = False
        self._beat_lost = False
        self._notice("")
        self.prefs_page.hd_panel.set_measured(0, False)
        # 新手机已经接上时，旧连接晚到的断开信号不能把新会话拆掉
        if self.server.is_connected():
            return
        self._set_tray_status("未连接")
        self._frame_timer.stop()
        had_frame = self._frames_this_session > 0
        lived = time.time() - (self._connected_at or time.time())
        self._await_first_frame = 0.0
        self._frames_this_session = 0
        # 改完画质就掉线：立刻退回上一套能用的参数，别等 9 秒
        self._hd_guard.stop()
        dead_rollback = self._hd_pending
        if dead_rollback:
            self._hd_rollback(dead=True)
        elif not had_frame and lived < 10:
            # 连上就没画面（多半是编码器 configure 都没过）：把配置降回出厂档，
            # 下次连的时候不会再撞同一堵墙
            from ..settings import HDConfig as _HD

            safe = _HD(
                resolution=SAFE_HD["resolution"],
                fps=SAFE_HD["fps"],
                bitrate_mbps=SAFE_HD["bitrate_mbps"],
                codec=SAFE_HD["codec"],
            )
            if CFG.hd != safe:
                heavy = replace(CFG.hd)
                CFG.hd = safe
                CFG.save()
                self.prefs_page.hd_panel.sync_from_cfg()
                self.prefs_page.hd_panel.show_notes(
                    [
                        f"{heavy.fps}fps·{heavy.bitrate_mbps}Mbps 连上就没画面，"
                        "已降回 1080p·30fps·16Mbps"
                    ]
                )
                self.cast_page.refresh()
                self.log(
                    f"无画面会话，画质降回出厂档：{heavy.to_dict()} → {safe.to_dict()}"
                )
        self.decoder.stop()
        self.audio.stop()
        self._reset_connection()
        # 短命会话 + 一帧都没有 = 手机端压根没起来，界面上必须说清楚是怎么回事
        if not had_frame and lived < 8 and not dead_rollback:
            reason = getattr(self.server, "_last_reason", "") or "手机端主动关闭了连接"
            self.log(f"连接失败：{reason}（会话仅存活 {lived:.1f}s，未收到任何画面）")
            self.toast(f"手机刚连上就断开了：{reason}。请看手机上的提示，或点「复制日志」发我", "err")
        elif had_frame:
            self.log("手机已断开")
        # 投屏时主窗口藏起来了；断开后把主界面放回来，别让用户以为电脑端退了。
        if not self.isVisible():
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _bump_badge(self, key: str) -> None:
        self._badges[key] = self._badges.get(key, 0) + 1
        btn = self.nav_buttons.get(key)
        if btn is not None and hasattr(btn, "set_badge"):
            btn.set_badge(self._badges[key])

    def _on_companion_message(self, msg: dict) -> None:
        kind = msg.get("t")
        if kind == "reconnect":
            # 手机网络恢复后发来的重连信令：会话还在，不重新申请录屏。
            self.log("手机端已恢复连接，复用当前镜像会话")
            return
        if kind == "notif":
            self.cast_page.on_notification(msg)
            self._toast_notification(msg)
            return
        if kind == "notif-removed":
            self.cast_page.remove_notification(str(msg.get("key") or ""))
            return
        if kind == "notif-list":
            for item in msg.get("items") or []:
                if isinstance(item, dict):
                    self.cast_page.on_notification(dict(item, t="notif"))
                    self._toast_notification(dict(item, t="notif"), backfill=True)
            return
        if kind == "sms-new":
            if CFG.perm("sms"):
                self.sms_page.on_new_sms(msg)
                if self.stack.currentWidget() is not self.sms_page:
                    self._bump_badge("sms")
            return
        if kind == "photo-new":
            if CFG.perm("gallery"):
                self.photos_page.on_new_photo(msg)
                if self.stack.currentWidget() is not self.photos_page:
                    self._bump_badge("photos")
            return
        if kind == "control-hint":
            # 手机端没开无障碍：电脑上直接说清楚，别让人对着画面乱点。
            # 手指每碰一下手机会发一条，这里去重，避免托盘气泡把主线程 COM 打崩。
            now = time.monotonic()
            if now - self._last_control_hint < 8.0:
                return
            self._last_control_hint = now
            self.toast("手机没开「反向控制」：到手机系统设置 → 无障碍 → MirrorDeck，打开后立即生效", "warn")
            self.log("反向控制不可用：手机端未开启无障碍服务")
            return
        if kind == "clip":
            text = str(msg.get("text", ""))
            if text and CFG.perm("clipboard"):
                self._last_clip = text
                # 不在这里直接碰系统剪贴板：这条消息可能刚好落在 OLE 回调里，
                # 延后到事件循环稳定后再写，避免 RPC_E_CANTCALLOUT_ININPUTSYNCCALL 闪退。
                QTimer.singleShot(150, lambda t=text: self._apply_phone_clip(t))
                self.log("剪贴板已从手机同步")
        elif kind == "audio_cfg":
            # 新版手机发来 PCM 声明：电脑端切到参考项目那套 10ms 包 + 抖动缓冲。
            # 旧版手机不发这条，仍按 AAC/ffplay 处理。
            if self.engine != "companion":
                return
            codec = str(msg.get("codec") or "aac")
            rate = int(msg.get("rate") or 48000)
            channels = int(msg.get("ch") or 2)
            self.audio.set_format(codec, rate, channels)
            logbook.write("audio", f"手机音频格式：{codec} {rate}Hz {channels}ch")
        elif kind == "start":
            # 手机端重新起了编码器（改了清晰度、或服务被重建）
            width = int(msg.get("w") or msg.get("width") or 0)
            height = int(msg.get("h") or msg.get("height") or 0)
            codec = str(msg.get("codec") or "h264")
            if self.engine != "companion":
                return
            self._awaiting_stream_start = False
            if width and height:
                # _native_size 保留手机屏幕原生尺寸，别被缩放后的编码尺寸覆盖，
                # 否则下一次按“原生”算出来的目标会越缩越小。
                same_size = (width, height) == (
                    getattr(self.decoder, "_w", 0),
                    getattr(self.decoder, "_h", 0),
                )
                same_codec = codec == (getattr(self.decoder, "_codec", "h264") or "h264")
                if same_size and same_codec and self.decoder.running():
                    # 尺寸和编码都没变就别重启解码器，重启会白掉一两秒
                    self._flush_pending_frames()
                    return
                self.decoder.reset_restarts()
                self.decoder.start(width, height, codec, CFG.hd.fps)
                self._flush_pending_frames()
                if self.float_view is not None and self.float_view.isVisible():
                    # 转屏后窗口按新的宽高比重新摆一下，不然横屏画面挤在竖窗口里
                    self.float_view.reset_auto_size()
                    self.float_view.fit_to_video(width, height)
                self._await_first_frame = time.time()
                self._frame_timer.start()
                self.log(f"手机重新开始推流：{width}×{height} · {codec}")
        elif kind == "media":
            self._on_media_state(msg)
        elif kind == "bye":
            self.log("手机会话已被手机端关闭")
        elif kind == "info":
            text = str(msg.get("text", ""))[:200]
            level = str(msg.get("level", ""))
            if level == "error":
                self.log(f"手机端报错：{text}")
                self.toast(f"手机端：{text}", "err")
                logbook.write("phone", text)
            elif level == "warn":
                self.log(f"手机端提示：{text}")
                self.toast(text, "warn")
            else:
                self.log(text)

    def _on_video_frame(self, data: bytes) -> None:
        """手机端 "start" 之前的帧先压住：等解码器按最终尺寸起来再按顺序喂。"""
        if self._awaiting_stream_start:
            if len(self._pending_frames) < 120:
                self._pending_frames.append(data)
            return
        if self.decoder.running():
            self.decoder.feed(data)
            return
        if self.engine == "companion" and len(self._pending_frames) < 120:
            self._pending_frames.append(data)

    def _flush_pending_frames(self) -> None:
        if not self._pending_frames:
            return
        frames = self._pending_frames
        self._pending_frames = []
        for data in frames:
            self.decoder.feed(data)

    def _watch_scroll(self, image) -> None:
        """没有 MediaSession 的短视频 App：靠整屏上滑动作判断换视频。"""
        if self.engine != "companion" or not CFG.perm("audio") or not self.audio.running():
            return
        # PCM 路径的延迟已经被抖动缓冲压到 40–200ms，不再靠画面猜翻页；
        # 这套检测只留给旧版 AAC 手机。
        if self.audio.codec() == "pcm":
            return
        if self._scroll_watch.feed(image):
            self.audio.sync(320)
            logbook.write("audio", "检测到翻页滑动，已清空上一段音频")

    def _on_frame(self) -> None:
        self._frames_this_session += 1
        # 帧真的画出来了就等于画面是通的：卡顿提示立刻撤掉。
        # 只看健康检查的计时器不够——那边一断线就提前 return，提示会一直挂在画面上。
        if self._stall_since or self._stall_pokes or self._stall_dead or self._beat_lost:
            self._stall_since = 0.0
            self._stall_pokes = 0
            self._stall_last_poke = 0.0
            self._stall_dead = False
            self._beat_lost = False
            self._notice("")
        if self._hd_pending:
            # 新参数真的出画面了，记成"可用参数"，以后再出错就往这里退
            self._hd_pending = False
            self._hd_guard.stop()
            self._hd_good = replace(CFG.hd)
        if self._await_first_frame:
            self._await_first_frame = 0.0
            self._frame_timer.stop()
            self.log("画面已出")
            self.cast_page.poke_overlay()

    # -------------------------------------------------------- 独立画面窗口
    def _ensure_float(self) -> FloatView:
        if self.float_view is None:
            self.float_view = FloatView(self)
            self.float_view.hidden_by_user.connect(self._on_float_hidden)
        return self.float_view

    def show_float_view(self, auto: bool = False) -> None:
        """单独弹一个只有手机画面的窗口。auto=True 表示连接成功后自动弹。"""
        if self.engine != "companion":
            if not auto:
                self.toast("USB 通道本身就是独立窗口；独立画面窗口用于扫码/无线投屏", "warn")
            return
        fv = self._ensure_float()
        fv.set_fill(CFG.cinema.float_fill, CFG.cinema.subtitle_safe)
        if auto:
            fv.show_for_session()
        else:
            fv.show()
            fv.raise_()
            fv.activateWindow()
        w = int(getattr(self.decoder, "_w", 0) or 0)
        h = int(getattr(self.decoder, "_h", 0) or 0)
        if w and h:
            fv.fit_to_video(w, h)

    def hide_float_view(self) -> None:
        fv = self.float_view
        if fv is None:
            return
        if fv.isFullScreen():
            fv.showNormal()
        fv.hide()

    def toggle_float_view(self) -> None:
        fv = self.float_view
        if fv is not None and fv.isVisible():
            self.hide_float_view()
        else:
            self.show_float_view()

    def _feed_float(self, image) -> None:
        fv = self.float_view
        if fv is not None and fv.isVisible():
            fv.set_frame(image)

    def _on_float_hidden(self) -> None:
        self.log("画面窗口已收起，主界面继续投屏")

    def _apply_phone_clip(self, text: str) -> None:
        if not text or text == self._last_clip:
            return
        self._last_clip = text
        try:
            if winclip.available() and winclip.set_text(text):
                return
            QGuiApplication.clipboard().setText(text)
        except Exception:
            pass

    def _on_pc_clipboard(self) -> None:
        if self.engine != "companion" or not CFG.perm("clipboard"):
            return
        # 只登记“有变化”，真正读剪贴板放到 120ms 后，避开 OLE 输入同步回调。
        self._clip_timer.start()

    def _push_pc_clipboard(self) -> None:
        if self.engine != "companion" or not CFG.perm("clipboard"):
            return
        try:
            if winclip.available():
                text = winclip.get_text()
            else:
                text = QGuiApplication.clipboard().text()
        except Exception:
            return
        if not text or text == self._last_clip:
            return
        self._last_clip = text
        self.server.send_clipboard(text)
        self.log("剪贴板已同步到手机")

    def send_key(self, key: str) -> None:
        if self.engine == "companion":
            self.server.send_key(key)

    def _on_companion_stats(self, frames: int, kbps: int) -> None:
        if self.engine == "companion":
            self.cast_page.set_stats(fps=float(frames), bitrate=kbps)
            # 画质卡片里那句「为什么到不了 60」就看这个数
            self.prefs_page.hd_panel.set_measured(float(frames), True)

    def send_touch(self, action: str, x: float, y: float) -> None:
        if self.engine == "companion":
            self.server.send_touch(action, x, y)

    # ============================================================ 功能
    def open_hd_panel(self) -> None:
        """画质设置不再是弹窗：直接落到设置页的画质卡片。"""
        self.set_page("prefs")
        self.prefs_page.focus_quality()

    def on_hd_changed(self, new) -> None:
        """画质卡片改动：先收窄到达标区间，再落盘、下发，并盯 9 秒确认真的能出画面。"""
        channel = "adb" if self.engine == "adb" else "companion"
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.apply_channel_limits(channel)
        safe, notes = self._clamp_hd(new, channel, self._native_size)
        CFG.hd = safe
        CFG.save()
        self.cast_page.refresh()
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.sync_from_cfg()
            self.prefs_page.hd_panel.show_notes(notes)
            self.prefs_page.hd_panel.flash_saved(
                "已保存 · 正在下发到手机" if self.engine == "companion" else "已保存"
            )
        for n in notes:
            self.log(f"画质已收窄：{n}")
        if not hasattr(self, "_hd_timer"):
            self._hd_timer = QTimer(self)
            self._hd_timer.setSingleShot(True)
            self._hd_timer.timeout.connect(self._apply_hd)
        self._hd_timer.start(650)

    def _apply_hd(self) -> None:
        if self.engine == "adb" and self.serial:
            serial = self.serial
            kind = "wifi" if ":" in serial else "usb"
            self.toast("画质已保存，正在按新参数重连…", "warn")
            self.disconnect_device(silent=True)
            QTimer.singleShot(300, lambda: self.connect_serial(serial, kind))
        elif self.engine == "companion":
            self.server.send_config(CFG.hd.to_dict())
            self.toast("画质已保存并下发到手机", "ok")
            # 盯着：9 秒内出不来画面就自动退回上一套能用的参数
            self._hd_pending = True
            self._hd_guard.start(9000)
        else:
            self.toast("画质已保存", "ok")

    def _hd_rollback(self, dead: bool = False) -> None:
        """新参数把链路顶死了：退回最近一次真的出过画面的配置。"""
        if not self._hd_pending:
            return
        self._hd_pending = False
        good = replace(self._hd_good)
        if good == CFG.hd:
            return
        CFG.hd = good
        CFG.save()
        if getattr(self, "prefs_page", None) is not None and hasattr(self.prefs_page, "hd_panel"):
            self.prefs_page.hd_panel.sync_from_cfg()
            self.prefs_page.hd_panel.show_notes(
                ["这套参数没跑起来，已自动降回上一档能用的画质"]
            )
        self.cast_page.refresh()
        desc = f"{good.fps}fps · {good.bitrate_mbps} Mbps · {good.codec.upper()}"
        self.log(f"画质自动回退：{desc}")
        if self.engine == "companion" and self.server.is_connected() and not dead:
            self.server.send_config(CFG.hd.to_dict())
            self.toast(f"这套画质手机扛不住，已自动降回 {desc}", "warn")
        else:
            self.toast(f"参数过重把连接搞断了，画质已降回 {desc}，在手机上重新连一次即可", "err")

    def toggle_audio(self) -> None:
        on = not CFG.perm("audio")
        self.set_permission("audio", on)

    def set_audio_permission(self, on: bool) -> None:
        if on:
            local = getattr(self.cast_page, "row_play_phone", None)
            if local is not None and local.switch.isChecked():
                self._set_audio_switch(local, False)
                if self.server.is_connected():
                    self.server.set_phone_audio_local(False)
        self.set_permission("audio", on)

    def set_volume(self, value: int) -> None:
        CFG.audio_volume = int(value)
        self.cast_page.vol_value.setText(f"{value}%")
        self.cast_page.overlay.sync_volume(int(value))
        if not hasattr(self, "_vol_timer"):
            self._vol_timer = QTimer(self)
            self._vol_timer.setSingleShot(True)
            self._vol_timer.setInterval(420)
            self._vol_timer.timeout.connect(self._apply_volume)
        self._vol_timer.start()

    def _apply_volume(self) -> None:
        CFG.save()
        if not CFG.cinema.audio_independent:
            # 独立音量关闭时，电脑端按 100% 播放，音量完全交给系统混音器
            self.audio.set_volume(1.0)
            return
        self.audio.set_volume(CFG.audio_volume / 100.0)

    # ------------------------------------------------------------ 追剧模式
    def open_cinema_panel(self) -> None:
        """追剧优化已并入设置页，这里只负责跳转并定位。"""
        self.set_page("prefs")
        self.prefs_page.focus_cinema()

    def apply_cinema(self, changed: bool = False) -> None:
        """把观影开关落到画布、解码器、音频与手机端。"""
        c = CFG.cinema
        self.cast_page.canvas.set_fill(c.fill_mode, c.subtitle_safe)
        self.picture.sync_look()
        if self.float_view is not None:
            self.float_view.set_fill(c.float_fill, c.subtitle_safe)
        self.decoder.set_cinema(c)
        self.cast_page.refresh()
        if self.engine == "companion":
            self.audio.set_volume(1.0 if not c.audio_independent else CFG.audio_volume / 100.0)
            self.server.send_cinema(c.to_dict())
        self._apply_keep_awake()
        if changed:
            extra = []
            if c.color_boost:
                extra.append("色彩增强")
            if c.hdr:
                extra.append("HDR")
            if c.vfr:
                extra.append("VFR")
            tail = (" · " + "、".join(extra)) if extra else ""
            self.log(
                f"追剧设置：{FILL_LABELS.get(c.fill_mode, c.fill_mode)}"
                f" · 降噪 {DENOISE_LABELS.get(c.denoise, c.denoise)}{tail}"
            )

    def _apply_keep_awake(self) -> None:
        want = bool(CFG.cinema.keep_awake and (self.engine or self._cinema_mode))
        self._awake.set(want)

    def toggle_cinema_mode(self) -> None:
        if self._cinema_mode:
            self.exit_cinema()
        else:
            self.enter_cinema()

    def enter_cinema(self) -> None:
        if not self.engine:
            self.toast("先连接手机再进入观影模式", "warn")
            return
        self._cinema_mode = True
        self._focus_before_cinema = self._focus
        self.picture.sync_look()
        self.picture.open_for()
        self.picture.enter_cinema()
        # 画面窗没起来时别把主界面也藏了，否则进程还在、用户却什么都看不到。
        QTimer.singleShot(700, self._verify_picture_visible)
        self.hide()
        self._apply_keep_awake()

    def _verify_picture_visible(self) -> None:
        if self._cinema_mode and not self.picture.isVisible():
            self._cinema_mode = False
            self.showNormal()
            self.raise_()
            self.activateWindow()
            self.toast("画面窗口没起来，已回到主界面", "warn")

    def exit_cinema(self) -> None:
        if not self._cinema_mode:
            self.picture.exit_cinema()
            return
        self._cinema_mode = False
        self.picture.exit_cinema()
        self.show()
        self._apply_keep_awake()

    def toggle_clean_ui(self) -> None:
        on = not self.cast_page._clean_ui
        self.cast_page.set_clean_ui(on)
        self.toast("悬浮控件已隐藏，动一下鼠标即可恢复" if on else "悬浮控件已恢复", "ok")

    # ------------------------------------------------------- 手机端媒体控制
    def cinema_play_pause(self) -> None:
        self._media_cmd("play_pause")

    def cinema_skip(self, seconds: int) -> None:
        self._media_cmd("skip", sec=int(seconds))

    def cinema_seek(self, permille: int) -> None:
        self._media_cmd("seek", ratio=max(0, min(1000, int(permille))) / 1000.0)

    def media_next(self) -> None:
        self._media_cmd("next")

    def media_prev(self) -> None:
        self._media_cmd("prev")

    def phone_volume_set(self, level: int) -> None:
        """播放器里的音量条：ADB 直接改手机媒体音量，扫码走手机 App。"""
        level = max(0, min(100, int(level)))
        if self.engine == "companion":
            payload = {"t": "media_cmd", "act": "volume", "level": level}
            self.server.send_json(payload)
            return
        if self.engine != "adb" or not self.serial:
            return
        serial = self.serial
        cmd = (
            "am broadcast -a com.yingchuang.cast.MEDIA -n com.yingchuang.cast/.MediaCmdReceiver"
            f" --es act volume --ei level {level}"
        )
        self.bridge.call(lambda: self.adb.shell(serial, cmd, timeout=8), lambda _o: None, lambda _m: None)

    def toggle_phone_mute(self) -> None:
        if self.engine == "companion":
            self.server.send_json({"t": "media_cmd", "act": "mute_toggle"})
            return
        self.mute_phone()

    def phone_volume(self, delta: int) -> None:
        """ADB 通道下直接调手机媒体音量（电脑端的音量条这时是灰的）。"""
        if self.engine != "adb" or not self.serial:
            return
        act = "volume_up" if delta > 0 else "volume_down"
        serial = self.serial
        cmd = (
            f"am broadcast -a com.yingchuang.cast.MEDIA -n com.yingchuang.cast/.MediaCmdReceiver --es act {act}"
        )
        self.bridge.call(
            lambda: self.adb.shell(serial, cmd, timeout=8),
            lambda _o: None,
            lambda _m: None,
        )

    def mute_phone(self) -> None:
        if self.engine != "adb" or not self.serial:
            return
        serial = self.serial
        cmd = (
            "am broadcast -a com.yingchuang.cast.MEDIA -n com.yingchuang.cast/.MediaCmdReceiver --es act mute"
        )
        self.bridge.call(
            lambda: self.adb.shell(serial, cmd, timeout=8),
            lambda _o: self.toast("手机已静音", "ok"),
            lambda _m: None,
        )

    def _media_cmd(self, act: str, **extra) -> None:
        if not self.engine:
            self.toast("先连接手机再控制播放", "warn")
            return
        if self.engine == "companion":
            payload = {"t": "media_cmd", "act": act}
            payload.update(extra)
            self.server.send_json(payload)
            return
        pb = self.playback
        if pb is None:
            self.toast("先连接手机再控制播放", "warn")
            return
        sec = int(extra.get("sec") or 0)
        ratio = float(extra.get("ratio") or 0.0)

        def done(ok) -> None:
            if not ok:
                self.toast("这台手机没装 MirrorDeck App，跳转要装了才能用；播放/暂停不受影响", "warn")
            elif act in ("skip", "seek"):
                self._media_tick()

        self.bridge.call(lambda: pb.command(act, sec=sec, ratio=ratio), done, lambda _m: done(False))

    def _media_tick(self) -> None:
        """ADB 通道：定时读一次 dumpsys，把播放状态喂给媒体卡。"""
        pb = self.playback
        if self.engine != "adb" or pb is None or self._media_busy:
            return
        self._media_busy = True

        def done(res) -> None:
            self._media_busy = False
            if self.engine != "adb":
                return
            if res is None:
                self.cast_page.update_media(False, 0, 0, False)
                return
            self.cast_page.update_media(
                bool(res["playing"]),
                int(res["pos"]),
                int(res["dur"]),
                True,
                res.get("title") or "",
                res.get("artist") or "",
                res.get("app") or "",
                int(res.get("volume", -1)),
                bool(res.get("muted")),
            )

        def fail(_m: str) -> None:
            self._media_busy = False

        self.bridge.call(pb.snapshot, done, fail)

    def _on_media_state(self, msg: dict) -> None:
        playing = bool(msg.get("playing"))
        pos = int(msg.get("pos") or 0)
        dur = int(msg.get("dur") or 0)
        ok = bool(msg.get("ok", True))
        available = ok
        title = str(msg.get("title") or "")
        artist = str(msg.get("artist") or "")
        app = str(msg.get("app") or "")
        self.cast_page.update_media(
            playing,
            pos,
            dur,
            available,
            title,
            artist,
            app,
            int(msg.get("volume", -1)),
            bool(msg.get("muted")),
        )
        if available:
            # 短视频上下滑时画面立刻切走，但音频还排在 ffplay 的队列里。
            # 标题/时长变了，或进度突然回到开头，就认为换了一条视频，
            # 把旧声音整段丢掉，只留新视频的音频。
            sig = (app, title, artist, dur)
            prev_sig = self._media_sig
            prev_pos = self._media_pos
            changed = prev_sig is not None and sig != prev_sig
            rewound = prev_pos > 2500 and pos + 1200 < prev_pos
            if changed or rewound:
                self.audio.flush()
            self._media_sig = sig
            self._media_pos = pos
        else:
            self._media_sig = None
            self._media_pos = 0
        if available and not self._media_ready:
            self._media_ready = True
            self.log(f"已接管手机视频控制（{dur // 1000}s）：空格暂停，←→ 快退快进")
        elif not available and not self._media_hinted and self.engine == "companion":
            self._media_hinted = True
            self.log("没读到手机上的播放进度：在手机 App 里开启「通知使用权」后，这里才会显示当前进度")

    def toggle_watermark(self) -> None:
        CFG.watermark.enabled = not CFG.watermark.enabled
        CFG.save()
        self.refresh_permission_ui()
        self.toast("水印已" + ("开启" if CFG.watermark.enabled else "关闭"), "ok")

    # ------------------------------------------------------ 声音回传 / 路由
    def _set_audio_switch(self, row, on: bool) -> None:
        sw = getattr(row, "switch", None)
        if sw is None:
            return
        sw.blockSignals(True)
        sw.setChecked(bool(on))
        sw.blockSignals(False)

    def _phone_has(self, cap: str) -> bool:
        caps = getattr(getattr(self.server, "info", None), "caps", "") or ""
        return cap in [c.strip() for c in caps.split(",")]

    def set_phone_speaker(self, on: bool) -> None:
        """「手机作为扬声器」：把电脑系统声音实时送到手机扬声器。"""
        row = getattr(self.cast_page, "row_speaker", None)
        if on:
            if not self.server.is_connected():
                self._set_audio_switch(row, False)
                self.toast("先连接手机，再打开「手机作为扬声器」", "warn")
                return
            if not self._phone_has("pc-audio"):
                self._set_audio_switch(row, False)
                self.toast("手机端版本过旧，装这一版配套 APK 后才能把电脑声音送到手机", "warn")
                return
            # 「在手机上播放」和电脑声音回传是两条相反的音频路由，不能同时开
            local = getattr(self.cast_page, "row_play_phone", None)
            if local is not None and local.switch.isChecked():
                self._set_audio_switch(local, False)
                self.server.set_phone_audio_local(False)
            # 手机当扬声器时，手机自己那一路声音不该再回传到电脑，
            # 否则电脑采集到的系统声里会混进手机声音，再从手机放出来绕一圈。
            if CFG.perm("audio"):
                self.set_permission("audio", False)
            self.server.send_json({"t": "pc-audio", "on": True})
            self.pc_audio.set_callback(lambda pcm: self.server.send_pc_audio(pcm))
            if self.pc_audio.start():
                self.log("手机作为扬声器：已开始采集电脑声音")
                self.toast("电脑声音已送到手机", "ok")
            else:
                self._set_audio_switch(row, False)
                self.server.send_json({"t": "pc-audio", "on": False})
        else:
            self.pc_audio.stop()
            if self.server.is_connected():
                self.server.send_json({"t": "pc-audio", "on": False})
            self.log("手机作为扬声器：已停止")

    def set_phone_audio_local(self, on: bool) -> None:
        """「在手机上播放」：投屏时手机自己的声音留在手机，不送到电脑。"""
        row = getattr(self.cast_page, "row_play_phone", None)
        if on:
            if not self.server.is_connected():
                self._set_audio_switch(row, False)
                self.toast("先连接手机，再打开「在手机上播放」", "warn")
                return
            if not self._phone_has("phone-audio"):
                self._set_audio_switch(row, False)
                self.toast("手机端版本过旧，装这一版配套 APK 后才能切换手机声音", "warn")
                return
            speaker = getattr(self.cast_page, "row_speaker", None)
            if speaker is not None and speaker.switch.isChecked():
                self.set_phone_speaker(False)
                self._set_audio_switch(speaker, False)
            self.server.set_phone_audio_local(True)
            # 手机声音留在手机时，电脑这一路就没必要再放着同一份声音
            if CFG.perm("audio"):
                self.set_permission("audio", False)
            self.log("在手机上播放：手机声音留在手机扬声器")
            self.toast("手机声音改在手机上播放", "ok")
        else:
            if self.server.is_connected():
                self.server.set_phone_audio_local(False)
            self.log("在手机上播放：已关闭，手机声音回到电脑")

    def _on_pc_audio_failed(self, msg: str) -> None:
        self.pc_audio.stop()
        self._set_audio_switch(getattr(self.cast_page, "row_speaker", None), False)
        if self.server.is_connected():
            self.server.send_json({"t": "pc-audio", "on": False})
        self.log(f"手机作为扬声器失败：{msg}")
        self.toast(msg, "err")

    def _on_pc_audio_send_failed(self) -> None:
        self.pc_audio.stop()
        self._set_audio_switch(getattr(self.cast_page, "row_speaker", None), False)
        self.log("手机作为扬声器：发送链路已断开")
        self.toast("电脑声音送不到手机了，连接可能已断开", "err")

    def _reset_phone_audio(self) -> None:
        self.pc_audio.stop()
        self._set_audio_switch(getattr(self.cast_page, "row_speaker", None), False)
        self._set_audio_switch(getattr(self.cast_page, "row_play_phone", None), False)

    def set_permission(self, key: str, on: bool) -> None:
        CFG.set_perm(key, on)
        self.cast_page.refresh()
        self.prefs_page.refresh()
        if key == "audio":
            if self.engine == "companion":
                if on:
                    self.audio.start(CFG.audio_volume / 100.0)
                else:
                    self.audio.stop()
            elif self.engine == "adb":
                self.toast("音频开关将在重新连接后生效（正在重连）", "warn")
                self._restart_current()
        if key in ("control", "clipboard") and self.engine == "adb":
            self.toast("该权限将在重新连接后生效（正在重连）", "warn")
            self._restart_current()
        if key == "sms":
            self.sms_page.reload()
        if key == "gallery":
            self.photos_page.reload()

    def _restart_current(self) -> None:
        if self.engine != "adb":
            return
        serial, kind = self.serial, "wifi" if ":" in self.serial else "usb"
        self.disconnect_device(silent=True)
        QTimer.singleShot(300, lambda: self.connect_serial(serial, kind))

    def refresh_permission_ui(self) -> None:
        page = getattr(self, "cast_page", None)
        if page is not None:
            page._sync_buttons()
        prefs = getattr(self, "prefs_page", None)
        if prefs is not None:
            prefs.refresh()

    # ------------------------------------------------------------ 快照/录制
    def _grab_canvas_image(self):
        canvas = self.picture.canvas
        if self.embedder.hwnd:
            screen = self.screen() or QGuiApplication.primaryScreen()
            gp = canvas.mapToGlobal(canvas.rect().topLeft())
            pm = screen.grabWindow(0, gp.x(), gp.y(), canvas.width(), canvas.height())
            if not pm.isNull():
                return pm.toImage()
        return canvas.grab().toImage()

    def snapshot(self) -> None:
        if not self.engine:
            self.toast("先连接设备再截图", "warn")
            return
        img = self._grab_canvas_image()
        wm = CFG.watermark.to_dict() if CFG.watermark.burn else {"enabled": False}
        path = save_snapshot(img, wm)
        self.toast(f"快照已保存：{path.name}", "ok")

    def toggle_record(self) -> None:
        if self.recorder.running():
            self.recorder.stop()
            return
        if not self.engine:
            self.toast("先连接设备再录制", "warn")
            return
        canvas = self.picture.canvas
        ok, err = self.recorder.start(
            record_path(),
            canvas.width(),
            canvas.height(),
            25,
        )
        if not ok:
            self.toast(f"录制失败：{err}", "err")
            return
        self._rec_timer.start()
        self.cast_page.start_record_ui()
        self.toast("开始录制", "ok")

    def _record_tick(self) -> None:
        if not self.recorder.running():
            self._rec_timer.stop()
            return
        img = self._grab_canvas_image()
        if CFG.watermark.enabled and CFG.watermark.burn:
            img = draw_watermark(img, CFG.watermark.to_dict())
        self.recorder.push(img)

    def _on_record_done(self, path: str) -> None:
        self._rec_timer.stop()
        self.cast_page.stop_record_ui()
        self.toast(f"录制已保存：{Path(path).name}", "ok")


    def connect_record(self, rec) -> None:
        if rec.kind == "companion":
            self.open_pairing()
            self.toast("请用手机扫码，或在「附近的电脑」里点这台电脑", "warn")
        elif rec.kind == "wifi":
            self.toast("无线调试这种连接方式已经下线，请改用数据线或扫码连接", "warn")
        else:
            self.connect_serial(rec.serial, "usb")

    def forget_record(self, rec) -> None:
        CFG.forget_device(rec.serial)
        self.prefs_page.refresh_history()
        self.toast("已从历史中移除")

    def clear_history(self) -> None:
        CFG.history = []
        CFG.save()
        self.prefs_page.refresh_history()
        self.toast("配对历史已清空")

    # ------------------------------------------------------------ 界面
    def _device_menu_records(self) -> list[DeviceRecord]:
        current: DeviceRecord | None = None
        if self.device and self.serial:
            current = next((r for r in CFG.history if r.serial == self.serial), None)
            if current is None:
                current = DeviceRecord(
                    name=self.device.model or self.serial,
                    serial=self.serial,
                    kind="wifi" if ":" in self.serial else "usb",
                    model=self.device.model or "",
                )
        # 同一台手机可能同时留下 Wi-Fi ADB 和伴侣通道两条记录，
        # 菜单按「IP/型号」只保留一条，且当前连接的那条排第一。
        records: list[DeviceRecord] = []
        seen: set[tuple[str, str]] = set()
        source = ([current] if current is not None else []) + list(CFG.history)
        for r in source:
            if not getattr(r, "serial", ""):
                continue
            key = (r.ip or r.serial, r.model or r.name)
            if key in seen:
                continue
            seen.add(key)
            records.append(r)
        return records

    def _sync_device_chip(self) -> None:
        """当前设备优先；无连接时保留最近一次设备，但显示为离线。"""
        chip = getattr(self, "device_chip", None)
        if chip is None:
            return
        if self.device and self.serial:
            self._set_tray_status(f"已连接 · {self.device.model or self.device.serial}")
        else:
            self._set_tray_status("未连接")
        rec = None
        if self.device and self.serial:
            rec = next((r for r in CFG.history if r.serial == self.serial), None)
            if rec is None:
                rec = DeviceRecord(
                    name=self.device.model or self.serial,
                    serial=self.serial,
                    kind="wifi" if ":" in self.serial else "usb",
                    model=self.device.model or "",
                )
        elif CFG.history:
            rec = CFG.history[0]
        if rec is None:
            chip.set_device("未连接", False)
            return
        title = rec.model or rec.name or "设备"
        chip.set_device(title, bool(self.engine and self.serial == rec.serial))

    def open_device_menu(self) -> None:
        menu = getattr(self, "_device_menu", None)
        try:
            if menu is None:
                menu = DeviceMenu(self.centralWidget())
                menu.set_anchor_widget(self.pair_fab)
                menu.picked.connect(self._pick_device)
                menu.pair_requested.connect(self.open_pairing)
                menu.closed.connect(lambda: self.device_chip.set_active(False))
                self._device_menu = menu
        except RuntimeError:
            menu = DeviceMenu(self.centralWidget())
            menu.set_anchor_widget(self.pair_fab)
            menu.picked.connect(self._pick_device)
            menu.pair_requested.connect(self.open_pairing)
            menu.closed.connect(lambda: self.device_chip.set_active(False))
            self._device_menu = menu
        self.device_chip.set_active(True)
        selected = self.serial or (CFG.history[0].serial if CFG.history else "")
        menu.open_for(
            self._device_menu_records(),
            selected,
            self.serial if self.engine else "",
        )

    def _pick_device(self, rec: DeviceRecord) -> None:
        if rec.serial and rec.serial == self.serial and self.engine:
            return
        if rec.kind == "companion":
            self.toast("这台设备上次是手机伴侣连接，请在手机上打开 MirrorDeck 后再试", "warn")
            return
        if not rec.serial:
            self.open_pairing()
            return
        self.set_page("cast")
        self.connect_serial(rec.serial, "wifi" if ":" in rec.serial else "usb")

    def open_pairing(self) -> None:
        """参考项目那颗「+」的行为：在首页上压一层，弹配对卡。"""
        from .pair_sheet import PairSheet

        sheet = getattr(self, "_pair_sheet", None)
        try:
            if sheet is not None and sheet.isVisible():
                sheet.raise_()
                return
        except RuntimeError:
            sheet = None
        self._pair_sheet = PairSheet(self, self)
        self._pair_sheet.closed.connect(lambda: self.pair_fab.set_active(False))
        self.pair_fab.set_active(True)
        self._pair_sheet.open_sheet()

    def set_page(self, key: str) -> None:
        if key not in self.pages:
            return
        self.stack.setCurrentWidget(self.pages[key])
        if self._badges.pop(key, 0):
            btn = self.nav_buttons.get(key)
            if btn is not None and hasattr(btn, "set_badge"):
                btn.set_badge(0)
        title, desc = self.TITLES.get(key, ("", ""))
        self.page_title.setText(title)
        self.page_desc.setText(desc)
        # 设置页、消息页、通知页、照片页、文件传输页自带标题和完整布局，顶栏让位
        self.topbar.setVisible(key not in ("prefs", "sms", "notif", "photos", "transfer"))
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == ("cast" if key == "pair" else key))
        self.pair_fab.set_active(key == "pair")
        if key == "sms":
            self.sms_page.reload()
        elif key == "notif":
            self.notif_page.refresh()
        elif key == "pair":
            self.pair_page.reload()
        elif key == "transfer":
            self.transfer_page.refresh_local()
            self.transfer_page.refresh_remote()
        elif key == "prefs":
            self.prefs_page.refresh()
        if key == "cast" and not self.engine:
            self.cast_page._show_idle(True)

    def _show_more(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"""
            QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; padding: 6px; }}
            QMenu::item {{ padding: 7px 26px 7px 14px; color: {TEXT}; border-radius: 6px; font-size: 12px; }}
            QMenu::item:selected {{ background: {HOVER}; }}
            QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
            """
        )
        menu.addAction("独立画面窗口", self.toggle_float_view)
        menu.addSeparator()
        menu.addAction("打开录制文件夹", lambda: tools.open_url(str(CFG.record_dir)))
        menu.addAction("打开配置文件目录", lambda: tools.open_url(str(config_path().parent)))
        menu.addSeparator()
        menu.addAction("使用说明", self._open_readme)
        menu.addAction("关于MirrorDeck  " + VERSION, self._about)
        menu.addSeparator()
        menu.addAction("退出", self.quit_app)
        anchor = self.more_btn.mapToGlobal(QPoint(self.more_btn.width(), self.more_btn.height() + 6))
        menu.exec(QPoint(anchor.x() - menu.sizeHint().width(), anchor.y()))

    def _open_readme(self) -> None:
        readme = Path(__file__).resolve().parent.parent.parent / "README.md"
        if readme.exists() and os.name == "nt":
            os.startfile(str(readme))
        elif readme.exists():
            tools.open_url(str(readme))
        else:
            self.toast("没有找到 README.md")

    def _about(self) -> None:
        self.toast(f"MirrorDeck {VERSION} · 本地直连，不上传任何画面与内容")

    def toggle_focus(self) -> None:
        self._focus = not self._focus
        self.nav.setVisible(not self._focus)
        self.topbar.setVisible(not self._focus)
        self.cast_page.set_compact(self._focus)
        if self._focus:
            self.showFullScreen()
        else:
            self.showNormal()

    def _escape(self) -> None:
        if self._cinema_mode:
            self.exit_cinema()
            return
        if self.cast_page._clean_ui:
            self.cast_page.set_clean_ui(False)
            return
        if self._focus:
            self.toggle_focus()

    def on_canvas_resize(self, host: QWidget) -> None:
        if self.embedder.hwnd and host is not None:
            self.embedder.resize(host.width(), host.height(), self.picture_aspect())

    def _sync_embed(self) -> None:
        """比例变了但宿主尺寸没变时，也要把 scrcpy 窗口重新等比摆一次。"""
        if not self.embedder.hwnd:
            return
        host = self.picture.canvas.host
        self.embedder.resize(host.width(), host.height(), self.picture_aspect())

    # ------------------------------------------------------------ 杂项
    def toast(self, text: str, tone: str = "plain") -> None:
        self.toast_widget.show_message(text, 3000, tone)

    def log(self, text: str) -> None:
        self.cast_page.append_log(text)
        logbook.write("cast", text)

    def copy_text(self, text: str, message: str = "已复制") -> None:
        # 和手机剪贴板一样走 Win32：Qt 的 clipboard() 在 OLE 输入同步回调里
        # 会抛 0x8001010d，点“复制”时偶发整个 App 闪退。
        try:
            if not (winclip.available() and winclip.set_text(text)):
                QGuiApplication.clipboard().setText(text)
        except Exception:
            pass
        self.toast(message, "ok")

    def async_call(self, fn, on_done=None, on_error=None) -> None:
        self.bridge.call(fn, on_done, on_error)

    # ------------------------------------------------------------ events
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.toast_widget.adjustSize()
        if self.toast_widget.isVisible():
            self.toast_widget.move(
                (self.width() - self.toast_widget.width()) // 2,
                self.height() - self.toast_widget.height() - 28,
            )

    def closeEvent(self, e) -> None:
        # 有托盘时右上角关闭只收起主窗口，投屏/手机连接都继续跑；
        # 真正退出由托盘菜单或主菜单的「退出」触发。
        if self._tray is not None and not self._really_quit:
            e.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._tray.showMessage(
                    "MirrorDeck 还在后台",
                    "主窗口已收进托盘；右键托盘图标可以退出。",
                    QSystemTrayIcon.Information,
                    4500,
                )
            return
        try:
            if self.recorder.running():
                self.recorder.stop()
            self.embedder.detach()
            self.scrcpy.stop()
            self.decoder.stop()
            self.cam_decoder.stop()
            self.camera_window.finish()
            self.audio.stop()
            self.pc_audio.stop()
            self.server.stop()
            self.picture.shutdown()
            self.hide_float_view()
            self._awake.set(False)
            CFG.save()
        finally:
            super().closeEvent(e)

