"""轻量异步任务桥：把阻塞操作丢到线程，结果回到 UI 线程。"""
from __future__ import annotations

import itertools
import threading
from typing import Callable

from PySide6.QtCore import QObject, Signal


class AsyncBridge(QObject):
    _ok = Signal(int, object)
    _err = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._seq = itertools.count(1)
        self._cbs: dict[int, tuple[Callable | None, Callable | None]] = {}
        self._ok.connect(self._on_ok)
        self._err.connect(self._on_err)

    def call(self, fn: Callable, on_done: Callable | None = None, on_error: Callable | None = None) -> int:
        tid = next(self._seq)
        self._cbs[tid] = (on_done, on_error)

        def work() -> None:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                try:
                    self._err.emit(tid, str(exc))
                except RuntimeError:
                    pass  # 程序退出时窗口对象已销毁，这条通知已经没人收了
                return
            try:
                self._ok.emit(tid, result)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()
        return tid

    def _on_ok(self, tid: int, result) -> None:
        cb, _ = self._cbs.pop(tid, (None, None))
        if cb:
            cb(result)

    def _on_err(self, tid: int, message: str) -> None:
        _, cb = self._cbs.pop(tid, (None, None))
        if cb:
            cb(message)
