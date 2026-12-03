r"""Windows 系统通知（WinRT Toast）。

手机通知除了留在首页的卡片里，也要像别的桌面程序一样弹到 Windows 通知中心：
- 参照参考项目：注册一个 AppUserModelID（HKCU\Software\Classes\AppUserModelID），
  非打包程序靠它才能在通知里显示自己的名字和图标；
- 每条通知带手机应用的图标（appLogoOverride）、正文和「微信 · CET-AL60」这行来源；
- 点一下通知就把窗口叫到前面。

WinRT 走不通（系统太旧、依赖没打进去）时 post() 返回 False，由调用方退回托盘气泡。
"""
from __future__ import annotations

import hashlib
import os
import time
import winreg
from pathlib import Path

from PySide6.QtCore import QObject, Signal

AUMID = "MirrorDeck.Studio"  # 和 main.py 给任务栏的那个 ID 保持一致
DISPLAY_NAME = "MirrorDeck"

_app_icon: str = ""
_notifier = None
_ready = False
_error = ""


class _Signals(QObject):
    activated = Signal(str)


signals = _Signals()
# 每条 toast 的点击回调都挂在对象上，对象被回收回调就没了，所以留一份
_alive: list = []


def _register(icon: str) -> None:
    key = winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER,
        rf"Software\Classes\AppUserModelId\{AUMID}",
        0,
        winreg.KEY_WRITE,
    )
    try:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, DISPLAY_NAME)
        if icon and Path(icon).exists():
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)
    finally:
        winreg.CloseKey(key)


def init(icon: str = "") -> bool:
    """注册 AUMID 并准备 notifier；成功返回 True。可以重复调用。"""
    global _app_icon, _notifier, _ready, _error
    _app_icon = icon or _app_icon
    if _ready:
        return True
    try:
        import ctypes

        from winrt.windows.ui.notifications import ToastNotificationManager

        _register(_app_icon)
        # 让系统把这条进程的 toast 归到 MirrorDeck 名下，而不是 python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(AUMID)
        _notifier = ToastNotificationManager.create_toast_notifier(AUMID)
        # 上一次运行留下的 toast 点击回调已经没了，开 program 先清干净
        try:
            history = ToastNotificationManager.history
            history.clear(AUMID)
        except Exception:
            pass
        _ready = True
        _error = ""
    except Exception as exc:  # pragma: no cover - 只可能在没有 WinRT 的机器上走到
        _ready = False
        _error = str(exc)
    return _ready


def available() -> bool:
    return _ready


def os_enabled() -> bool:
    """系统设置里这台程序的通知开关是不是开着（勿扰模式读不到，只能管这个）。"""
    if not _ready:
        return False
    try:
        return int(_notifier.setting) == 0
    except Exception:
        return True


def failure() -> str:
    return _error


def _esc(text: str) -> str:
    out = []
    for ch in text or "":
        if ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == '"':
            out.append("&quot;")
        elif ch == "'":
            out.append("&apos;")
        elif ord(ch) < 0x20 and ch not in "\t\n\r":
            continue
        else:
            out.append(ch)
    return "".join(out)


def _file_url(path: str) -> str:
    p = os.path.abspath(path).replace("\\", "/")
    return "file:///" + p


def _tag(key: str) -> str:
    return hashlib.sha1((key or "toast").encode("utf-8")).hexdigest()[:16]


def post(
    title: str,
    body: str = "",
    *,
    app: str = "",
    device: str = "",
    icon: str = "",
    key: str = "",
    silent: bool = False,
) -> bool:
    """弹一条系统通知。title 是粗体那行，body 是正文，app/device 拼成来源行。"""
    if not _ready and not init():
        return False
    title = (title or "").strip()
    body = (body or "").strip()
    if not title and not body:
        return False
    if not title:
        title, body = body, ""

    try:
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastNotification

        parts = [f'<text hint-maxLines="1">{_esc(title)}</text>']
        if body:
            parts.append(f'<text hint-maxLines="3">{_esc(body)}</text>')
        source = " · ".join(x for x in (app.strip(), device.strip()) if x)
        if source:
            parts.append(f'<text placement="attribution">{_esc(source)}</text>')
        if icon and Path(icon).exists():
            parts.append(
                f'<image placement="appLogoOverride" hint-crop="circle" src="{_esc(_file_url(icon))}"/>'
            )
        xml = XmlDocument()
        xml.load_xml(
            '<toast launch="open" activationType="foreground"><visual>'
            '<binding template="ToastGeneric">' + "".join(parts) + "</binding></visual></toast>"
        )
        toast = ToastNotification(xml)
        if key:
            try:
                toast.tag = _tag(key)
                toast.group = (device or "phone")[:16]
            except Exception:
                pass
        if silent:
            try:
                toast.suppress_popup = True
            except Exception:
                pass

        def _on_activated(_sender, _args) -> None:
            signals.activated.emit(key)

        try:
            toast.add_activated(_on_activated)
        except Exception:
            pass
        _alive.append(toast)
        del _alive[:-24]
        _notifier.show(toast)
        return True
    except Exception as exc:
        global _error
        _error = str(exc)
        return False


def clear() -> None:
    """清掉本程序留在通知中心里的所有 toast。"""
    if not _ready:
        return
    try:
        from winrt.windows.ui.notifications import ToastNotificationManager

        ToastNotificationManager.history.clear(AUMID)
    except Exception:
        pass


def remove(key: str, device: str = "") -> None:
    """手机端把通知划掉了，通知中心里那条也一起收掉。"""
    if not _ready or not key:
        return
    try:
        from winrt.windows.ui.notifications import ToastNotificationManager

        history = ToastNotificationManager.history
        group = (device or "phone")[:16]
        history.remove_grouped_tag(_tag(key), group, AUMID)
    except Exception:
        pass


def dnd_active() -> bool:
    """Windows 的「勿扰/专注」是不是开着；开着时 toast 只进通知中心，不弹横幅。"""
    try:
        import ctypes

        state = ctypes.c_int(0)
        # SHQueryUserNotificationState: 6 = QUNS_QUIET_TIME（勿扰/专注）
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        return state.value == 6
    except Exception:
        return False


def test() -> bool:
    """设置页的测试按钮：确认系统通知这条路是通的。"""
    return post(
        "通知已接通",
        f"{time.strftime('%H:%M')} · 手机来消息时会像这样弹在右下角",
        app="MirrorDeck",
        key="self-test",
        icon=_app_icon,
    )
