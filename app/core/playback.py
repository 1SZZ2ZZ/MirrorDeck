"""数据线 / 无线 ADB 通道下的手机播放控制。

扫码通道有长连接，手机每秒主动把播放状态推过来；ADB 通道没有这条通道，
只能反过来查：状态从 dumpsys media_session 里读，操作用系统媒体键去按。
跳转（±10 秒、拖进度条）系统键做不到，改成给手机 App 发一条广播，
让 App 用自己的 MediaController 精确 seek——没装 App 时自动降级为不可用。
"""
from __future__ import annotations

import re

PKG_RE = re.compile(r"^\s*package=(\S+)")
ACTIVE_RE = re.compile(r"^\s*active=(true|false)")
STATE_RE = re.compile(r"state=PlaybackState \{state=(\d+), position=(-?\d+)")
SPEED_RE = re.compile(r"speed=(-?[\d.]+)")
UPDATED_RE = re.compile(r"updated=(\d+)")
META_RE = re.compile(r"^\s*metadata:\s*(.*)$")
DUR_RE = re.compile(r"duration=(\d+)")

ACTION = "com.yingchuang.cast.MEDIA"
COMPONENT = "com.yingchuang.cast/.MediaCmdReceiver"

# 只取需要的几行，否则整份 dumpsys 有几百 KB。
# 末尾再带开机时长（dumpsys 里的 updated 用它），以及当前媒体音量（播放器音量条要用）。
CMD = (
    "dumpsys media_session | grep -E '^ *package=|^ *active=|state=PlaybackState|^ *metadata:'"
    " | head -160; echo UPTIME=$(cut -d' ' -f1 /proc/uptime);"
    " dumpsys audio | sed -n '/^- STREAM_MUSIC:/,/^- STREAM_/p'"
    " | grep -E 'Muted:|Max:|streamVolume:'"
)


class AdbPlayback:
    kind = "adb"

    def __init__(self, adb, serial: str) -> None:
        self.adb = adb
        self.serial = serial

    # ------------------------------------------------------------ 读状态
    def snapshot(self) -> dict | None:
        """返回 {playing, pos, dur, title}；没有可用会话时返回 None。单位毫秒。"""
        try:
            out = self.adb.shell(self.serial, CMD, timeout=10)
        except Exception:
            return None
        return parse(out)

    # ------------------------------------------------------------ 发指令
    def command(self, act: str, sec: int = 0, ratio: float = 0.0) -> bool:
        if act in ("skip", "seek"):
            return self._broadcast(act, sec=sec, ratio=ratio)
        key = {"play_pause": 85, "play": 126, "pause": 127, "next": 87, "prev": 88}.get(act)
        if key is None:
            return False
        try:
            self.adb.shell(self.serial, f"input keyevent {key}", timeout=8)
            return True
        except Exception:
            return False

    def _broadcast(self, act: str, sec: int = 0, ratio: float = 0.0) -> bool:
        args = [f"am broadcast -a {ACTION} -n {COMPONENT}", f"--es act {act}"]
        if sec:
            args.append(f"--ei sec {int(sec)}")
        if ratio:
            args.append(f"--ef ratio {ratio:.3f}")
        try:
            out = self.adb.shell(self.serial, " ".join(args), timeout=12)
        except Exception:
            return False
        return "Broadcast completed" in out


def parse(text: str) -> dict | None:
    """从 dumpsys media_session 里挑出"最该接管"的那个会话。"""
    if not text:
        return None
    uptime = 0.0
    vol_index: int | None = None
    vol_max = 0
    audio_muted = False
    blocks: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.startswith("UPTIME="):
            try:
                uptime = float(line[7:].strip())
            except ValueError:
                uptime = 0.0
            continue
        s = line.strip()
        if s.startswith("streamVolume:"):
            try:
                vol_index = int(s.split(":", 1)[1])
            except ValueError:
                pass
            continue
        if s.startswith("Max:"):
            try:
                vol_max = int(s.split(":", 1)[1].split()[0])
            except (ValueError, IndexError):
                pass
            continue
        if s.startswith("Muted:"):
            audio_muted = s.endswith("true")
            continue
        m = PKG_RE.match(line)
        if m:
            cur = {
                "pkg": m.group(1),
                "active": False,
                "state": None,
                "pos": 0,
                "speed": 1.0,
                "dur": 0,
                "title": "",
                "artist": "",
            }
            blocks.append(cur)
            continue
        if cur is None:
            continue
        m = ACTIVE_RE.match(line)
        if m:
            cur["active"] = m.group(1) == "true"
            continue
        m = STATE_RE.search(line)
        if m:
            cur["state"] = int(m.group(1))
            cur["pos"] = max(0, int(m.group(2)))
            sp = SPEED_RE.search(line)
            if sp:
                cur["speed"] = float(sp.group(1))
            up = UPDATED_RE.search(line)
            if up:
                cur["updated"] = int(up.group(1))
            continue
        m = META_RE.match(line)
        if m:
            raw = m.group(1).strip()
            d = DUR_RE.search(raw)
            if d:
                cur["dur"] = int(d.group(1))
            # description=歌名, 歌手, 专辑；空的是 null
            desc = re.search(r"description=(.*)$", raw)
            if desc:
                parts = [p.strip() for p in desc.group(1).split(",")]
                if parts and parts[0] and parts[0] != "null":
                    cur["title"] = parts[0]
                if len(parts) > 1 and parts[1] and parts[1] != "null":
                    cur["artist"] = parts[1]
    blocks = [b for b in blocks if b["state"] is not None and not b["pkg"].startswith("com.android.server")]
    if not blocks:
        return None

    def rank(b: dict) -> tuple:
        playing = b["state"] == 3
        return (b["dur"] > 0, playing, b["active"], b["dur"])

    best = max(blocks, key=rank)
    pos = best["pos"]
    # dumpsys 给的是"上次更新时的位置"，在播就按速率往前补。
    # updated 和 /proc/uptime 都是开机时长，两者相减才是真正过去的时间。
    if best["state"] == 3 and best.get("updated") and uptime > 0:
        drift = int(uptime * 1000) - int(best["updated"])
        if 0 < drift < 6 * 3600 * 1000:
            pos += int(drift * (best["speed"] or 1.0))
    dur = best["dur"]
    if dur > 0:
        pos = min(pos, dur)
    volume = -1
    if vol_index is not None and vol_max > 0:
        volume = int(round(vol_index * 100 / vol_max))
    return {
        "playing": best["state"] == 3,
        "pos": max(0, pos),
        "dur": dur,
        "paused": best["state"] == 2,
        "title": best["title"],
        "artist": best.get("artist", ""),
        "app": app_label(best["pkg"]),
        "pkg": best["pkg"],
        "volume": volume,
        "muted": audio_muted or volume == 0,
    }


def app_label(pkg: str) -> str:
    try:
        from .notify import APP_NAMES

        if pkg in APP_NAMES:
            return APP_NAMES[pkg]
    except Exception:
        pass
    return pkg.split(".")[-1].capitalize()
