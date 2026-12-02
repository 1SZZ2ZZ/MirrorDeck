"""简单的会话日志：把关键事件同时写到界面和 %APPDATA%\\MirrorDeck\\logs\\mirror.log。

用户反馈问题时，点「复制日志」把这一段贴出来，比描述现象快得多。
"""
from __future__ import annotations

import threading
import time

from ..paths import log_path

_lock = threading.Lock()
_MAX_BYTES = 2 * 1024 * 1024


def write(tag: str, text: str) -> None:
    text = str(text).replace("\r", " ").replace("\n", " ")
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{tag}] {text}\n"
    with _lock:
        try:
            path = log_path()
            if path.exists() and path.stat().st_size > _MAX_BYTES:
                path.replace(path.with_name("mirror.1.log"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass


def read_tail(lines: int = 300) -> str:
    try:
        with log_path().open("r", encoding="utf-8", errors="replace") as fh:
            data = fh.readlines()
        return "".join(data[-lines:])
    except OSError:
        return ""


def path_str() -> str:
    return str(log_path())
