"""首页「手机媒体」播放器卡。

1:1 按参考项目的 NowPlaying.qml 搬过来（紧凑/展开两种形态）：
  头部：均衡器三根小条 + 来源胶囊 + 应用名 + 展开/收起
  主行：封面（没有封面就是音符）+ 歌名/歌手 + 上一首/播放/下一首
  进度：4.5px 细轨 + 播放时露出的小圆点 + 已播/剩余时间
  展开：-10s / 上一首 / 42px 播放键 / 下一首 / +10s，再加一条音量
数据由 CastPage.update_media 推进来，操作回调都落在 MainWindow 上。
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import ACCENT, TEXT, TEXT2, TEXT3

_BG = "rgba(255,255,255,0.045)"
_BORDER = "rgba(255,255,255,0.09)"
_TRACK = "rgba(255,255,255,0.16)"


def _clock(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class _EqBars(QWidget):
    """三根跳动的均衡器小条，暂停时缩成短竖线。"""

    _PATTERN = ((7.5, 11.5, 9.5), (10.5, 7.5, 8.5), (8.5, 9.5, 11.5), (9.5, 11.0, 7.5))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 12)
        self.playing = False
        self._step = 0
        self._timer = QTimer(self)
        self._timer.setInterval(420)
        self._timer.timeout.connect(self._tick)

    def set_playing(self, playing: bool) -> None:
        self.playing = playing
        if playing and not self._timer.isActive():
            self._timer.start()
        elif not playing:
            self._timer.stop()
            self._step = 0
        self.update()

    def _tick(self) -> None:
        self._step = (self._step + 1) % len(self._PATTERN)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        heights = self._PATTERN[self._step] if self.playing else (3.5, 3.5, 3.5)
        x = 1.0
        for h in heights:
            p.setBrush(QColor(ACCENT if self.playing else TEXT3))
            p.drawRoundedRect(QRectF(x, 12 - h, 2.5, h), 1.25, 1.25)
            x += 4.5


class _SeekBar(QWidget):
    """细轨 + 进度 + 拖动圆点，点击/拖动都会回调。"""

    def __init__(self, on_seek, parent=None):
        super().__init__(parent)
        self._on_seek = on_seek
        self.fraction = 0.0
        self._playing = False
        self._hover = False
        self._pressed = False
        self._enabled = False
        self.setFixedHeight(14)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_state(self, fraction: float, playing: bool, enabled: bool) -> None:
        self.fraction = max(0.0, min(1.0, fraction))
        self._playing = playing
        self._enabled = enabled
        self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        self.update()

    def enterEvent(self, _e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, _e) -> None:
        self._hover = False
        self.update()

    def _at(self, x: float) -> float:
        return max(0.0, min(1.0, (x - 4) / max(1, self.width() - 8)))

    def mousePressEvent(self, e) -> None:
        if not self._enabled or e.button() != Qt.LeftButton:
            return
        self._pressed = True
        self.fraction = self._at(e.position().x())
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._pressed:
            self.fraction = self._at(e.position().x())
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if not self._pressed:
            return
        self._pressed = False
        self._at(e.position().x())
        self._on_seek(int(self.fraction * 1000))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        h = 7.0 if (self._hover or self._pressed) else 4.5
        y = (self.height() - h) / 2
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawRoundedRect(QRectF(4, y, self.width() - 8, h), h / 2, h / 2)
        if self.fraction > 0:
            p.setBrush(QColor(ACCENT))
            w = max(h, (self.width() - 8) * self.fraction)
            p.drawRoundedRect(QRectF(4, y, w, h), h / 2, h / 2)
        # 播放时露一个小圆点，悬停/拖动时变大
        size = 12.0 if (self._hover or self._pressed) else (8.0 if self._playing else 0.0)
        if size > 0 and self._enabled:
            cx = 4 + (self.width() - 8) * self.fraction
            p.setBrush(QColor(ACCENT))
            p.drawEllipse(QRectF(cx - size / 2, self.height() / 2 - size / 2, size, size))


class _IconBtn(QPushButton):
    """图标按钮：可带底色（参考里的 tonal 播放键）。"""

    def __init__(self, name: str, tip: str, size: int, icon_size: int, tonal: bool = False, parent=None):
        super().__init__(parent)
        self._name = name
        self._icon_size = icon_size
        self._tonal = tonal
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        bg = "rgba(255,196,84,0.16)" if tonal else "transparent"
        hover = "rgba(255,196,84,0.26)" if tonal else "rgba(255,255,255,0.08)"
        self.setStyleSheet(
            f"QPushButton {{ background: {bg}; border: none; border-radius: {size // 2}px; }}"
            f"QPushButton:hover {{ background: {hover}; }}"
            "QPushButton:pressed { background: rgba(255,255,255,0.04); }"
            "QPushButton:disabled { background: transparent; }"
        )
        self.set_icon(name, icon_size, ACCENT if tonal else TEXT2)

    def set_icon(self, name: str, size: int, color: str) -> None:
        self._name, self._icon_size = name, size
        self.setIcon(icons.icon(name, size, color))
        self.setIconSize(QSize(size, size))


class NowPlayingCard(QFrame):
    """手机媒体播放器（参考项目 NowPlaying 的 1:1 移植）。"""

    expandedChanged = Signal(bool)

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._ok = False
        self._playing = False
        self._pos = 0
        self._pos_at = time.monotonic()
        self._dur = 0
        self._expanded = False
        self._volume = -1
        self._muted = False

        self.setObjectName("NowPlaying")
        self.setStyleSheet(
            f"QFrame#NowPlaying {{ background: {_BG}; border: 1px solid {_BORDER}; border-radius: 16px; }}"
        )
        self.setFixedWidth(320)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(7)

        # ---------------------------------------------------------- 头部
        head = QHBoxLayout()
        head.setSpacing(6)
        self.eq = _EqBars()
        head.addWidget(self.eq)

        self.pill = QFrame()
        self.pill.setFixedHeight(21)
        self.pill.setStyleSheet("background: rgba(255,255,255,0.07); border-radius: 10px;")
        pill_lay = QHBoxLayout(self.pill)
        pill_lay.setContentsMargins(8, 0, 9, 0)
        pill_lay.setSpacing(4)
        pill_ic = QLabel()
        pill_ic.setPixmap(icons.pixmap("phone", 11, ACCENT))
        pill_lay.addWidget(pill_ic)
        pill_tx = QLabel("手机")
        pill_tx.setStyleSheet(f"color: {TEXT2}; font-size: 10px; font-weight: 600;")
        pill_lay.addWidget(pill_tx)
        head.addWidget(self.pill)

        self.app_label = QLabel("")
        self.app_label.setStyleSheet(f"color: {TEXT3}; font-size: 10px; font-weight: 600;")
        head.addWidget(self.app_label, 1)

        self.btn_expand = _IconBtn("chevron_down", "更多控制", 22, 12)
        self.btn_expand.clicked.connect(self.toggle_expanded)
        head.addWidget(self.btn_expand)
        root.addLayout(head)

        # ---------------------------------------------------------- 主行
        main = QHBoxLayout()
        main.setSpacing(11)

        self.cover = QLabel()
        self.cover.setFixedSize(46, 46)
        self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setStyleSheet("background: rgba(255,196,84,0.12); border-radius: 10px;")
        main.addWidget(self.cover)

        meta = QVBoxLayout()
        meta.setSpacing(1)
        self.title = QLabel("未在播放")
        self.title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        self.title.setTextInteractionFlags(Qt.NoTextInteraction)
        self.artist = QLabel("")
        self.artist.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        meta.addWidget(self.title)
        meta.addWidget(self.artist)
        main.addLayout(meta, 1)

        self.btn_prev = _IconBtn("prev", "上一首", 28, 14)
        self.btn_prev.clicked.connect(lambda: self.app.media_prev())
        self.btn_next = _IconBtn("next", "下一首", 28, 14)
        self.btn_next.clicked.connect(lambda: self.app.media_next())
        self.btn_play = _IconBtn("play", "播放", 34, 16, tonal=True)
        self.btn_play.clicked.connect(lambda: self.app.cinema_play_pause())
        for b in (self.btn_prev, self.btn_play, self.btn_next):
            main.addWidget(b)
        root.addLayout(main)

        # ---------------------------------------------------------- 进度
        self.seek = _SeekBar(lambda permille: self.app.cinema_seek(permille))
        root.addWidget(self.seek)

        times = QHBoxLayout()
        times.setSpacing(0)
        self.t_elapsed = QLabel("0:00")
        self.t_left = QLabel("")
        for lb in (self.t_elapsed, self.t_left):
            lb.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        times.addWidget(self.t_elapsed)
        times.addStretch(1)
        times.addWidget(self.t_left)
        root.addLayout(times)

        # ---------------------------------------------------------- 展开区
        self.more = QWidget()
        mrow = QVBoxLayout(self.more)
        mrow.setContentsMargins(0, 4, 0, 0)
        mrow.setSpacing(8)

        transport = QHBoxLayout()
        transport.setSpacing(10)
        transport.addStretch(1)
        self.btn_rw = _IconBtn("rewind", "快退 10 秒", 32, 15)
        self.btn_rw.clicked.connect(lambda: self.app.cinema_skip(-10))
        self.btn_prev2 = _IconBtn("prev", "上一首", 34, 16)
        self.btn_prev2.clicked.connect(lambda: self.app.media_prev())
        self.btn_play2 = _IconBtn("play", "播放", 42, 18, tonal=True)
        self.btn_play2.clicked.connect(lambda: self.app.cinema_play_pause())
        self.btn_next2 = _IconBtn("next", "下一首", 34, 16)
        self.btn_next2.clicked.connect(lambda: self.app.media_next())
        self.btn_fw = _IconBtn("forward", "快进 10 秒", 32, 15)
        self.btn_fw.clicked.connect(lambda: self.app.cinema_skip(10))
        for b in (self.btn_rw, self.btn_prev2, self.btn_play2, self.btn_next2, self.btn_fw):
            transport.addWidget(b)
        transport.addStretch(1)
        mrow.addLayout(transport)

        vol = QHBoxLayout()
        vol.setSpacing(8)
        self.btn_mute = _IconBtn("volume", "静音", 26, 14)
        self.btn_mute.clicked.connect(lambda: self.app.toggle_phone_mute())
        vol.addWidget(self.btn_mute)
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFixedHeight(18)
        self.vol_slider.setStyleSheet(
            "QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,0.16); border-radius: 2px; }"
            f"QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}"
            "QSlider::handle:horizontal { width: 10px; margin: -4px 0; border-radius: 5px;"
            f" background: {ACCENT}; }}"
        )
        self.vol_slider.valueChanged.connect(self._on_volume)
        vol.addWidget(self.vol_slider, 1)
        self.vol_label = QLabel("")
        self.vol_label.setFixedWidth(34)
        self.vol_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.vol_label.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        vol.addWidget(self.vol_label)
        self.vol_row = QWidget()
        self.vol_row.setLayout(vol)
        mrow.addWidget(self.vol_row)

        self.more.setVisible(False)
        root.addWidget(self.more)

        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self._refresh_time)
        self._idle_tip = "在手机上播放即可控制"
        self.set_connected(False)
        self._paint_cover()

    # ------------------------------------------------------------ 对外
    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        if not connected:
            self._ok = False
            self._playing = False
            self._pos = self._dur = 0
            self._tick.stop()
            self.eq.set_playing(False)
            self.title.setText("未在播放")
            self.artist.setText("连接后在电脑上控制手机播放")
            self.app_label.setText("")
            self.t_elapsed.setText("0:00")
            self.t_left.setText("")
            self.seek.set_state(0, False, False)
            self._sync_buttons()
            self._paint_cover()

    def update_media(
        self,
        playing: bool,
        position: int,
        duration: int,
        available: bool,
        title: str = "",
        artist: str = "",
        app_name: str = "",
        volume: int = -1,
        muted: bool = False,
    ) -> None:
        self._ok = available
        self._playing = playing
        self._pos = max(0, int(position))
        self._pos_at = time.monotonic()
        self._dur = max(0, int(duration))
        self.eq.set_playing(playing and available)
        if available:
            self.title.setText(title or (app_name or "手机正在播放"))
            self.artist.setText(artist)
            self.artist.setVisible(bool(artist))
        else:
            self.title.setText("未在播放")
            self.artist.setText(self._idle_tip)
            self.artist.setVisible(True)
        self.app_label.setText(app_name)
        self.app_label.setStyleSheet(
            f"color: {ACCENT if (playing and available) else TEXT3}; font-size: 10px; font-weight: 600;"
        )
        self._volume = volume
        self._muted = muted
        self.vol_row.setVisible(self._expanded and volume >= 0)
        if volume >= 0:
            self.vol_slider.blockSignals(True)
            self.vol_slider.setValue(0 if muted else volume)
            self.vol_slider.blockSignals(False)
            self.vol_label.setText("静音" if muted else f"{volume}%")
            self.btn_mute.set_icon("volume_off" if muted else "volume", 14, ACCENT if muted else TEXT2)
        self._sync_buttons()
        self._refresh_time()
        self._paint_cover()

    def toggle_expanded(self) -> None:
        self._expanded = not self._expanded
        self.more.setVisible(self._expanded)
        self.vol_row.setVisible(self._expanded and self._volume >= 0)
        self.btn_expand.set_icon("chevron_up" if self._expanded else "chevron_down", 12, TEXT2)
        self.btn_expand.setToolTip("收起" if self._expanded else "更多控制")
        self.cover.setFixedSize(64 if self._expanded else 46, 64 if self._expanded else 46)
        self._paint_cover()
        self.expandedChanged.emit(self._expanded)

    # ------------------------------------------------------------ 内部
    def _on_volume(self, value: int) -> None:
        self.vol_label.setText(f"{value}%")
        if hasattr(self.app, "phone_volume_set"):
            self.app.phone_volume_set(int(value))

    def _sync_buttons(self) -> None:
        ok = self._ok
        for b in (self.btn_play, self.btn_play2):
            b.setEnabled(ok)
            b.set_icon("pause" if self._playing else "play", 16 if b is self.btn_play else 18, ACCENT)
            b.setToolTip("暂停" if self._playing else "播放")
        for b in (self.btn_prev, self.btn_next, self.btn_prev2, self.btn_next2):
            b.setEnabled(ok)
        for b in (self.btn_rw, self.btn_fw):
            b.setEnabled(ok and self._dur > 0)
        self.seek.setEnabled(ok and self._dur > 0)

    def _elapsed(self) -> int:
        if not self._ok:
            return 0
        pos = self._pos
        if self._playing:
            pos += int((time.monotonic() - self._pos_at) * 1000)
        if self._dur > 0:
            pos = min(pos, self._dur)
        return max(0, pos)

    def _refresh_time(self) -> None:
        pos = self._elapsed()
        if self._dur > 0:
            self.seek.set_state(pos / self._dur, self._playing, self._ok)
            self.t_elapsed.setText(_clock(pos))
            self.t_left.setText("-" + _clock(self._dur - pos))
        else:
            self.seek.set_state(0, self._playing, False)
            self.t_elapsed.setText(_clock(pos) if self._ok else "0:00")
            self.t_left.setText("")
        if self._playing and self._ok and self._dur > 0:
            if not self._tick.isActive():
                self._tick.start()
        elif self._tick.isActive():
            self._tick.stop()

    def _paint_cover(self) -> None:
        size = self.cover.width()
        pm = icons.pixmap("music", max(18, int(size * 0.42)), ACCENT if self._ok else TEXT3)
        self.cover.setPixmap(pm)
