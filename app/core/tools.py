"""外部依赖定位：adb / scrcpy / ffmpeg。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..paths import bin_dir, project_root

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def run(cmd: list[str], timeout: int = 20, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        input=stdin,
        capture_output=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
        cwd=str(project_root()),
    )


def _first_existing(paths: list[Path]) -> Path | None:
    for p in paths:
        try:
            if p and p.exists() and p.is_file():
                return p
        except OSError:
            continue
    return None


def locate_adb() -> Path | None:
    local = bin_dir() / "adb.exe"
    cands = [local]
    w = shutil.which("adb")
    if w:
        cands.append(Path(w))
    la = os.getenv("LOCALAPPDATA")
    if la:
        cands.append(Path(la) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    cands += [
        Path("C:/platform-tools/adb.exe"),
        Path("D:/platform-tools/adb.exe"),
        project_root() / "bin" / "platform-tools" / "adb.exe",
    ]
    return _first_existing(cands)


def locate_scrcpy() -> Path | None:
    local = bin_dir() / "scrcpy.exe"
    cands = [local, bin_dir() / "scrcpy" / "scrcpy.exe"]
    w = shutil.which("scrcpy")
    if w:
        cands.append(Path(w))
    cands += [
        project_root() / "bin" / "scrcpy-win64" / "scrcpy.exe",
        Path("C:/scrcpy/scrcpy.exe"),
        Path("D:/scrcpy/scrcpy.exe"),
    ]
    return _first_existing(cands)


def locate_ffmpeg() -> Path | None:
    w = shutil.which("ffmpeg")
    if w:
        return Path(w)
    winget = os.getenv("LOCALAPPDATA")
    if winget:
        pkg = Path(winget) / "Microsoft" / "WinGet" / "Packages"
        if pkg.exists():
            for p in pkg.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"):
                return p
    for base in ("C:/ffmpeg/bin/ffmpeg.exe", "D:/ffmpeg/bin/ffmpeg.exe"):
        if Path(base).exists():
            return Path(base)
    return None


def locate_ffplay() -> Path | None:
    w = shutil.which("ffplay")
    if w:
        return Path(w)
    ff = locate_ffmpeg()
    if ff is not None:
        cand = ff.with_name("ffplay.exe")
        if cand.exists():
            return cand
    return None


@dataclass
class ToolStatus:
    adb: Path | None
    scrcpy: Path | None
    ffmpeg: Path | None

    @property
    def ready(self) -> bool:
        return self.adb is not None and self.scrcpy is not None

    def summary(self) -> str:
        if self.adb is None:
            return "未找到 adb，请把 platform-tools 放到 bin 目录"
        if self.scrcpy is None:
            return "未找到 scrcpy，请把 scrcpy 解压到 bin 目录"
        return "组件就绪"


def status() -> ToolStatus:
    return ToolStatus(locate_adb(), locate_scrcpy(), locate_ffmpeg())


_filter_cache: dict[str, bool] = {}


def ffmpeg_has_filter(name: str) -> bool:
    """这台机器上的 ffmpeg 有没有某个滤镜（HDR 映射要用 libplacebo）。"""
    if name in _filter_cache:
        return _filter_cache[name]
    ff = locate_ffmpeg()
    ok = False
    if ff is not None:
        try:
            res = run([str(ff), "-hide_banner", "-filters"], timeout=15)
            text = (res.stdout or b"").decode("utf-8", "ignore")
            ok = f" {name} " in text
        except Exception:
            ok = False
    _filter_cache[name] = ok
    return ok


def open_url(url: str) -> None:
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", url])
    except Exception:
        pass


SCRCPY_RELEASE = "https://github.com/Genymobile/scrcpy/releases/latest"
PLATFORM_TOOLS = "https://developer.android.com/tools/releases/platform-tools"
FFMPEG_BUILD = "https://www.gyan.dev/ffmpeg/builds/"
