"""ADB 封装：设备枚举、有线/无线连接、短信与相册读取、文件收发。"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import tools


@dataclass
class Device:
    serial: str
    state: str = "device"
    model: str = ""
    product: str = ""
    transport_id: str = ""

    @property
    def is_wireless(self) -> bool:
        return ":" in self.serial

    @property
    def kind(self) -> str:
        return "wifi" if self.is_wireless else "usb"

    @property
    def display_name(self) -> str:
        name = self.model.replace("_", " ").strip() if self.model else self.serial
        return name

    @property
    def ip(self) -> str:
        return self.serial.split(":")[0] if self.is_wireless else ""


@dataclass
class SmsMessage:
    id: str
    address: str
    body: str
    date: int
    read: bool = True

    @property
    def time_text(self) -> str:
        try:
            return time.strftime("%m-%d %H:%M", time.localtime(self.date / 1000))
        except (ValueError, OSError):
            return ""


@dataclass
class PhotoItem:
    id: str
    name: str
    size: int
    date: int
    mime: str = "image/jpeg"
    path: str = ""
    local: str = ""
    thumb_failed: bool = False
    extra: dict = field(default_factory=dict)


class AdbError(RuntimeError):
    pass


class Adb:
    def __init__(self) -> None:
        self.exe = tools.locate_adb()

    # ------------------------------------------------------------- basics
    def available(self) -> bool:
        return self.exe is not None

    def _cmd(self, args: list[str], serial: str | None) -> list[str]:
        if not self.exe:
            raise AdbError("未找到 adb 可执行文件")
        cmd = [str(self.exe)]
        if serial:
            cmd += ["-s", serial]
        return cmd + args

    def run(self, args: list[str], serial: str | None = None, timeout: int = 25, binary: bool = False):
        proc = tools.run(self._cmd(args, serial), timeout=timeout)
        out = proc.stdout if binary else proc.stdout.decode("utf-8", "replace")
        err = proc.stderr.decode("utf-8", "replace")
        return proc.returncode, out, err

    def shell(self, serial: str, cmd: str, timeout: int = 25) -> str:
        rc, out, err = self.run(["shell", cmd], serial, timeout)
        if rc != 0 and not out:
            raise AdbError(err.strip() or f"adb shell 失败：{cmd[:60]}")
        return out

    # ------------------------------------------------------------ devices
    def devices(self) -> list[Device]:
        if not self.exe:
            return []
        try:
            rc, out, _ = self.run(["devices", "-l"], timeout=8)
        except Exception:
            return []
        if rc != 0:
            return []
        items: list[Device] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line and "  " not in line:
                continue
            parts = re.split(r"\s+", line)
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            d = Device(serial=serial, state=state)
            for token in parts[2:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    if k == "model":
                        d.model = v
                    elif k == "product":
                        d.product = v
                    elif k == "transport_id":
                        d.transport_id = v
            if state in ("device", "offline", "unauthorized"):
                items.append(d)
        items.sort(key=lambda d: (d.state != "device", d.is_wireless))
        return items

    def first_ready(self) -> Device | None:
        for d in self.devices():
            if d.state == "device":
                return d
        return None

    def connect(self, host: str, port: int = 5555) -> tuple[bool, str]:
        host = host.strip()
        addr = host if ":" in host else f"{host}:{port}"
        rc, out, err = self.run(["connect", addr], timeout=12)
        text = (out + err).strip()
        ok = rc == 0 and ("connected" in text and "cannot" not in text and "failed" not in text)
        return ok, text or ("连接成功" if ok else "连接失败")

    def disconnect(self, addr: str) -> None:
        try:
            self.run(["disconnect", addr], timeout=8)
        except Exception:
            pass

    def pair(self, addr: str, code: str) -> tuple[bool, str]:
        try:
            proc = tools.run([str(self.exe), "pair", addr, code], timeout=25)
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
        text = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
        return proc.returncode == 0 and "Successfully paired" in text, text

    def enable_tcpip(self, serial: str, port: int = 5555) -> tuple[bool, str]:
        try:
            rc, out, err = self.run(["tcpip", str(port)], serial, timeout=15)
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
        text = (out + err).strip()
        return rc == 0, text

    def wifi_ip(self, serial: str) -> str:
        for cmd in ("ip route", "ip addr show wlan0"):
            try:
                out = self.shell(serial, cmd, timeout=8)
            except AdbError:
                continue
            m = re.search(r"src (\d+\.\d+\.\d+\.\d+)", out)
            if m:
                return m.group(1)
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            if m and not m.group(1).startswith("127."):
                return m.group(1)
        return ""

    def screen_size(self, serial: str) -> tuple[int, int] | None:
        """当前屏幕尺寸（已算上旋转）。

        走 dumpsys 里的 cur=，因为它会随手机横竖屏变化；
        `wm size` 只会返回固定的 override 尺寸，判断不出追剧时横过来了。
        """
        try:
            out = self.shell(serial, 'dumpsys window displays | grep -m1 "cur="', timeout=8)
        except AdbError:
            return None
        m = re.search(r"cur=(\d+)x(\d+)", out or "")
        if not m:
            return None
        w, h = int(m.group(1)), int(m.group(2))
        return (w, h) if w > 0 and h > 0 else None

    def device_info(self, serial: str) -> dict:
        info: dict[str, str] = {}
        for key, prop in (
            ("brand", "ro.product.brand"),
            ("model", "ro.product.model"),
            ("android", "ro.build.version.release"),
            ("sdk", "ro.build.version.sdk"),
        ):
            try:
                info[key] = self.shell(serial, f"getprop {prop}", timeout=6).strip()
            except AdbError:
                info[key] = ""
        try:
            battery = self.shell(serial, "dumpsys battery", timeout=8)
            m = re.search(r"level:\s*(\d+)", battery)
            info["battery"] = m.group(1) if m else ""
            info["charging"] = "1" if re.search(r"status:\s*2", battery) else "0"
        except AdbError:
            info["battery"] = ""
        return info

    # ------------------------------------------------------------ content
    def _query(self, serial: str, uri: str, projection: list[str], sort: str = "", limit: int = 0) -> list[dict]:
        cols = ":".join(projection)
        cmd = f'content query --uri {uri} --projection {cols}'
        if sort:
            cmd += f' --sort "{sort}"'
        out = self.shell(serial, cmd, timeout=30)
        rows = _parse_content_rows(out)
        return rows[:limit] if limit else rows

    def sms_inbox(self, serial: str, limit: int = 200) -> list[SmsMessage]:
        rows = self._query(
            serial,
            "content://sms/inbox",
            ["_id", "address", "body", "date", "read"],
            sort="date DESC",
            limit=limit,
        )
        result: list[SmsMessage] = []
        for r in rows:
            try:
                result.append(
                    SmsMessage(
                        id=str(r.get("_id", "")),
                        address=str(r.get("address", "未知号码")),
                        body=str(r.get("body", "")).replace("\\n", "\n"),
                        date=int(r.get("date", "0") or 0),
                        read=str(r.get("read", "1")) in ("1", "true"),
                    )
                )
            except ValueError:
                continue
        return result

    def sms_thread(self, serial: str, address: str, limit: int = 200) -> list[SmsMessage]:
        safe = address.replace("'", "")
        out = self.shell(
            serial,
            f'content query --uri content://sms --projection _id:address:body:date:type '
            f'--where "address=\'{safe}\'" --sort "date ASC"',
            timeout=30,
        )
        msgs: list[SmsMessage] = []
        for r in _parse_content_rows(out)[:limit]:
            try:
                msgs.append(
                    SmsMessage(
                        id=str(r.get("_id", "")),
                        address=str(r.get("address", address)),
                        body=str(r.get("body", "")),
                        date=int(r.get("date", "0") or 0),
                        read=str(r.get("type", "1")) != "1",
                    )
                )
            except ValueError:
                continue
        return msgs

    def images(self, serial: str, limit: int = 60) -> list[PhotoItem]:
        rows = self._query(
            serial,
            "content://media/external/images/media",
            [
                "_id",
                "_display_name",
                "_size",
                "date_modified",
                "mime_type",
                "_data",
                "bucket_id",
                "bucket_display_name",
            ],
            sort="date_modified DESC",
            limit=limit,
        )
        items: list[PhotoItem] = []
        for r in rows:
            try:
                bucket = str(r.get("bucket_display_name") or "").strip() or "手机照片"
                items.append(
                    PhotoItem(
                        id=str(r.get("_id", "")),
                        name=str(r.get("_display_name", "IMG")),
                        size=int(r.get("_size", "0") or 0),
                        date=int(r.get("date_modified", "0") or 0),
                        mime=str(r.get("mime_type", "image/jpeg")),
                        path=str(r.get("_data", "")),
                        extra={
                            "bucket_id": str(r.get("bucket_id") or ""),
                            "bucket": bucket,
                        },
                    )
                )
            except ValueError:
                continue
        return items

    def pull_media(self, serial: str, item: PhotoItem, cache_dir: Path) -> Path | None:
        """把一张相册图片取到本地缓存。优先走文件路径，失败回退 content read。"""
        cache_dir.mkdir(parents=True, exist_ok=True)
        target = cache_dir / f"{item.id}_{_safe_name(item.name)}"
        if target.exists() and target.stat().st_size > 0:
            item.local = str(target)
            return target
        if item.path:
            rc, _, _ = self.run(["pull", item.path, str(target)], serial, timeout=120)
            if rc == 0 and target.exists() and target.stat().st_size > 0:
                item.local = str(target)
                return target
        try:
            proc = tools.run(
                self._cmd(
                    ["exec-out", "content", "read", "--uri", f"content://media/external/images/media/{item.id}"],
                    serial,
                ),
                timeout=120,
            )
        except Exception:
            return None
        if proc.returncode == 0 and proc.stdout:
            target.write_bytes(proc.stdout)
            item.local = str(target)
            return target
        return None

    # -------------------------------------------------------------- files
    def list_dir(self, serial: str, remote: str = "/sdcard/Download") -> list[dict]:
        out = self.shell(serial, f'ls -l "{remote}" 2>/dev/null', timeout=20)
        items: list[dict] = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 6 or line.startswith("total"):
                continue
            perm, size, name = parts[0], parts[4], " ".join(parts[6:]) if len(parts) > 6 else parts[-1]
            if name in (".", ".."):
                continue
            try:
                size_i = int(size)
            except ValueError:
                continue
            items.append(
                {
                    "name": name,
                    "size": size_i,
                    "dir": perm.startswith("d"),
                    "path": f"{remote.rstrip('/')}/{name}",
                }
            )
        items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
        return items

    def push(self, serial: str, local: Path, remote_dir: str = "/sdcard/Download") -> tuple[bool, str]:
        if serial.startswith("companion:"):
            # 伴侣通道不是 adb 设备，硬塞给 adb -s 会报 unknown host service。
            return False, "伴侣通道不支持 adb 文件传输"
        rc, out, err = self.run(["push", str(local), f"{remote_dir}/"], serial, timeout=1800)
        return rc == 0, (out + err).strip()

    def pull(self, serial: str, remote: str, local_dir: Path) -> tuple[bool, str]:
        if serial.startswith("companion:"):
            return False, "伴侣通道不支持 adb 文件传输"
        local_dir.mkdir(parents=True, exist_ok=True)
        rc, out, err = self.run(["pull", remote, str(local_dir)], serial, timeout=1800)
        return rc == 0, (out + err).strip()

    def delete_media(self, serial: str, ids: list[str]) -> tuple[list[str], str]:
        """删除手机会媒体库里的图片；返回 (实际删除的 id, 最后一条错误)。"""
        done: list[str] = []
        last_error = ""
        for image_id in ids:
            image_id = str(image_id).strip()
            if not image_id:
                continue
            uri = f"content://media/external/images/media/{image_id}"
            rc, out, err = self.run(
                ["shell", "content", "delete", "--uri", uri], serial, timeout=25
            )
            text = (out + err).strip()
            # content delete 会打印 "Deleted 0 rows"；只看退出码会把已不存在的照片
            # 当成删除成功，网格就会先消失、刷新后又回来。
            if rc == 0 and "Deleted 0" not in text:
                done.append(image_id)
            elif text:
                last_error = text
        return done, last_error

    def screencap(self, serial: str) -> bytes | None:
        try:
            proc = tools.run(self._cmd(["exec-out", "screencap", "-p"], serial), timeout=30)
        except Exception:
            return None
        if proc.returncode == 0 and proc.stdout[:8] == b"\x89PNG\r\n\x1a\n":
            return proc.stdout
        return None


def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "image"


def _parse_content_rows(text: str) -> list[dict]:
    """解析 `adb shell content query` 的 Row: 输出，值里可能含逗号与换行。"""
    rows: list[dict] = []
    if not text:
        return rows
    blocks = re.split(r"(?m)^Row:\s*\d+\s*", text)
    for block in blocks[1:]:
        block = block.strip()
        if not block:
            continue
        data: dict[str, str] = {}
        for m in re.finditer(r"(\w+)=(.*?)(?=,\s\w+=|\s*$)", block, re.S):
            data[m.group(1)] = m.group(2).strip()
        if data:
            rows.append(data)
    return rows


ADB = Adb()
