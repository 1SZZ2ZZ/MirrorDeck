"""画质护栏：把「全拉满」的参数收窄到通道和手机编码器扛得住的区间。

背景：伴侣通道是 PC 主动读、ffmpeg 解码、手机边编码边往 TCP 里塞。
把码率、帧率、分辨率同时拉满时，最先垮的通常不是画质，而是这条链路：
手机 socket 写不进去 → 编码器停转 → PC 端一帧都收不到，看起来就是"卡死 / 连不上"。
所以这里在参数下发之前先做一次收窄，并且明确指出收了什么。
"""
from __future__ import annotations

from dataclasses import replace

from ..constants import max_side_of
from ..settings import HDConfig

# 伴侣通道（TCP 8788）实测能长期跑住的上限。
# 局域网 Wi-Fi 上 50 Mbps 会在几秒内把手机侧的发送缓冲顶满，随后整条会话僵死。
CHANNEL_MAX_MBPS = 50

# 编码器的像素吞吐预算：1080p60 ≈ 1.24 亿像素/秒（预算放在 1.3 亿，刚好放行 1080p60），超过这个量级中端机型就开始掉帧、
# 编码器 configure 失败的概率也明显上升。
PIXEL_BUDGET = 260_000_000


def channel_of(engine: str | None) -> str:
    return "adb" if engine == "adb" else "companion"


def _size(hd: HDConfig, native: tuple[int, int] | None) -> tuple[int, int]:
    """按配置推算实际编码尺寸（长边 + 16:9 估算，原生则用手机报上来的真实尺寸）。"""
    if hd.resolution == "native":
        if native and native[0] > 0 and native[1] > 0:
            return int(native[0]), int(native[1])
        return 1920, 1080
    long_side = max_side_of(hd.resolution, hd.custom_side)
    if not long_side:
        return 1920, 1080
    return long_side, int(round(long_side * 9 / 16))


def clamp_hd(
    hd: HDConfig,
    channel: str = "companion",
    native: tuple[int, int] | None = None,
) -> tuple[HDConfig, list[str]]:
    """返回（收窄后的配置, 收窄说明）。说明为空表示原样可用。"""
    out = replace(hd)
    notes: list[str] = []

    if out.codec == "av1":
        out.codec = "h264"
        notes.append("手机端没有 AV1 硬件编码器，已改用 H.264")

    if channel == "companion" and out.bitrate_mbps > CHANNEL_MAX_MBPS:
        notes.append(
            f"{out.bitrate_mbps} Mbps 超过无线通道上限，已按 {CHANNEL_MAX_MBPS} Mbps 发送"
        )
        out.bitrate_mbps = CHANNEL_MAX_MBPS

    w, h = _size(out, native)
    pixels = w * h
    if pixels * out.fps > PIXEL_BUDGET:
        target = 30 if out.fps > 30 else 24
        if pixels * target > PIXEL_BUDGET:
            target = 24
        if target != out.fps:
            notes.append(f"{w}×{h} 跑不动 {out.fps}fps，已按 {target}fps 发送")
            out.fps = target

    return out, notes


