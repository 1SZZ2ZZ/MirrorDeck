"""Windows 剪贴板的最小 Win32 读写。

Qt 的 QClipboard 在 Windows 上走 OLE。剪贴板变更信号有时正好落在
OLE 的输入同步回调里，这时再调 Qt 的 clipboard().text() 会抛
RPC_E_CANTCALLOUT_ININPUTSYNCCALL（0x8001010d），Python 侧捕获不到，
整个进程直接闪退。这里直接用 Win32 的 OpenClipboard/GetClipboardData，
避开 OLE 的重入限制；非 Windows 或失败时由调用方回退。
"""
from __future__ import annotations

import ctypes
import os
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _k32():
    k = ctypes.windll.kernel32
    k.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [ctypes.c_void_p]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k.GlobalUnlock.restype = ctypes.c_bool
    k.GlobalFree.argtypes = [ctypes.c_void_p]
    k.GlobalFree.restype = ctypes.c_void_p
    return k


def _u32():
    u = ctypes.windll.user32
    u.OpenClipboard.argtypes = [ctypes.c_void_p]
    u.OpenClipboard.restype = ctypes.c_bool
    u.CloseClipboard.restype = ctypes.c_bool
    u.EmptyClipboard.restype = ctypes.c_bool
    u.GetClipboardData.argtypes = [ctypes.c_uint]
    u.GetClipboardData.restype = ctypes.c_void_p
    u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    u.SetClipboardData.restype = ctypes.c_void_p
    return u


def available() -> bool:
    return os.name == "nt"


def get_text() -> str:
    if os.name != "nt":
        return ""
    u = _u32()
    k = _k32()
    for _ in range(5):
        if u.OpenClipboard(None):
            break
        time.sleep(0.01)
    else:
        return ""
    try:
        handle = u.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = k.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k.GlobalUnlock(handle)
    finally:
        u.CloseClipboard()


def set_text(text: str) -> bool:
    if os.name != "nt":
        return False
    text = str(text or "")
    if not text:
        return False
    u = _u32()
    k = _k32()
    for _ in range(5):
        if u.OpenClipboard(None):
            break
        time.sleep(0.01)
    else:
        return False
    try:
        if not u.EmptyClipboard():
            return False
        data = (text + "\0").encode("utf-16-le")
        handle = k.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        ptr = k.GlobalLock(handle)
        if not ptr:
            k.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            k.GlobalUnlock(handle)
        if not u.SetClipboardData(CF_UNICODETEXT, handle):
            k.GlobalFree(handle)
            return False
        # 所有权已经交给系统，不能再 GlobalFree
        return True
    finally:
        u.CloseClipboard()
