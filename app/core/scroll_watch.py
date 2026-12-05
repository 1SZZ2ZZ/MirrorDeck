"""用画面判断短视频有没有"向上滑走"。

手机上的短视频 App 大多不暴露 MediaSession，电脑端拿不到标题/进度，
所以换视频时没法靠媒体信息清音频。这里直接在解码后的画面上做一次
很轻的竖向位移检测：整屏内容向上/向下平移，才算翻页；普通镜头运动、
场景切换不会形成这种整屏一致位移。
"""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


class ScrollWatcher:
    """把连续帧缩到很小后做竖向 SAD 对齐，检测翻页式滑动。"""

    def __init__(self, width: int = 32, height: int = 64, max_shift: int = 10) -> None:
        self.width = width
        self.height = height
        self.max_shift = max_shift
        self._prev: np.ndarray | None = None
        self._last_sample = 0.0
        self._acc = 0
        self._dir = 0
        self._last_hit = 0.0
        self._last_shift = 0.0
        self._interval = 0.12

    def reset(self) -> None:
        self._prev = None
        self._last_sample = 0.0
        self._acc = 0
        self._dir = 0
        self._last_hit = 0.0
        self._last_shift = 0.0

    def _small(self, image: QImage) -> np.ndarray:
        small = image.scaled(
            self.width,
            self.height,
            Qt.IgnoreAspectRatio,
            Qt.FastTransformation,
        ).convertToFormat(QImage.Format_Grayscale8)
        raw = np.frombuffer(small.constBits(), dtype=np.uint8, count=small.sizeInBytes())
        return raw.reshape(small.height(), small.bytesPerLine())[:, : small.width()].astype(
            np.int16, copy=True
        )

    def _shift_score(self, cur: np.ndarray, prev: np.ndarray, dy: int) -> float:
        if dy > 0:
            a, b = cur[: self.height - dy, :], prev[dy:, :]
        elif dy < 0:
            a, b = cur[-dy:, :], prev[: self.height + dy, :]
        else:
            a, b = cur, prev
        if a.size == 0:
            return 1e9
        return float(np.mean(np.abs(a - b)))

    def feed(self, image: QImage, now: float | None = None) -> bool:
        """喂一帧；判断到一次翻页返回 True。调用方负责节流后的实际动作。"""
        now = time.monotonic() if now is None else now
        if now - self._last_sample < self._interval:
            return False
        self._last_sample = now
        cur = self._small(image)
        prev = self._prev
        self._prev = cur
        if prev is None:
            return False

        base = self._shift_score(cur, prev, 0)
        if base < 5.0:
            # 画面几乎没动：不累积，避免静止画面把旧位移带到下一次
            self._acc = max(0, self._acc - 1)
            return False

        best_dy = 0
        best = base
        for dy in range(-self.max_shift, self.max_shift + 1):
            score = self._shift_score(cur, prev, dy)
            if score < best:
                best, best_dy = score, dy

        # 位移要足够大，而且对齐后误差要明显下降，才算整屏平移；
        # 场景切换通常没有这种一致位移。
        if abs(best_dy) < 2 or best > base * 0.65:
            self._acc = max(0, self._acc - 1)
            return False

        if self._dir and best_dy * self._dir < 0:
            self._acc = 0
        # 慢速镜头运动也会一直有小位移，超过半秒就重新算，
        # 只有连续的快速滑动才累加。
        if now - self._last_shift > 0.6:
            self._acc = 0
        self._last_shift = now
        self._dir = 1 if best_dy > 0 else -1
        self._acc += abs(best_dy)
        if self._acc < 7:
            return False
        # 一次翻页只清一次，滑动动画的后续帧不要反复重播
        if now - self._last_hit < 0.9:
            return False
        self._last_hit = now
        self._acc = 0
        return True
