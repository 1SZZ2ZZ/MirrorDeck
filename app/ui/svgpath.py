"""极简 SVG path 解析：只为了把 1024 的矢量图形塞进 24×24 的图标坐标。

支持 M/L/H/V/C/S/Q/T/A/Z（大小写都行，也就是绝对与相对）；A 圆弧按
SVG 规范换算成三次贝塞尔，每段不超过 90°。
"""
from __future__ import annotations

import math
import re

from PySide6.QtGui import QPainterPath

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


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
        elif c == "A":
            rx, ry, rot = num(), num(), num()
            large, sweep = num(), num()
            x, y = num(), num()
            if not absolute:
                x, y = cur[0] + x, cur[1] + y
            _arc_to(path, cur, rx, ry, rot, bool(large), bool(sweep), x, y)
            cur = (x, y)
            last_ctrl = None
        else:
            break
        last_cmd = cmd

    return path


def _arc_to(path: QPainterPath, start: tuple[float, float], rx: float, ry: float,
            rot_deg: float, large: bool, sweep: bool, x: float, y: float) -> None:
    """端点式圆弧参数 → 中心式 → 若干段三次贝塞尔。"""
    px, py = start
    if rx == 0 or ry == 0:
        path.lineTo(x, y)
        return
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(rot_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)

    dx2, dy2 = (px - x) / 2.0, (py - y) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2

    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx *= s
        ry *= s

    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = (-1.0 if large == sweep else 1.0) * math.sqrt(max(0.0, num / den)) if den else 0.0
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (px + x) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (py + y) / 2.0

    def angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        cross = ux * vy - uy * vx
        return math.atan2(cross, dot)

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = angle(1.0, 0.0, ux, uy)
    dtheta = angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi

    segs = max(1, int(math.ceil(abs(dtheta) / (math.pi / 2.0))))
    delta = dtheta / segs
    k = 4.0 / 3.0 * math.tan(delta / 4.0)

    for i in range(segs):
        a1 = theta1 + i * delta
        a2 = a1 + delta
        cos1, sin1 = math.cos(a1), math.sin(a1)
        cos2, sin2 = math.cos(a2), math.sin(a2)

        def point(c: float, s: float) -> tuple[float, float]:
            return (cx + rx * c * cos_p - ry * s * sin_p,
                    cy + rx * c * sin_p + ry * s * cos_p)

        def deriv(c: float, s: float) -> tuple[float, float]:
            return (-rx * s * cos_p - ry * c * sin_p,
                    -rx * s * sin_p + ry * c * cos_p)

        p1 = point(cos1, sin1)
        p2 = point(cos2, sin2)
        d1 = deriv(cos1, sin1)
        d2 = deriv(cos2, sin2)
        path.cubicTo(p1[0] + k * d1[0], p1[1] + k * d1[1],
                     p2[0] - k * d2[0], p2[1] - k * d2[1], p2[0], p2[1])
