"""投屏参数预设：选项、默认值、说明文案集中在此，UI 与引擎共用。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Option:
    value: object
    label: str
    desc: str
    is_default: bool = False


RESOLUTIONS: tuple[Option, ...] = (
    Option("native", "原生", "与手机屏幕 1:1，文字和字幕最锐利；USB 或 5GHz Wi-Fi 用这个。", True),
    Option("1080p", "1080p", "长边限制 1920 px。带宽吃紧时退这一档，文字会略软。", False),
    Option("720p", "720p", "长边限制 1280 px。网络一般或电脑配置较低时更稳，文字明显发软。", False),
    Option("480p", "480p", "长边限制 854 px。弱网、远程或只做监控示意时使用。", False),
    Option("custom", "自定义", "手动指定长边像素（320 – 2160）。", False),
)

FRAMERATES: tuple[Option, ...] = (
    Option(60, "60 fps", "画面最顺滑，适合游戏与视频；带宽与发热明显上升。", False),
    Option(30, "30 fps", "日常操作、演示、办公的标准选择，动作与拖影平衡。", True),
    Option(24, "24 fps", "接近影视帧率，静态内容几乎无差别，带宽略低。", False),
    Option(15, "15 fps", "低带宽保底，仅适合看文档、读文字。", False),
)

BITRATES: tuple[Option, ...] = (
    Option(2, "2 Mbps", "仅够 480p 文字类画面，动作会明显糊。", False),
    Option(4, "4 Mbps", "720p 轻量场景，弱网可用。", False),
    Option(8, "8 Mbps", "720p60 / 1080p30 入门码率，细节会丢。", False),
    Option(16, "16 Mbps", "1080p30 的旧默认档；原生分辨率下偏紧，文字边缘会发虚。", False),
    Option(24, "24 Mbps", "1080p60 或小尺寸原生屏的起步档。", False),
    Option(32, "32 Mbps", "原生分辨率 30fps 的推荐档，也是现在的默认值。", True),
    Option(50, "50 Mbps", "近无损，需要千兆局域网或数据线；画面最实。", False),
)

CODECS: tuple[Option, ...] = (
    Option("h264", "H.264", "兼容性最好，几乎所有设备硬解；同画质体积略大。", True),
    Option("h265", "H.265", "同画质约省 30% 带宽，需要手机与电脑都支持 HEVC 硬解。", False),
    Option("av1", "AV1", "压缩率最高，仅较新机型支持硬件编码，兼容性最差。", False),
)

POSITIONS: tuple[Option, ...] = (
    Option("tl", "左上", "左上角", False),
    Option("tr", "右上", "右上角", False),
    Option("bl", "左下", "左下角", False),
    Option("br", "右下", "右下角", True),
)

PERMISSION_ITEMS: tuple[dict, ...] = (
    {
        "key": "control",
        "name": "反向控制",
        "desc": "允许用鼠标键盘操作手机（通过 ADB 注入触摸与按键，无需 root）。",
    },
    {
        "key": "audio",
        "name": "音频转发",
        "desc": "把手机正在播放的声音送到电脑播放。手机关静音时依然有效。",
    },
    {
        "key": "clipboard",
        "name": "剪贴板同步",
        "desc": "电脑与手机剪贴板双向同步，复制即同步，可关闭。",
    },
    {
        "key": "sms",
        "name": "短信读取",
        "desc": "在电脑端浏览手机短信并复制验证码，仅本地读取，不上传。",
    },
    {
        "key": "gallery",
        "name": "相册访问",
        "desc": "在电脑端浏览手机相册缩略图，选中后可传输到电脑。",
    },
)

BITRATE_HINT = {
    480: "建议 4 – 8 Mbps",
    720: "建议 8 – 16 Mbps",
    1080: "建议 16 – 32 Mbps",
    1440: "建议 24 – 40 Mbps",
    2160: "建议 40 – 50 Mbps",
}

DEFAULT_HD = {
    "resolution": "native",
    "custom_side": 1440,
    "fps": 30,
    "bitrate_mbps": 32,
    "codec": "h264",
}


def recommend_bitrate(width: int, height: int, fps: int = 30, max_mbps: int = 50) -> int:
    """按像素吞吐推荐码率：约 0.30 bit/像素/帧，再向上取到常见档位。

    H.264 在 0.25 bit/px 以下时，滚动文字和字幕边缘就开始发虚；
    原生分辨率如果还按 1080p 的 16 Mbps 发，等于把清晰度白白扔掉。
    """
    w, h = max(1, int(width)), max(1, int(height))
    need = w * h * max(1, int(fps)) * 0.30 / 1_000_000
    for step in (8, 16, 24, 32, 50):
        if need <= step:
            return min(step, max_mbps)
    return max_mbps


def max_side_of(resolution: str, custom_side: int = 1440) -> int:
    return {
        "native": 0,
        "1080p": 1920,
        "720p": 1280,
        "480p": 854,
        "custom": max(320, min(2160, int(custom_side or 1440))),
    }.get(resolution, 1920)


def label_of(options: tuple[Option, ...], value: object) -> str:
    for o in options:
        if o.value == value:
            return o.label
    return str(value)


def estimate_storage(mbps: int, minutes: int = 60) -> float:
    """按码率估算每小时的录像体积（GB）。"""
    return mbps * 3600.0 / 8.0 / 1024.0


def hd_summary(hd: dict) -> str:
    res = hd.get("resolution", "1080p")
    res_label = res if res != "native" else "原生"
    if res == "custom":
        res_label = f"{hd.get('custom_side', 1440)}p"
    return " · ".join(
        [
            res_label,
            f"{hd.get('fps', 30)}fps",
            f"{hd.get('bitrate_mbps', 16)} Mbps",
            label_of(CODECS, hd.get("codec", "h264")),
        ]
    )
