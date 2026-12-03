"""极简 SVG path 解析：只为了把 1024 的矢量图形塞进 24×24 的图标坐标。

支持 M/L/H/V/C/S/Q/T/Z（大小写都行，也就是绝对与相对），够用了；
不处理 A（圆弧）——抽屉里的图形都是直线和三次贝塞尔。
"""
from __future__ import annotations

import re

from PySide6.QtGui import QPainterPath

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def parse_path(data: str) -> QPainterPath:
    tokens = _TOKEN.findall(data or "")
    path = QPainterPath()
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl = None
    last_cmd = ""
    i = 0

    def num() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        token = tokens[i]
        if token.isalpha():
            cmd = token
            i += 1
        else:
            # 连续参数沿用上一个命令；M/m 后面再跟数字就当成 L/l
            cmd = last_cmd
            if cmd == "M":
                cmd = "L"
            elif cmd == "m":
                cmd = "l"
            if not cmd:
                break
        absolute = cmd.isupper()
        c = cmd.upper()

        if c == "Z":
            path.closeSubpath()
            cur = start
            last_ctrl = None
            last_cmd = cmd
            continue

        if c == "M":
            x, y = num(), num()
            if not absolute:
                x, y = cur[0] + x, cur[1] + y
            path.moveTo(x, y)
            cur = start = (x, y)
            last_ctrl = None
        elif c == "L":
            x, y = num(), num()
            if not absolute:
                x, y = cur[0] + x, cur[1] + y
            path.lineTo(x, y)
            cur = (x, y)
            last_ctrl = None
        elif c == "H":
            x = num()
            if not absolute:
                x += cur[0]
            path.lineTo(x, cur[1])
            cur = (x, cur[1])
            last_ctrl = None
        elif c == "V":
            y = num()
            if not absolute:
                y += cur[1]
            path.lineTo(cur[0], y)
            cur = (cur[0], y)
            last_ctrl = None
        elif c == "C":
            pts = [(num(), num()) for _ in range(3)]
            if not absolute:
                pts = [(cur[0] + p[0], cur[1] + p[1]) for p in pts]
            path.cubicTo(pts[0][0], pts[0][1], pts[1][0], pts[1][1], pts[2][0], pts[2][1])
            last_ctrl = pts[1]
            cur = pts[2]
        elif c == "S":
            p2 = (num(), num())
            p3 = (num(), num())
            if not absolute:
                p2 = (cur[0] + p2[0], cur[1] + p2[1])
                p3 = (cur[0] + p3[0], cur[1] + p3[1])
            if last_ctrl is not None:
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
            else:
                p1 = cur
            path.cubicTo(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1])
            last_ctrl = p2
            cur = p3
        elif c == "Q":
            p1 = (num(), num())
            p2 = (num(), num())
            if not absolute:
                p1 = (cur[0] + p1[0], cur[1] + p1[1])
                p2 = (cur[0] + p2[0], cur[1] + p2[1])
            path.quadTo(p1[0], p1[1], p2[0], p2[1])
            last_ctrl = p1
            cur = p2
        elif c == "T":
            p2 = (num(), num())
            if not absolute:
                p2 = (cur[0] + p2[0], cur[1] + p2[1])
            if last_ctrl is not None:
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
            else:
                p1 = cur
            path.quadTo(p1[0], p1[1], p2[0], p2[1])
            last_ctrl = p1
            cur = p2
        else:
            break
        last_cmd = cmd

    return path
