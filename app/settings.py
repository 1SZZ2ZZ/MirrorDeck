"""配置持久化：投屏参数、权限开关、水印、已配对设备历史。"""
from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass, field, asdict
from typing import Any

from .constants import DEFAULT_HD, PERMISSION_ITEMS
from .core.cinema import CinemaConfig
from .paths import config_path, default_picture_dir, default_transfer_dir, default_video_dir


def _pc_name() -> str:
    try:
        return socket.gethostname() or "本机"
    except Exception:
        return "本机"


@dataclass
class HDConfig:
    resolution: str = DEFAULT_HD["resolution"]
    custom_side: int = DEFAULT_HD["custom_side"]
    fps: int = DEFAULT_HD["fps"]
    bitrate_mbps: int = DEFAULT_HD["bitrate_mbps"]
    codec: str = DEFAULT_HD["codec"]
    remember: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "HDConfig":
        c = cls()
        if not isinstance(d, dict):
            return c
        c.resolution = str(d.get("resolution", c.resolution))
        try:
            c.custom_side = int(d.get("custom_side", c.custom_side))
        except (TypeError, ValueError):
            pass
        try:
            c.fps = int(d.get("fps", c.fps))
        except (TypeError, ValueError):
            pass
        try:
            c.bitrate_mbps = int(d.get("bitrate_mbps", c.bitrate_mbps))
        except (TypeError, ValueError):
            pass
        c.codec = str(d.get("codec", c.codec))
        c.remember = bool(d.get("remember", True))
        return c


@dataclass
class Watermark:
    enabled: bool = False
    text: str = "MirrorDeck · 内部资料"
    position: str = "br"
    opacity: int = 55
    size: int = 15
    burn: bool = True  # 烧录进录制与快照

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Watermark":
        w = cls()
        if not isinstance(d, dict):
            return w
        w.enabled = bool(d.get("enabled", w.enabled))
        w.text = str(d.get("text", w.text))[:80]
        w.position = str(d.get("position", w.position))
        try:
            w.opacity = max(10, min(100, int(d.get("opacity", w.opacity))))
            w.size = max(9, min(48, int(d.get("size", w.size))))
        except (TypeError, ValueError):
            pass
        w.burn = bool(d.get("burn", w.burn))
        return w


@dataclass
class DeviceRecord:
    name: str
    serial: str
    kind: str = "usb"  # usb / wifi / companion
    model: str = ""
    ip: str = ""
    last_seen: float = field(default_factory=time.time)
    count: int = 1

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DeviceRecord":
        r = cls(name=str(d.get("name", "未知设备")), serial=str(d.get("serial", "")))
        r.kind = str(d.get("kind", "usb"))
        r.model = str(d.get("model", ""))
        r.ip = str(d.get("ip", ""))
        try:
            r.last_seen = float(d.get("last_seen", time.time()))
        except (TypeError, ValueError):
            pass
        try:
            r.count = int(d.get("count", 1))
        except (TypeError, ValueError):
            pass
        return r

    def last_seen_text(self) -> str:
        delta = time.time() - self.last_seen
        if delta < 90:
            return "刚刚"
        if delta < 3600:
            return f"{int(delta // 60)} 分钟前"
        if delta < 86400:
            return f"{int(delta // 3600)} 小时前"
        if delta < 86400 * 7:
            return f"{int(delta // 86400)} 天前"
        return time.strftime("%Y-%m-%d", time.localtime(self.last_seen))


