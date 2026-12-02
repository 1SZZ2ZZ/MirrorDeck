"""追剧模式：观影设置面板 + 画面上悬浮的播放控件。

面板负责把“看片”相关的开关一次配好；悬浮控件负责手机上视频的播放/暂停/快进/跳转，
并且会在鼠标停止移动后自己淡出，观影时画面上不留任何东西。
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.cinema import DENOISE_DESCS, DENOISE_LABELS, FILL_DESCS, FILL_LABELS, CinemaConfig
from ..settings import CFG
from . import icons
from .theme import ACCENT, BORDER, BORDER2, CARD, ELEV2, OK, TEXT, TEXT2, TEXT3, mono_font
from .widgets import Segmented, ToggleSwitch


def _fmt(ms: int) -> str:
    if ms <= 0:
        return "00:00"
    s = int(ms // 1000)
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60:02d}:{s % 60:02d}"


class _SwitchRow(QWidget):
    """左侧标题+说明，右侧开关。"""

    def __init__(self, title: str, desc: str = "", checked: bool = False, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 3, 0, 3)
        lay.setSpacing(16)
        text = QWidget()
        text.setMaximumWidth(760)
        box = QVBoxLayout(text)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        t = QLabel(title)
        t.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        box.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("Mute")
            d.setWordWrap(True)
            box.addWidget(d)
        lay.addWidget(text, 1)
        self.switch = ToggleSwitch(checked=checked)
        lay.addWidget(self.switch, 0, Qt.AlignVCenter)

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, v: bool) -> None:
        self.switch.setChecked(v)


class CinemaSettings(QWidget):
    """追剧优化设置，直接嵌在设置页里；任何一个开关动过就立即生效。"""

    changed = Signal()

    def __init__(self, cfg: CinemaConfig | None = None, parent=None):
        super().__init__(parent)
        cfg = cfg or CFG.cinema
        self._cfg = cfg

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(34)
        left = QVBoxLayout()
        left.setSpacing(10)
        right = QVBoxLayout()
        right.setSpacing(10)
        root.addLayout(left, 1)
        root.addLayout(right, 1)

        # ============================================================ 左列：画面
        left.addWidget(self._section("画面"))
        self.seg_fill = Segmented(
            [type("O", (), {"value": k, "label": FILL_LABELS[k], "desc": FILL_DESCS[k]}) for k in ("smart", "fit", "crop")],
            cfg.fill_mode,
        )
        left.addWidget(self._labelled("填充方式", self.seg_fill))
        self.fill_desc = QLabel(FILL_DESCS.get(cfg.fill_mode, ""))
        self.fill_desc.setObjectName("Mute")
        self.fill_desc.setWordWrap(True)
        left.addWidget(self.fill_desc)

        self.row_sub = _SwitchRow(
            "字幕安全区",
            "铺满裁切时从画面底部对齐，不把内嵌字幕裁掉（自适应模式下字幕本来就完整）",
            cfg.subtitle_safe,
        )
        left.addWidget(self.row_sub)
        self.row_color = _SwitchRow(
            "色彩增强",
            "轻微提升饱和度与对比度，并补一点锐度；HDR 片源建议同时打开 HDR 直通",
            cfg.color_boost,
        )
        left.addWidget(self.row_color)
        self.row_sharp = _SwitchRow(
            "画面锐化",
            "手机播放器先缩一次、电脑再放大一次，边缘会发软；轻度锐化把边缘找回来，字幕和小字更清楚",
            cfg.sharpen,
        )
        left.addWidget(self.row_sharp)

        self.seg_denoise = Segmented(
            [
                type("O", (), {"value": k, "label": DENOISE_LABELS[k], "desc": DENOISE_DESCS[k]})
                for k in ("off", "light", "strong")
            ],
            cfg.denoise,
        )
        left.addWidget(self._labelled("视频降噪", self.seg_denoise))
        self.dn_desc = QLabel(DENOISE_DESCS.get(cfg.denoise, ""))
        self.dn_desc.setObjectName("Mute")
        self.dn_desc.setWordWrap(True)
        left.addWidget(self.dn_desc)

        self.row_hdr = _SwitchRow(
            "HDR 直通（实验）",
            "让手机按 HEVC 10bit 推流，电脑端做 HDR→SDR 映射，保留高光层次；老机型不支持时会自动退回 H.264",
            cfg.hdr,
        )
        left.addWidget(self.row_hdr)
        left.addStretch(1)

        # ============================================================ 右列：流畅 / 声音
        right.addWidget(self._section("流畅"))
        self.row_vfr = _SwitchRow(
            "跟随原生帧率（VFR）",
            "不再把画面强行锁到固定帧率，视频 24 帧就按 24 帧走，减少抖动与重复帧造成的顿挫",
            cfg.vfr,
        )
        right.addWidget(self.row_vfr)
        self.row_awake = _SwitchRow(
            "观影防休眠",
            "投屏期间电脑不自动息屏、不进睡眠；手机端同时保持 CPU 唤醒",
            cfg.keep_awake,
        )
        right.addWidget(self.row_awake)

        right.addSpacing(6)
        right.addWidget(self._section("界面与声音"))
        self.row_autohide = _SwitchRow(
            "悬浮控件自动隐藏",
            "鼠标不动一会儿，画面上的控制条和悬浮按钮自动淡出，观影界面保持干净",
            cfg.overlay_autohide,
        )
        right.addWidget(self.row_autohide)

        hide_row = QHBoxLayout()
        hide_row.setSpacing(10)
        lb = QLabel("隐藏延迟")
        lb.setFixedWidth(66)
        lb.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        hide_row.addWidget(lb)
        self.spin_hide = QSpinBox()
        self.spin_hide.setRange(1, 15)
        self.spin_hide.setValue(int(cfg.autohide_seconds))
        self.spin_hide.setSuffix(" 秒")
        self.spin_hide.setFixedWidth(86)
        hide_row.addWidget(self.spin_hide)
        hide_row.addStretch(1)
        right.addLayout(hide_row)

        self.row_audio = _SwitchRow(
            "投屏声音独立音量",
            "手机声音的音量只由右侧「声音」滑块控制，不跟随电脑系统音量变化（系统整体静音仍会静音）",
            cfg.audio_independent,
        )
        right.addWidget(self.row_audio)
        right.addStretch(1)

        # 任一控件变化 -> changed（load/reset 内部会 blockSignals）
        self.seg_fill.changed.connect(self._on_fill)
        self.seg_denoise.changed.connect(self._on_denoise)
        for row in (
            self.row_sub,
            self.row_color,
            self.row_sharp,
            self.row_hdr,
            self.row_vfr,
            self.row_awake,
            self.row_autohide,
            self.row_audio,
        ):
            row.switch.toggled.connect(self._emit)
        self.spin_hide.valueChanged.connect(self._emit)

    # ---------------------------------------------------------------- 组件
    @staticmethod
    def _section(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setStyleSheet(f"color: {ACCENT}; font-size: 11px; font-weight: 600; letter-spacing: 1px;")
        return lb

    @staticmethod
    def _labelled(name: str, widget: QWidget) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lb = QLabel(name)
        lb.setFixedWidth(66)
        lb.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        lay.addWidget(lb)
        lay.addWidget(widget)
        lay.addStretch(1)
        return box

    def _emit(self, *_a) -> None:
        self.changed.emit()

    def _on_fill(self, value: str) -> None:
        self.fill_desc.setText(FILL_DESCS.get(value, ""))
        self._emit()

    def _on_denoise(self, value: str) -> None:
        self.dn_desc.setText(DENOISE_DESCS.get(value, ""))
        self._emit()

    # ------------------------------------------------------------- 读写配置
    def current_config(self) -> CinemaConfig:
        return CinemaConfig(
            fill_mode=self.seg_fill.value() or "smart",
            subtitle_safe=self.row_sub.isChecked(),
            color_boost=self.row_color.isChecked(),
            sharpen=self.row_sharp.isChecked(),
            vfr=self.row_vfr.isChecked(),
            denoise=self.seg_denoise.value() or "off",
            hdr=self.row_hdr.isChecked(),
            audio_independent=self.row_audio.isChecked(),
            overlay_autohide=self.row_autohide.isChecked(),
            autohide_seconds=int(self.spin_hide.value()),
            keep_awake=self.row_awake.isChecked(),
        )

    def load(self, cfg: CinemaConfig) -> None:
        """外部状态变化时回填，不触发 changed。"""
        widgets = (self.seg_fill, self.seg_denoise, self.spin_hide)
        rows = (
            self.row_sub,
            self.row_color,
            self.row_sharp,
            self.row_hdr,
            self.row_vfr,
            self.row_awake,
            self.row_autohide,
            self.row_audio,
        )
        for w in widgets:
            w.blockSignals(True)
        for r in rows:
            r.switch.blockSignals(True)
        self.seg_fill.set_value(cfg.fill_mode)
        self.fill_desc.setText(FILL_DESCS.get(cfg.fill_mode, ""))
        self.seg_denoise.set_value(cfg.denoise)
        self.dn_desc.setText(DENOISE_DESCS.get(cfg.denoise, ""))
        self.row_sub.setChecked(cfg.subtitle_safe)
        self.row_color.setChecked(cfg.color_boost)
        self.row_sharp.setChecked(cfg.sharpen)
        self.row_hdr.setChecked(cfg.hdr)
        self.row_vfr.setChecked(cfg.vfr)
        self.row_awake.setChecked(cfg.keep_awake)
        self.row_autohide.setChecked(cfg.overlay_autohide)
        self.spin_hide.setValue(int(cfg.autohide_seconds))
        self.row_audio.setChecked(cfg.audio_independent)
        for w in widgets:
            w.blockSignals(False)
        for r in rows:
            r.switch.blockSignals(False)

    def reset(self) -> None:
        self.load(CinemaConfig())
        self.changed.emit()


class CinemaDialog(QDialog):
    """旧入口保留：单独弹窗里套同一个设置面板，主流程已改为设置页内嵌。"""

    def __init__(self, cfg: CinemaConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("追剧优化")
        self.setModal(True)
        self.resize(660, 780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        self.panel = CinemaSettings(cfg)
        lay.addWidget(self.panel, 1)
        row = QHBoxLayout()
        reset = QPushButton("恢复默认")
        reset.setObjectName("Ghost")
        reset.setFixedHeight(28)
        reset.clicked.connect(self.panel.reset)
        row.addWidget(reset)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        apply = QPushButton("应用")
        apply.setObjectName("Primary")
        apply.setFixedHeight(32)
        apply.clicked.connect(self.accept)
        row.addWidget(apply)
        lay.addLayout(row)

    def result_config(self) -> CinemaConfig:
        return self.panel.current_config()


class CinemaOverlay(QFrame):
    """压在画布上的播放控制条：播放/暂停、快退快进、音量、退出观影。"""

    play_pause = Signal()
    skip = Signal(int)          # 秒，正数快进
    volume = Signal(int)        # 0-100
    exit_cinema = Signal()
    cinema_mode = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Overlay")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._playing = False
        self._duration = 0
        self._position = 0
        self._media_ok = False
        self._clean = False
        self.setFixedHeight(52)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(4)

        self.btn_play = self._btn("play", "播放 / 暂停（空格）", self.play_pause.emit)
        lay.addWidget(self.btn_play)
        self.btn_rw = self._btn("rewind", "快退 10 秒", lambda: self.skip.emit(-10))
        self.btn_ff = self._btn("forward", "快进 10 秒", lambda: self.skip.emit(10))
        lay.addWidget(self.btn_rw)
        lay.addWidget(self.btn_ff)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setFont(mono_font(11))
        self.time_label.setStyleSheet(f"color: {TEXT2};")
        lay.addWidget(self.time_label)
        lay.addStretch(1)

        lay.addSpacing(8)
        vol_icon = QLabel()
        vol_icon.setPixmap(icons.pixmap("volume", 14, TEXT3))
        lay.addWidget(vol_icon)
        self.slider_vol = QSlider(Qt.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setFixedWidth(76)
        self.slider_vol.setFixedHeight(18)
        self.slider_vol.setValue(CFG.audio_volume)
        self.slider_vol.valueChanged.connect(self.volume.emit)
        lay.addWidget(self.slider_vol)

        lay.addSpacing(6)
        self.btn_cinema = self._btn("cinema", "全屏观影（F）", self.cinema_mode.emit)
        lay.addWidget(self.btn_cinema)
        self.btn_exit = self._btn("close", "退出观影模式（Esc）", self.exit_cinema.emit)
        lay.addWidget(self.btn_exit)

        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(28)
        self._shadow.setOffset(0, 6)
        self._shadow.setColor(QColor(0, 0, 0, 170))
        self.setGraphicsEffect(self._shadow)
        self._sync_media_state()

    # ------------------------------------------------------------ 内部
    def _btn(self, icon_name: str, tip: str, cb) -> QPushButton:
        b = QPushButton()
        b.setIcon(icons.icon(icon_name, 16, TEXT2))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(tip)
        b.setFixedSize(30, 30)
        b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 7px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.10); }"
        )
        b.clicked.connect(cb)
        b.icon_name = icon_name
        return b

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        p.setBrush(QColor(14, 16, 20, 226))
        p.drawPath(path)

    # ------------------------------------------------------------ 数据
    def set_media(self, playing: bool, position: int, duration: int, available: bool) -> None:
        self._playing = playing
        self._position = max(0, position)
        self._duration = max(0, duration)
        self._media_ok = available
        self.time_label.setText(f"{_fmt(self._position)} / {_fmt(self._duration)}")
        self._sync_media_state()

    def _sync_media_state(self) -> None:
        self.btn_play.setIcon(icons.icon("pause" if self._playing else "play", 16, TEXT))
        for w in (self.btn_rw, self.btn_ff):
            w.setEnabled(self._media_ok)
        tip = "" if self._media_ok else "手机端未开启「通知使用权」，读不到播放进度（在手机 App 里一键开启）"
        self.time_label.setToolTip(tip)

    def set_clean(self, clean: bool) -> None:
        self._clean = clean
        self.btn_exit.setIcon(icons.icon("close", 16, ACCENT if clean else TEXT2))

    def sync_volume(self, value: int) -> None:
        self.slider_vol.blockSignals(True)
        self.slider_vol.setValue(int(value))
        self.slider_vol.blockSignals(False)
