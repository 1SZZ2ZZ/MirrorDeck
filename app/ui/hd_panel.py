"""内嵌式画质设置（分辨率 / 帧率 / 码率 / 编码）。

以前是一个独立弹窗，点「应用到投屏」才落盘；现在直接嵌在设置页里，
任何一项改动立刻写进配置并下发给手机，没有「应用」这一步，也就不会出现
“点了应用没保存、退出又回到默认”的情况。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..constants import (
    BITRATES,
    CODECS,
    DEFAULT_HD,
    FRAMERATES,
    RESOLUTIONS,
    estimate_storage,
    hd_summary,
    max_side_of,
)
from ..settings import CFG, HDConfig
from . import icons
from .theme import ACCENT, TEXT2, TEXT3
from .widgets import Segmented


class OptionRow(QWidget):
    """一行选项：名称 + 分段选择 + 默认值标记 + 说明文字。"""

    def __init__(self, name: str, options, current, parent=None, min_width: int = 0, label_w: int = 72):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        lb = QLabel(name)
        lb.setFixedWidth(label_w)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        lb.setFont(f)
        lb.setStyleSheet(f"color: {TEXT2};")
        head.addWidget(lb)
        self.seg = Segmented(options, current, min_width=min_width)
        head.addWidget(self.seg, 0)
        head.addStretch(1)
        lay.addLayout(head)

        desc = QLabel(next((o.desc for o in options if o.value == current), ""))
        desc.setObjectName("Mute")
        desc.setWordWrap(True)
        desc.setContentsMargins(label_w + 6, 0, 0, 0)
        lay.addWidget(desc)
        self._desc = desc
        self._options = options
        self.seg.changed.connect(self._on_changed)

    def _on_changed(self, value) -> None:
        for o in self._options:
            if o.value == value:
                self._desc.setText(o.desc)
                break

    def value(self):
        return self.seg.value()

    def set_value(self, value) -> None:
        self.seg.set_value(value)
        self._on_changed(value)


class HDPanel(QWidget):
    """设置页里的画质卡片主体：改动即保存，不需要再点「应用」。"""

    changed = Signal(object)  # HDConfig

    def __init__(self, parent=None):
        super().__init__(parent)
        self._syncing = False
        cfg = CFG.hd
        self._last_res = cfg.resolution

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        self.row_res = OptionRow("分辨率", RESOLUTIONS, cfg.resolution)
        root.addWidget(self.row_res)

        # ------------------------------------------------------ 自定义长边
        self.custom_row = QWidget()
        cr = QHBoxLayout(self.custom_row)
        cr.setContentsMargins(78, 0, 0, 0)
        cr.setSpacing(10)
        cbl = QLabel("长边像素")
        cbl.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        cr.addWidget(cbl)
        self.spin_side = QSpinBox()
        self.spin_side.setRange(320, 2160)
        self.spin_side.setSingleStep(40)
        self.spin_side.setValue(int(cfg.custom_side))
        self.spin_side.setSuffix(" px")
        self.spin_side.setFixedWidth(104)
        cr.addWidget(self.spin_side)
        hint = QLabel("2K 屏可取 1440，全面屏手机建议 1080 – 1600")
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        cr.addWidget(hint)
        cr.addStretch(1)
        root.addWidget(self.custom_row)
        self.custom_row.setVisible(cfg.resolution == "custom")

        self.row_fps = OptionRow("帧率", FRAMERATES, cfg.fps)
        root.addWidget(self.row_fps)

        self.row_bit = OptionRow("码率", BITRATES, cfg.bitrate_mbps)
        root.addWidget(self.row_bit)

        self.row_codec = OptionRow("视频编码", CODECS, cfg.codec)
        # Android 侧目前没有可用的 AV1 硬件编码器，选了也只会退回 H.264，直接禁掉更省事
        self.row_codec.seg.set_option_enabled(
            "av1", False, "手机端没有 AV1 硬件编码器，选了也会退回 H.264"
        )
        root.addWidget(self.row_codec)

        # ---------------------------------------------------------- 摘要条
        self.summary = QFrame()
        self.summary.setObjectName("Inset")
        sl = QHBoxLayout(self.summary)
        sl.setContentsMargins(14, 9, 14, 9)
        sl.setSpacing(12)
        dot = QLabel()
        dot.setFixedSize(12, 12)
        dot.setAlignment(Qt.AlignCenter)
        dot.setPixmap(icons.pixmap("dot", 10, ACCENT))
        sl.addWidget(dot)
        self.summary_text = QLabel("")
        self.summary_text.setStyleSheet(
            "color: #D7DEE8; font-size: 12px; font-family: 'Cascadia Mono','Consolas';"
        )
        sl.addWidget(self.summary_text)
        sl.addStretch(1)
        self.summary_extra = QLabel("")
        self.summary_extra.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        sl.addWidget(self.summary_extra)
        root.addWidget(self.summary)

        # 收窄 / 回退说明（没有就不占地方）
        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet(
            "color: #E3B341; font-size: 11px; background: #221C11;"
            " border: 1px solid #3A2F1B; border-radius: 6px; padding: 7px 10px;"
        )
        self.notes.setVisible(False)
        root.addWidget(self.notes)

        # 实测帧率（只在明显达不到目标时出现，顺便解释为什么）
        self.live = QLabel("")
        self.live.setWordWrap(True)
        self.live.setStyleSheet(
            "color: #9FB3C8; font-size: 11px; background: #141A22;"
            " border: 1px solid #232C38; border-radius: 6px; padding: 7px 10px;"
        )
        self.live.setVisible(False)
        root.addWidget(self.live)
        self._fps_now = 0.0
        self._live_on = False

        # ------------------------------------------------------------ 底栏
        foot = QHBoxLayout()
        foot.setSpacing(10)
        reset = QPushButton("恢复默认值")
        reset.setObjectName("Ghost")
        reset.setCursor(Qt.PointingHandCursor)
        reset.setFixedHeight(28)
        reset.clicked.connect(self._reset)
        foot.addWidget(reset)
        peak = QPushButton("一键拉满")
        peak.setCursor(Qt.PointingHandCursor)
        peak.setFixedHeight(28)
        peak.setToolTip("原生分辨率 · 60fps · 50 Mbps · H.264：这台 CET-AL60 的硬件满帧")
        peak.clicked.connect(self._max_out)
        foot.addWidget(peak)
        self.saved_hint = QLabel("改动立即保存，不需要再点确定")
        self.saved_hint.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        foot.addWidget(self.saved_hint)
        foot.addStretch(1)
        root.addLayout(foot)

        # ------------------------------------------------------------ 信号
        self.row_res.seg.changed.connect(lambda _v: self._on_change())
        self.row_fps.seg.changed.connect(lambda _v: self._on_change())
        self.row_bit.seg.changed.connect(lambda _v: self._on_change())
        self.row_codec.seg.changed.connect(lambda _v: self._on_change())
        self.spin_side.valueChanged.connect(lambda _v: self._on_change())

        self._refresh_summary()

    # ------------------------------------------------------------- 内部
    def _on_change(self) -> None:
        res = str(self.row_res.value())
        changed_res = res != getattr(self, "_last_res", res)
        self._last_res = res
        # 切到原生/4K 时把码率一起抬起来：高分辨率按 16 Mbps 发，等于自己把细节抹平，
        # 用户看到的正是"选了 4K 还是糊"。用户手改码率不拦，只在切档那一下抬一次。
        if changed_res and not self._syncing and res in ("native", "4k"):
            floor = 32 if res == "native" else 50
            if int(self.row_bit.value()) < floor:
                self.row_bit.set_value(floor)
        self.custom_row.setVisible(res == "custom")
        self._refresh_summary()
        if self._syncing:
            return
        self.changed.emit(self.result_config())

    def _refresh_summary(self) -> None:
        hd = self.result_config()
        self.summary_text.setText(hd_summary(hd.to_dict()))
        gb = estimate_storage(hd.bitrate_mbps)
        side = max_side_of(hd.resolution, hd.custom_side)
        side_txt = f"长边 {side}px · " if side else "原生分辨率 · "
        self.summary_extra.setText(
            f"{side_txt}录像约 {gb:.1f} GB/小时 · 带宽建议 ≥ {max(10, int(hd.bitrate_mbps * 1.4))} Mbps"
        )

    def _max_out(self) -> None:
        """一键拉满：原生分辨率 + 60fps（本机编码器上限）+ 最高码率 + H.264。"""
        self._syncing = True
        try:
            self.row_res.set_value("native")
            self.row_fps.set_value(60)
            self.row_bit.set_value(50)
            self.row_codec.set_value("h264")
            self.custom_row.setVisible(False)
            self._refresh_summary()
        finally:
            self._syncing = False
        self.changed.emit(self.result_config())

    def _reset(self) -> None:
        self._syncing = True
        try:
            self._last_res = str(DEFAULT_HD["resolution"])
            self.row_res.set_value(DEFAULT_HD["resolution"])
            self.row_fps.set_value(DEFAULT_HD["fps"])
            self.row_bit.set_value(DEFAULT_HD["bitrate_mbps"])
            self.row_codec.set_value(DEFAULT_HD["codec"])
            self.spin_side.setValue(int(DEFAULT_HD["custom_side"]))
            self.custom_row.setVisible(False)
            self._refresh_summary()
        finally:
            self._syncing = False
        self.changed.emit(self.result_config())

    # ------------------------------------------------------------- 对外
    def result_config(self) -> HDConfig:
        return HDConfig(
            resolution=str(self.row_res.value()),
            custom_side=int(self.spin_side.value()),
            fps=int(self.row_fps.value()),
            bitrate_mbps=int(self.row_bit.value()),
            codec=str(self.row_codec.value()),
            remember=CFG.hd.remember,
        )

    def sync_from_cfg(self) -> None:
        """外部改了配置（例如别处恢复默认）时把控件刷成最新值，不触发保存。"""
        cfg = CFG.hd
        self._syncing = True
        try:
            self._last_res = cfg.resolution
            self.row_res.set_value(cfg.resolution)
            self.row_codec.set_value(cfg.codec)
            self.row_fps.set_value(cfg.fps)
            self.row_bit.set_value(cfg.bitrate_mbps)
            self.spin_side.setValue(int(cfg.custom_side))
            self.custom_row.setVisible(cfg.resolution == "custom")
            self._refresh_summary()
        finally:
            self._syncing = False

    def flash_saved(self, text: str = "已保存") -> None:
        self.saved_hint.setText(text)
        self.saved_hint.setStyleSheet("color: #6FBF8E; font-size: 11px;")
        QTimer.singleShot(1800, self._reset_hint)

    def set_measured(self, fps: float, active: bool = True) -> None:
        """投屏时把手机实到的帧率带进来；明显低于目标时才提示一句为什么。"""
        self._fps_now = float(fps or 0)
        self._live_on = bool(active)
        self._refresh_live()

    def _refresh_live(self) -> None:
        target = self.result_config().fps
        fps = self._fps_now
        if not self._live_on or fps <= 0.5 or fps >= target * 0.85:
            self.live.setVisible(False)
            return
        self.live.setText(
            f"手机实到 {fps:.0f} fps（目标 {target}）。这台 CET-AL60 的硬件编码器实测封顶 60fps；"
            "60 档会自动把长边收到 1600px 左右，避免 4K/原生尺寸把编码器压到卡死。"
        )
        self.live.setVisible(True)

    def show_notes(self, notes: list[str]) -> None:
        """展示护栏收窄 / 自动回退的原因，传空列表就收起。"""
        if not notes:
            self.notes.setVisible(False)
            self.notes.setText("")
            return
        self.notes.setText("　·　".join(n for n in notes if n))
        self.notes.setVisible(True)

    def apply_channel_limits(self, channel: str) -> None:
        """保留接口：现在不再按通道禁档，最高档全开，真扛不住由护栏自动回退。"""
        self.row_bit.seg.set_option_enabled(
            50, True, "最高档：50 Mbps。手机或网络扛不住时程序会自动降档，不会一直卡着"
        )

    def _reset_hint(self) -> None:
        self.saved_hint.setText("改动立即保存，不需要再点确定")
        self.saved_hint.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")

