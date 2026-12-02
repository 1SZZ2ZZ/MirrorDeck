"""追剧模式：画面填充、色彩/降噪、字幕安全区、防休眠这些“看片”向的开关。

这里只放状态与副作用，不碰界面：
- CinemaConfig 负责持久化；
- KeepAwake 负责阻止电脑在投屏期间息屏/睡眠；
- build_filters() 把开关翻译成 ffmpeg 的滤镜链（解码器每次启动时读一次）。
"""
from __future__ import annotations

import ctypes
import os
from dataclasses import asdict, dataclass

FILL_MODES = ("smart", "fit", "crop")
# 独立画面窗口多一个「宽度铺满」：左右绝不出现黑边，多出来的区域放到上下
FLOAT_FILL_MODES = ("width", "smart", "fit", "crop")
DENOISE_LEVELS = ("off", "light", "strong")

FILL_LABELS = {
    "smart": "自适应填充",
    "fit": "原始比例",
    "crop": "铺满裁切",
    "width": "宽度铺满",
}
FILL_DESCS = {
    "smart": "按视频比例完整显示，多出来的区域用画面自身的虚化铺底，不像黑边那样突兀",
    "fit": "严格按原始比例居中显示，两侧或上下留纯色边",
    "crop": "放大到铺满窗口，只裁掉多余边缘；要裁掉一半以上画面时自动改回自适应，不会把竖屏画面切得只剩中间一条",
    "width": "左右铺满不留黑边，高度不够就把多出来的部分放到上下；画面更高时上下各裁一点",
}
DENOISE_LABELS = {"off": "关闭", "light": "轻度", "strong": "强力"}
DENOISE_DESCS = {
    "off": "不处理，保留原始细节",
    "light": "轻度去块 + 平滑，几乎不损失细节，适合 6 Mbps 以上",
    "strong": "强力去块 + 降噪，低码率无线投屏时最能压住马赛克，画面会略微变软",
}


@dataclass
class CinemaConfig:
    fill_mode: str = "smart"
    # 独立画面窗口自己的填充方式：默认「宽度铺满」——左右不留边，多出来的放上下
    float_fill: str = "width"
    subtitle_safe: bool = True
    color_boost: bool = False
    vfr: bool = True
    denoise: str = "off"
    hdr: bool = False
    # 手机上播放器已经把影片缩过一遍，PC 再铺满放大一次，画面会发虚；
    # 轻微锐化能把边缘找回来一些，代价是每帧多 1~2ms CPU。
    sharpen: bool = True
    audio_independent: bool = True
    overlay_autohide: bool = True
    autohide_seconds: int = 3
    keep_awake: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CinemaConfig":
        c = cls()
        if not isinstance(d, dict):
            return c
        mode = str(d.get("fill_mode", c.fill_mode))
        c.fill_mode = mode if mode in FILL_MODES else "smart"
        fmode = str(d.get("float_fill", c.float_fill))
        c.float_fill = fmode if fmode in FLOAT_FILL_MODES else "width"
        level = str(d.get("denoise", c.denoise))
        c.denoise = level if level in DENOISE_LEVELS else "off"
        c.subtitle_safe = bool(d.get("subtitle_safe", c.subtitle_safe))
        c.color_boost = bool(d.get("color_boost", c.color_boost))
        c.vfr = bool(d.get("vfr", c.vfr))
        c.hdr = bool(d.get("hdr", c.hdr))
        c.sharpen = bool(d.get("sharpen", c.sharpen))
        c.audio_independent = bool(d.get("audio_independent", c.audio_independent))
        c.overlay_autohide = bool(d.get("overlay_autohide", c.overlay_autohide))
        c.keep_awake = bool(d.get("keep_awake", c.keep_awake))
        try:
            c.autohide_seconds = max(1, min(15, int(d.get("autohide_seconds", c.autohide_seconds))))
        except (TypeError, ValueError):
            pass
        return c

    # 解码器只在滤镜参数变化时才需要重启
    def filter_key(self) -> tuple:
        return (self.color_boost, self.denoise, self.hdr, self.sharpen)

    def vf_chain(self, width: int, height: int, codec: str, hdr_capable: bool = True) -> str:
        """按开关拼 ffmpeg -vf 链。顺序有讲究：HDR 要在缩放前，锐化要在缩放后。"""
        parts: list[str] = []
        if self.hdr and codec == "h265" and hdr_capable:
            # 这台机器上的 zscale+zimg 组合不通（no path between colorspaces），
            # 改用 libplacebo 做 HDR→SDR：GPU 侧 tonemap，速度快且高光不会糊成一片白。
            parts.append(
                "libplacebo=tonemapping=hable:color_primaries=bt709:"
                "color_trc=bt709:colorspace=bt709:format=yuv420p"
            )
        if self.denoise != "off":
            parts.append("hqdn3d=1.2:1.2:5:5" if self.denoise == "light" else "hqdn3d=2.6:2.2:9:9")
            parts.append("deblock=filter=weak:block=8")
        parts.append(f"scale={max(2, width)}:{max(2, height)}:flags=bicubic")
        if self.sharpen:
            # 手机播放器先缩一次、PC 再铺满放大一次，边缘会糊；
            # 只在缩放之后做一次很轻的锐化，文字和字幕立刻清楚一档，又不会出白边。
            parts.append("unsharp=5:5:0.45:5:5:0.0")
        if self.color_boost:
            parts.append("eq=saturation=1.12:contrast=1.05:gamma=1.02")
            parts.append("unsharp=3:3:0.30:3:3:0.0")
        return ",".join(parts)


class KeepAwake:
    """投屏/观影期间阻止系统息屏与自动睡眠（Windows）。"""

    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002

    def __init__(self) -> None:
        self._on = False

    def set(self, on: bool) -> None:
        if on == self._on:
            return
        self._on = on
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            if on:
                flags = self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED | self.ES_DISPLAY_REQUIRED
            else:
                flags = self.ES_CONTINUOUS
            kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass
