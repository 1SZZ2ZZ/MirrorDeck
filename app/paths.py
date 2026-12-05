"""应用路径与目录约定。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "MirrorDeck"
APP_ID = "MirrorDeck"
VERSION = "1.7.8"


def project_root() -> Path:
    """源码跑时是仓库根；打包后是 PyInstaller 的解包目录（bin 在里面）。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


def bin_dir() -> Path:
    return project_root() / "bin"


def appdata_dir() -> Path:
    base = os.getenv("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return appdata_dir() / "config.json"


def log_path() -> Path:
    p = appdata_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p / "mirror.log"


def _ensure(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_video_dir() -> Path:
    base = Path(os.getenv("USERPROFILE") or Path.home())
    return _ensure(base / "Videos" / "MirrorDeck")


def default_picture_dir() -> Path:
    base = Path(os.getenv("USERPROFILE") or Path.home())
    return _ensure(base / "Pictures" / "MirrorDeck")


def default_transfer_dir() -> Path:
    base = Path(os.getenv("USERPROFILE") or Path.home())
    return _ensure(base / "Downloads" / "MirrorDeck")


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
