"""短信 / 相册的数据来源。

同一条数据，两条通道给的东西不一样：
  - 数据线（ADB）：adb shell content query，直接读手机的 ContentProvider
  - 扫码（伴侣通道）：走自研 TCP，让手机 App 自己查完再把结果发回来

界面层只认这里的方法，不再直接碰 adb，否则扫码连上就会去调一个不存在的设备。
"""
from __future__ import annotations

from pathlib import Path

from .adb import PhotoItem, SmsMessage


class AdbMedia:
    kind = "usb"

    def __init__(self, adb, serial: str) -> None:
        self.adb = adb
        self.serial = serial

    def sms_inbox(self, limit: int = 300) -> list[SmsMessage]:
        return self.adb.sms_inbox(self.serial, limit)

    def images(self, limit: int = 60) -> list[PhotoItem]:
        return self.adb.images(self.serial, limit)

    def pull_media(self, item: PhotoItem, cache: Path) -> Path | None:
        return self.adb.pull_media(self.serial, item, cache)


class CompanionMedia:
    """扫码通道：命令发给手机 App，图片按 id 单独取。"""

    kind = "companion"

    def __init__(self, server) -> None:
        self.server = server

    def sms_inbox(self, limit: int = 300) -> list[SmsMessage]:
        msg = self.server.request("sms-list", 15.0, limit=int(limit))
        out: list[SmsMessage] = []
        for r in msg.get("items") or []:
            try:
                out.append(
                    SmsMessage(
                        id=str(r.get("id", "")),
                        address=str(r.get("address") or "未知号码"),
                        body=str(r.get("body") or ""),
                        date=int(r.get("date", 0) or 0),
                        read=bool(r.get("read", True)),
                    )
                )
            except (TypeError, ValueError):
                continue
        return out

    def images(self, limit: int = 60) -> list[PhotoItem]:
        msg = self.server.request("photo-list", 15.0, limit=int(limit))
        out: list[PhotoItem] = []
        for r in msg.get("items") or []:
            try:
                out.append(
                    PhotoItem(
                        id=str(r.get("id", "")),
                        name=str(r.get("name") or "IMG"),
                        size=int(r.get("size", 0) or 0),
                        date=int(r.get("date", 0) or 0),
                        mime=str(r.get("mime") or "image/jpeg"),
                        extra={"bucket": str(r.get("album") or r.get("bucket") or "手机照片")},
                    )
                )
            except (TypeError, ValueError):
                continue
        return out

    def pull_media(self, item: PhotoItem, cache: Path) -> Path | None:
        try:
            path = self.server.fetch_photo(item.id, item.name, cache)
        except Exception:  # 单张失败不该阻断整个网格
            return None
        item.local = str(path)
        return path
