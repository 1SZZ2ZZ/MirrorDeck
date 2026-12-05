"""可选：用 UPX 压 numpy 的 OpenBLAS DLL。

numpy 的 Windows wheel 自带一份 19MB 左右的 OpenBLAS，压缩包里它占的体积
比 Qt 的任何一个 DLL 都大。这个 DLL 没有 CFG，UPX 可以安全压缩到 4MB 上下；
只压这一颗，不碰 Qt / exe / adb，避免杀软误报和启动问题。

机器上没有 UPX 时直接跳过，不影响正常打包。可以传第二个参数指定 upx.exe，
或用环境变量 MIRRORDECK_UPX（不要用 UPX，UPX 会把它当成自己的参数）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def _find_upx(explicit: str | None) -> str | None:
    for candidate in (explicit, os.environ.get("MIRRORDECK_UPX"), shutil.which("upx")):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/pc/MirrorDeck")
    explicit = sys.argv[2] if len(sys.argv) > 2 else None
    internal = root / "_internal"
    libs = internal / "numpy.libs"
    if not libs.is_dir():
        print("没有 numpy.libs，跳过 UPX")
        return 0

    upx = _find_upx(explicit)
    if upx is None:
        print("未找到 upx，跳过 OpenBLAS 压缩（不影响打包）")
        return 0

    targets = sorted(
        set(libs.glob("libscipy_openblas*.dll")) | set(libs.glob("libopenblas*.dll")),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not targets:
        print("没有找到 OpenBLAS DLL，跳过")
        return 0

    for target in targets:
        before = target.stat().st_size
        if before < 5 * 1048576:
            continue
        result = subprocess.run(
            [upx, "--best", "--quiet", str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            print(f"UPX 跳过 {target.name}：{result.stderr.strip() or result.stdout.strip()}")
            continue
        after = target.stat().st_size
        print(
            f"UPX {target.name}：{before / 1048576:.1f} MB -> "
            f"{after / 1048576:.1f} MB"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
