"""手机应用图标：USB 通道拿不到图标，就让手机把自己的图标写成 PNG，再 pull 回来缓存。

伴侣通道不经过这里——那种连接下手机直接把图标编进通知 JSON 里。
"""
from __future__ import annotations

import time
from pathlib import Path

from ..paths import config_path

BROADCAST = "com.yingchuang.cast.ICONS"
RECEIVER = "com.yingchuang.cast/.IconReceiver"
REMOTE_DIR = "/sdcard/Android/data/com.yingchuang.cast/files/icons"


def cache_dir() -> Path:
    folder = config_path().parent / "icons"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return folder


def cached(pkg: str) -> Path | None:
    if not pkg or "/" in pkg or ".." in pkg:
        return None
    path = cache_dir() / f"{pkg}.png"
    try:
        return path if path.exists() and path.stat().st_size > 0 else None
    except OSError:
        return None


def fetch(adb, serial: str, pkgs: list[str]) -> dict[str, str]:
    """让手机把缺的图标写出来，再 pull 到本地。返回 {包名: 本地路径}。"""
    want = [p for p in dict.fromkeys(pkgs) if p]
    todo = [p for p in want if not cached(p)]
    if todo:
        arg = ",".join(todo)
        try:
            adb.shell(
                serial,
                f"am broadcast -a {BROADCAST} -n {RECEIVER} --es pkgs '{arg}'",
                timeout=15,
            )
        except Exception:
            return {}
        # 广播是异步的：文件可能还没写完，pull 到 0 字节就再等半秒重来
        for pkg in todo:
            local = cache_dir() / f"{pkg}.png"
            for attempt in range(3):
                try:
                    adb.run(["pull", f"{REMOTE_DIR}/{pkg}.png", str(local)], serial, timeout=20)
                except Exception:
                    pass
                if cached(pkg) is not None:
                    break
                if attempt < 2:
                    time.sleep(0.5)
    out: dict[str, str] = {}
    for pkg in want:
        path = cached(pkg)
        if path is not None:
            out[pkg] = str(path)
    return out
