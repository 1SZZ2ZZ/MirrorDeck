"""打包后瘦身：删掉这套程序根本不会加载的东西。

PyInstaller 会把 Qt 的软件 OpenGL、翻译包、Pillow 的 AVIF 解码器统统塞进来，
再加一份 scrcpy 的 DLL 副本（scrcpy 自己目录里已经有了）。这些加起来能省 50MB 上下。
删之前每一项都是「确定用不到」的，删完跑一遍启动自检。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

# 相对 _internal 的路径，支持通配
DROP = [
    # Qt 的软件 OpenGL 回退：纯 QPainter 界面用不上
    "PySide6/opengl32sw.dll",
    # Qt 自带的翻译包（界面是中文写死的，不走 Qt 翻译）
    "PySide6/translations",
    # 已排除模块残留的 DLL
    # QtNetwork 是必需依赖：app/main.py 用 QLocalServer 做单实例，PyInstaller
    # 不会因为“只是间接用到”就提示，删掉后双击直接 ImportError: QtNetwork。
    # 图标只有 .ico/.png，QtSvg 和 svg 插件都不需要。
    "PySide6/Qt6Pdf.dll",
    "PySide6/Qt6Qml.dll",
    "PySide6/Qt6Quick.dll",
    "PySide6/Qt6Svg.dll",
    "PySide6/plugins/iconengines",
    "PySide6/plugins/imageformats/qsvg.dll",
    # 程序没有 HTTPS / TLS，只走本地 TCP/UDP 和 QLocalServer；
    # 去掉 Qt 的 OpenSSL 后端和 libssl，libcrypto 仍留给 hashlib。
    "PySide6/plugins/tls",
    "libssl-3-x64.dll",
    "_ssl.pyd",
    # Pillow 只做文档扫描，不用字体、色彩管理和 Tk 绑定
    "PIL/_avif*.pyd",
    "PIL/_webp*.pyd",
    "PIL/_imagingft*.pyd",
    "PIL/_imagingcms*.pyd",
    "PIL/_imagingtk*.pyd",
    # 图片格式插件：只留 ico/jpeg，其余删
    "PySide6/plugins/imageformats/qgif.dll",
    "PySide6/plugins/imageformats/qtiff.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/imageformats/qpdf.dll",
    "PySide6/plugins/imageformats/qavif.dll",
    "PySide6/plugins/imageformats/qjp2.dll",
    # 平台插件只留 windows
    "PySide6/plugins/platforms/qminimal.dll",
    "PySide6/plugins/platforms/qoffscreen.dll",
    "PySide6/plugins/platforms/qdirect2d.dll",
    # Qt 的触控/网络信息插件，桌面投屏用不到
    "PySide6/plugins/generic",
    "PySide6/plugins/networkinformation",
    # 没装 pywin32，这个目录是误收集
    "pywin32_system32",
    # scrcpy 的依赖 DLL 在 _internal 根上多留了一份，scrcpy.exe 用自己目录里的那份
    "avcodec-*.dll",
    "avformat-*.dll",
    "avutil-*.dll",
    "swresample-*.dll",
    "SDL3.dll",
]


def drop_one(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_dir():
        size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        shutil.rmtree(path, ignore_errors=True)
        return size
    size = path.stat().st_size
    try:
        path.unlink()
    except OSError:
        return 0
    return size


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/pc/MirrorDeck")
    internal = root / "_internal"
    if not internal.is_dir():
        print(f"找不到 {internal}，先跑 PyInstaller")
        return 1
    before = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    saved = 0
    for pattern in DROP:
        for target in internal.glob(pattern):
            got = drop_one(target)
            if got:
                saved += got
    after = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    print(f"瘦身 {saved / 1048576:.1f} MB：{before / 1048576:.1f} MB -> {after / 1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
