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

# 编码器的像素吞吐预算：1080p60 ≈ 1.24 亿像素/秒。
# scrcpy/ADB 走本机数据线，预算放宽到 6 亿，允许 4K60 和原生 90Hz；
# 伴侣通道仍然保守，避免 Wi-Fi 被顶死。
PIXEL_BUDGET = 260_000_000
PIXEL_BUDGET_ADB = 600_000_000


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
    budget = PIXEL_BUDGET_ADB if channel == "adb" else PIXEL_BUDGET

    # 高帧率先保帧率、再保清晰度：这台 CET-AL60 在 1080p/原生尺寸跑 60fps 时，
    # 华为编码器会直接抛 MediaCodec IllegalStateException，画面瞬间卡死。
    # 实测长边 1600 px（约 900p）60fps 能稳定出帧，所以高帧率统一收在这个档。
    if out.fps >= 60 and max(w, h) > 1600:
        notes.append(
            f"{w}×{h} 在 {out.fps}fps 下编码器会卡死，已改用 1600px 长边（约 900p）保帧率"
        )
        out.resolution = "custom"
        out.custom_side = 1600
        w, h = _size(out, native)

    pixels = w * h
    if pixels * out.fps > budget:
        if out.fps >= 60:
            # 仍超预算：优先降分辨率，保住用户要的 60fps。
            for res, rw, rh in (
                ("1080p", 1920, 1080),
                ("720p", 1280, 720),
                ("480p", 854, 480),
            ):
                if rw * rh * out.fps <= budget:
                    notes.append(
                        f"{w}×{h} 放不下 {out.fps}fps，已改用 {res}（{out.fps}fps）"
                    )
                    out.resolution = res
                    w, h = rw, rh
                    break
        pixels = w * h
        if pixels * out.fps > budget:
            target = 30 if out.fps > 30 else 24
            if pixels * target > budget:
                target = 24
            if target != out.fps:
                notes.append(f"{w}×{h} 跑不动 {out.fps}fps，已按 {target}fps 发送")
                out.fps = target

    return out, notes