class Config:
    """全局单例配置，读写 JSON。"""

    # 3：把旧默认（1080p · 30fps · 16Mbps）升到原生 · 32Mbps，见 _migrate_quality
    CONFIG_VERSION = 3

    def __init__(self) -> None:
        self.hd = HDConfig()
        self.config_version = 0
        self.hd_migrated = False
        self.watermark = Watermark()
        self.cinema = CinemaConfig()
        self.permissions: dict[str, bool] = {item["key"]: True for item in PERMISSION_ITEMS}
        self.permissions["sms"] = False
        self.permissions["gallery"] = False
        self.history: list[DeviceRecord] = []
        self.server_port: int = 8788
        self.pc_name: str = _pc_name()
        self.audio_volume: int = 80
        self.record_dir: str = str(default_video_dir())
        self.picture_dir: str = str(default_picture_dir())
        self.transfer_dir: str = str(default_transfer_dir())
        self.embed_window: bool = True
        self.float_window: bool = True
        self.auto_reconnect: bool = True
        self.notify_toast: bool = True
        self.notify_rules: dict[str, str] = {}
        self.last_serial: str = ""
        self.show_stats: bool = True
        self.load()

    # ------------------------------------------------------------------ io
    def load(self) -> None:
        p = config_path()
        if not p.exists():
            self.save()
            return
        try:
            raw: dict[str, Any] = json.loads(p.read_text("utf-8"))
        except Exception:
            return
        self.hd = HDConfig.from_dict(raw.get("hd", {}))
        try:
            self.config_version = int(raw.get("config_version", 0) or 0)
        except (TypeError, ValueError):
            self.config_version = 0
        self._migrate_quality()
        self.watermark = Watermark.from_dict(raw.get("watermark", {}))
        self.cinema = CinemaConfig.from_dict(raw.get("cinema", {}))
        perms = raw.get("permissions", {})
        if isinstance(perms, dict):
            for k, v in perms.items():
                if k in self.permissions:
                    self.permissions[k] = bool(v)
        hist = raw.get("history", [])
        if isinstance(hist, list):
            self.history = [DeviceRecord.from_dict(x) for x in hist if isinstance(x, dict)]
        self.server_port = int(raw.get("server_port", self.server_port) or 8788)
        self.pc_name = str(raw.get("pc_name", self.pc_name) or self.pc_name)
        self.audio_volume = int(raw.get("audio_volume", self.audio_volume) or 0)
        self.record_dir = str(raw.get("record_dir", self.record_dir) or self.record_dir)
        self.picture_dir = str(raw.get("picture_dir", self.picture_dir) or self.picture_dir)
        self.transfer_dir = str(raw.get("transfer_dir", self.transfer_dir) or self.transfer_dir)
        self.embed_window = bool(raw.get("embed_window", True))
        self.float_window = bool(raw.get("float_window", True))
        self.auto_reconnect = bool(raw.get("auto_reconnect", True))
        self.notify_toast = bool(raw.get("notify_toast", True))
        rules = raw.get("notify_rules", {})
        if isinstance(rules, dict):
            self.notify_rules = {
                str(k): str(v)
                for k, v in rules.items()
                if k and str(v) in ("show", "quiet", "hidden")
            }
        self.last_serial = str(raw.get("last_serial", "") or "")
        self.show_stats = bool(raw.get("show_stats", True))

    def save(self) -> None:
        data = {
            "config_version": self.CONFIG_VERSION,
            "hd": self.hd.to_dict(),
            "watermark": self.watermark.to_dict(),
            "cinema": self.cinema.to_dict(),
            "permissions": self.permissions,
            "history": [r.to_dict() for r in self.history],
            "server_port": self.server_port,
            "pc_name": self.pc_name,
            "audio_volume": self.audio_volume,
            "record_dir": self.record_dir,
            "picture_dir": self.picture_dir,
            "transfer_dir": self.transfer_dir,
            "embed_window": self.embed_window,
            "float_window": self.float_window,
            "auto_reconnect": self.auto_reconnect,
            "notify_toast": self.notify_toast,
            "notify_rules": self.notify_rules,
            "last_serial": self.last_serial,
            "show_stats": self.show_stats,
        }
        try:
            config_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------- 画质迁移
    def _migrate_quality(self) -> None:
        """老配置的默认档是 1080p/16Mbps，原生分辨率一上来就被砍到 866×1920。

        只搬"一帧都没改过"的旧默认（1080p + 16Mbps + ≤30fps），
        用户自己选过的档位原样保留。
        """
        self.config_version = self.config_version or 0
        if self.config_version >= self.CONFIG_VERSION:
            return
        if (
            self.hd.resolution == "1080p"
            and self.hd.bitrate_mbps <= 16
            and self.hd.fps <= 30
        ):
            self.hd.resolution = DEFAULT_HD["resolution"]
            self.hd.bitrate_mbps = DEFAULT_HD["bitrate_mbps"]
            self.hd_migrated = True
        self.config_version = self.CONFIG_VERSION

    # ------------------------------------------------------------- history
    def touch_device(self, serial: str, name: str, kind: str, model: str = "", ip: str = "") -> None:
        if not serial:
            return
        for rec in self.history:
            if rec.serial == serial:
                rec.name = name or rec.name
                rec.kind = kind
                rec.model = model or rec.model
                rec.ip = ip or rec.ip
                rec.last_seen = time.time()
                rec.count += 1
                break
        else:
            self.history.insert(0, DeviceRecord(name=name or "未知设备", serial=serial, kind=kind, model=model, ip=ip))
        self.history.sort(key=lambda r: r.last_seen, reverse=True)
        self.history = self.history[:20]
        self.save()

    def forget_device(self, serial: str) -> None:
        self.history = [r for r in self.history if r.serial != serial]
        self.save()

    def perm(self, key: str) -> bool:
        return bool(self.permissions.get(key, False))

    def set_perm(self, key: str, value: bool) -> None:
        self.permissions[key] = bool(value)
        self.save()


CFG = Config()
