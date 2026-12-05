# -*- mode: python ; coding: utf-8 -*-
"""MirrorDeck PC 端打包：onedir 多文件。

体积上有意做减法：
- 只带 adb 三件套，platform-tools 里 fastboot / sqlite3 / mke2fs 这些一个都不进包；
- scrcpy 目录里重复的 adb 与示例脚本剔掉（程序自己用 ADB 环境变量指过去）；
- Qt 只用 Core / Gui / Widgets，其余模块（QML、Quick、Network、OpenGL、Sql…）全排除。
"""
import os
from pathlib import Path

ROOT = Path(SPECPATH)

from PyInstaller.utils.hooks import collect_data_files, collect_submodules  # noqa: E402

# WinRT 是命名空间包，模块图不会自动扫进去；不显式收集，打包后就弹不出系统通知
winrt_mods = collect_submodules("winrt")
winrt_data = collect_data_files("winrt", include_py_files=True)

KEEP_BIN = ["adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"]
SKIP_SCRCPY = {
    "adb.exe",
    "AdbWinApi.dll",
    "AdbWinUsbApi.dll",
    "scrcpy-noconsole.vbs",
    "open_a_terminal_here.bat",
    "LICENSE.txt",
    "disconnected.png",
}

datas = [(str(ROOT / "bin" / name), "bin") for name in KEEP_BIN]
scrcpy = ROOT / "bin" / "scrcpy"
if scrcpy.exists():
    datas += [
        (str(p), "bin/scrcpy")
        for p in scrcpy.iterdir()
        if p.is_file() and p.name not in SKIP_SCRCPY
    ]
datas.append((str(ROOT / "app" / "ui" / "assets"), "app/ui/assets"))
datas.append((str(ROOT / "app" / "assets"), "app/assets"))

excludes = [
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtDBus",
    "PySide6.QtPrintSupport",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtConcurrent",
    "PIL.ImageFont",
    "PIL.ImageCms",
    "PIL.ImageTk",
    "PIL.ImageQt",
    "ssl",
    "_ssl",
    "tkinter",
    "unittest",
    "pydoc",
    "email",
    "http",
    "xml",
    "sqlite3",
    "multiprocessing",
    "setuptools",
    "pip",
]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas + winrt_data,
    hiddenimports=["qrcode", "qrcode.constants", "soundcard", "numpy"] + winrt_mods,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MirrorDeck",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "app" / "assets" / "mti-cast.ico")
    if (ROOT / "app" / "assets" / "mti-cast.ico").exists()
    else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MirrorDeck",
)
