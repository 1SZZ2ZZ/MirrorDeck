"""矢量图标：全部用 QPainter 现画，避免图标字体与位图造成的“模板感”。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform

from .svgpath import parse_path

from .theme import TEXT2

# 首页那只房子：直接把设计给的 SVG 路径搬进来（viewBox 1024），按 24×24 缩放绘制
_HOME_SVG = (
    "M992.113 443.116l-388.67-404.17C579.333 13.908 547.01 0 512.44 0c-34.582 0-66.899 13.777-91.012 "
    "38.946L32.895 443.116C-7.243 484.84-2.086 520.882 4.543 535.982c4.763 10.73 20.668 40.002 66.636 "
    "40.002h56.961v310.904c0 69.112 48.621 134.248 118.258 136.986v0.126h75.182c70.321 0 93.534-46.117 "
    "94.612-113.968l0.205-0.131V694.937c0-35.243-5.3-54.976 30.737-54.976h130.751c36.025 0 30.668 "
    "19.613 30.668 54.976l0.046 133.467h-0.046v76.625c0 3.565-0.045 8.066 0.069 13.223v0.913l0.023 "
    "0.017c0.873 36.721 9.755 104.812 94.606 104.812h75.188v-0.125c69.665-2.704 118.309-67.857 "
    "118.309-136.986V575.978h56.96c45.97 0 61.868-29.396 66.637-40.001 6.612-15.095 "
    "11.775-51.137-28.232-92.86zM965.1 512H832.616v374.894c0 35.243-22.785 72.991-58.821 "
    "72.991h-73.933c-21.443-0.878-26.486-9.88-27.41-25.945v-21.786c0.034-2.299 0.068-4.655 "
    "0.068-7.12V828.41h-0.069V694.943c0-70.607-22.658-118.965-94.72-118.965H446.997c-72.061 "
    "0-94.72 48.37-94.72 118.965v239.864c-1.107 16.356-6.76 25.21-30.828 25.21h-70.596c-35.99-0.063-58.73"
    "-37.777-58.73-72.986V512.137H59.634c-1.192 0 0.93 0.131 0 0 2.259-3.845 14.455-18.152 "
    "20.81-24.77L469.114 83.46c11.53-12.185 27.942-19.475 43.852-19.338 15.899-0.132 31.262 7.284 "
    "42.916 19.338l388.54 403.771"
)
_SVG_CACHE: dict[str, QPainterPath] = {}

# 参考项目 Icons.qml 的原样路径（24 网格、stroke 1.8），首页这几颗直接用它的几何
_REF: dict[str, str] = {
    "moon": "M20.99 12.49a9 9 0 1 1-9.47-9.47c.4-.02.62.46.4.8a6 6 0 0 0 8.27 8.27c.34-.22.82 0 .8.4z",
    "bell": "M10.27 21a2 2 0 0 0 3.46 0M3.26 15.33A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.67C19.41 13.96 18 12.5 18 8A6 6 0 0 0 6 8c0 4.5-1.41 5.96-2.74 7.33z",
    "clipboard": "M9 2h6a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zM16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2",
    "mirror": "M12 17H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2v2M6 21h6M9 17v4M16.5 9h3.5a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-3.5a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2zM17.5 18h1.5",
    "send": "M14.54 21.69a.5.5 0 0 0 .94-.02l6.5-19a.5.5 0 0 0-.64-.64l-19 6.5a.5.5 0 0 0-.02.94l7.93 3.18a2 2 0 0 1 1.11 1.11zM21.85 2.15L10.91 13.09",
    "music": "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
    "ring": "M10.27 21a2 2 0 0 0 3.46 0M3.26 15.33A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.67C19.41 13.96 18 12.5 18 8A6 6 0 0 0 6 8c0 4.5-1.41 5.96-2.74 7.33zM4 2C2.8 3.7 2 5.7 2 8M20 2c1.2 1.7 2 3.7 2 6",
    "speaker": "M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5zM16 9a5 5 0 0 1 0 6M19.36 18.36a9 9 0 0 0 0-12.72",
    "wifi": "M2 8.82a15 15 0 0 1 20 0M5 12.86a10 10 0 0 1 14 0M8.5 16.43a5 5 0 0 1 7 0M11.5 19.8a.5.5 0 1 0 1 0 .5.5 0 1 0-1 0",
    "flashlight": "M17 2a1 1 0 0 1 1 1v4a3 3 0 0 1-.6 1.8l-.6.8A4 4 0 0 0 16 12v8a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-8a4 4 0 0 0-.8-2.4l-.6-.8A3 3 0 0 1 6 7V3a1 1 0 0 1 1-1zM6 6h12M12 13v1",
    "bluetooth": "M7 7l10 10-5 5V2l5 5L7 17",
    "camera": "M14 4a2 2 0 0 1 1.76 1.05l.49.9A2 2 0 0 0 18 7h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h2a2 2 0 0 0 1.76-1.05l.49-.9A2 2 0 0 1 10 4zM12 10a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "scan": "M4 9V5a1 1 0 0 1 1-1h4M16 4h4a1 1 0 0 1 1 1v4M20 15v4a1 1 0 0 1-1 1h-4M8 20H4a1 1 0 0 1-1-1v-4M7 9h10M7 13h7",
    "video": "M4 6h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM16 10.5l5.25-3.06a.5.5 0 0 1 .75.43v8.26a.5.5 0 0 1-.75.43L16 13.5",
    "keyboard": "M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM6 9.5h1.5M10 9.5h1.5M14 9.5h1.5M17.5 9.5H19M7 14h10",
    "globe": "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM2 12h20M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20",
    "lock": "M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2zM7 11V7a5 5 0 0 1 10 0v4M12 15.5v2",
    "info": "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM12 16v-4M11.6 8a.4.4 0 1 0 .8 0 .4.4 0 1 0-.8 0",
    "history": "M4 12a8 8 0 1 0 8-8 8.7 8.7 0 0 0-6 2.4L4 8.5M4 4v4.5h4.5M12 7.5v4.5l3.2 1.8",
}
_REF["hotspot"] = _REF["globe"]
# 设备卡里的手机轮廓直接搬参考项目 Icons.qml 的 phone 路径（24 网格、1.8 描边）。
_REF["phone"] = "M7.5 2h9A2.5 2.5 0 0 1 19 4.5v15a2.5 2.5 0 0 1-2.5 2.5h-9A2.5 2.5 0 0 1 5 19.5v-15A2.5 2.5 0 0 1 7.5 2zM10 18.5h4"


def _svg_scaled(data: str, box: float = 19.0) -> QPainterPath:
    """把 1024 的路径等比缩进 24×24 画布中央的一块 box 里。"""
    cached = _SVG_CACHE.get(data)
    if cached is not None:
        return cached
    src = parse_path(data)
    rect = src.boundingRect()
    span = max(rect.width(), rect.height()) or 1.0
    scale = box / span
    tr = QTransform()
    tr.translate(12.0 - rect.center().x() * scale, 12.0 - rect.center().y() * scale)
    tr.scale(scale, scale)
    out = tr.map(src)
    _SVG_CACHE[data] = out
    return out


def _pen(p: QPainter, color: str, w: float) -> None:
    pen = QPen(QColor(color))
    pen.setWidthF(w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _rr(p: QPainter, x: float, y: float, w: float, h: float, r: float = 2.0) -> None:
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def _line(p: QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _draw(name: str, p: QPainter, color: str) -> None:
    w = 1.7
    _pen(p, color, w)

    if name in _REF:
        _pen(p, color, 1.8)
        p.drawPath(parse_path(_REF[name]))
        return

    if name == "home":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(_svg_scaled(_HOME_SVG))
        return

    if name == "arrow_right":
        _line(p, 4.6, 12.0, 19.4, 12.0)
        _line(p, 14.2, 6.8, 19.4, 12.0)
        _line(p, 14.2, 17.2, 19.4, 12.0)

    elif name == "arrow_left":
        _line(p, 19.4, 12.0, 4.6, 12.0)
        _line(p, 9.8, 6.8, 4.6, 12.0)
        _line(p, 9.8, 17.2, 4.6, 12.0)

    elif name == "next":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(7.4, 5.6), QPointF(15.2, 12.0), QPointF(7.4, 18.4)]))
        p.drawRoundedRect(QRectF(15.6, 5.6, 1.8, 12.8), 0.9, 0.9)

    elif name == "prev":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(16.6, 5.6), QPointF(8.8, 12.0), QPointF(16.6, 18.4)]))
        p.drawRoundedRect(QRectF(6.6, 5.6, 1.8, 12.8), 0.9, 0.9)

    elif name == "music":
        _pen(p, color, w)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(8.8, 17.0), 2.6, 2.2)
        _line(p, 11.4, 17.0, 11.4, 5.4)
        _line(p, 11.4, 5.4, 17.0, 7.0)

    elif name == "cast":
        _rr(p, 3.0, 4.6, 18.0, 12.4, 2.4)
        _line(p, 8.6, 20.6, 15.4, 20.6)
        _line(p, 12.0, 17.0, 12.0, 20.6)
        p.drawArc(QRectF(5.4, 12.2, 5.6, 5.6), 90 * 16, 90 * 16)
        p.drawEllipse(QPointF(6.6, 16.2), 0.9, 0.9)

    elif name == "monitor":
        _rr(p, 2.6, 4.2, 18.8, 12.4, 2.2)
        _line(p, 12.0, 16.6, 12.0, 20.4)
        _line(p, 8.4, 20.4, 15.6, 20.4)

    elif name == "qr":
        _rr(p, 3.2, 3.2, 6.4, 6.4, 1.4)
        _rr(p, 14.4, 3.2, 6.4, 6.4, 1.4)
        _rr(p, 3.2, 14.4, 6.4, 6.4, 1.4)
        p.drawEllipse(QPointF(6.4, 6.4), 1.0, 1.0)
        p.drawEllipse(QPointF(17.6, 6.4), 1.0, 1.0)
        p.drawEllipse(QPointF(6.4, 17.6), 1.0, 1.0)
        _line(p, 14.4, 14.6, 14.4, 21.0)
        _line(p, 14.4, 21.0, 21.0, 21.0)
        _line(p, 18.0, 14.6, 21.0, 14.6)
        _line(p, 21.0, 14.6, 21.0, 17.6)

    elif name == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(2.8, 4.0, 18.4, 13.2), 3.0, 3.0)
        p.drawPath(path)
        _line(p, 8.6, 17.2, 8.6, 21.0)
        _line(p, 8.6, 21.0, 12.6, 17.2)

    elif name == "image":
        _rr(p, 3.0, 4.4, 18.0, 15.2, 2.4)
        p.drawEllipse(QPointF(8.4, 9.4), 1.7, 1.7)
        path = QPainterPath()
        path.moveTo(4.4, 18.0)
        path.lineTo(9.6, 12.6)
        path.lineTo(13.2, 16.2)
        path.lineTo(16.4, 12.8)
        path.lineTo(19.8, 16.4)
        p.drawPath(path)

    elif name == "transfer":
        _line(p, 3.6, 8.8, 18.4, 8.8)
        _line(p, 15.2, 5.6, 18.4, 8.8)
        _line(p, 15.2, 12.0, 18.4, 8.8)
        _line(p, 20.4, 15.2, 5.6, 15.2)
        _line(p, 8.8, 12.0, 5.6, 15.2)
        _line(p, 8.8, 18.4, 5.6, 15.2)

    elif name == "sliders":
        for y, kx in ((7.0, 9.4), (12.0, 15.0), (17.0, 7.4)):
            _line(p, 3.6, y, 20.4, y)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(kx, y), 1.9, 1.9)
            p.setBrush(Qt.NoBrush)

    elif name == "play":
        path = QPainterPath()
        path.moveTo(8.4, 4.8)
        path.lineTo(19.0, 12.0)
        path.lineTo(8.4, 19.2)
        path.closeSubpath()
        p.setBrush(QColor(color))
        p.drawPath(path)

    elif name == "stop":
        p.setBrush(QColor(color))
        _rr(p, 6.4, 6.4, 11.2, 11.2, 2.2)
        p.setBrush(Qt.NoBrush)

    elif name == "record":
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 12.0), 5.2, 5.2)
        p.setBrush(Qt.NoBrush)

    elif name == "camera":
        _rr(p, 2.8, 7.0, 18.4, 13.0, 2.6)
        path = QPainterPath()
        path.moveTo(9.0, 7.0)
        path.lineTo(10.6, 4.4)
        path.lineTo(13.4, 4.4)
        path.lineTo(15.0, 7.0)
        p.drawPath(path)
        p.drawEllipse(QPointF(12.0, 13.4), 3.6, 3.6)

    elif name == "volume":
        path = QPainterPath()
        path.moveTo(4.2, 9.4)
        path.lineTo(7.4, 9.4)
        path.lineTo(11.4, 5.4)
        path.lineTo(11.4, 18.6)
        path.lineTo(7.4, 14.6)
        path.lineTo(4.2, 14.6)
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(12.6, 8.2, 6.0, 7.6), -60 * 16, 120 * 16)
        p.drawArc(QRectF(13.2, 5.2, 9.0, 13.6), -55 * 16, 110 * 16)

    elif name == "volume_off":
        path = QPainterPath()
        path.moveTo(3.6, 9.4)
        path.lineTo(6.6, 9.4)
        path.lineTo(10.2, 5.4)
        path.lineTo(10.2, 18.6)
        path.lineTo(6.6, 14.6)
        path.lineTo(3.6, 14.6)
        path.closeSubpath()
        p.drawPath(path)
        _line(p, 13.6, 9.4, 19.4, 15.2)
        _line(p, 19.4, 9.4, 13.6, 15.2)

    elif name == "copy":
        _rr(p, 3.4, 3.4, 12.0, 12.0, 2.2)
        path = QPainterPath()
        path.moveTo(8.4, 8.4)
        path.lineTo(18.4, 8.4)
        path.lineTo(18.4, 20.0)
        path.lineTo(8.4, 20.0)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "download":
        _line(p, 12.0, 3.8, 12.0, 14.6)
        _line(p, 8.0, 10.8, 12.0, 14.8)
        _line(p, 16.0, 10.8, 12.0, 14.8)
        _line(p, 4.6, 19.4, 19.4, 19.4)

    elif name == "upload":
        _line(p, 12.0, 20.2, 12.0, 9.4)
        _line(p, 8.0, 13.4, 12.0, 9.4)
        _line(p, 16.0, 13.4, 12.0, 9.4)
        _line(p, 4.6, 4.6, 19.4, 4.6)

    elif name == "refresh":
        p.drawArc(QRectF(4.0, 4.0, 16.0, 16.0), 40 * 16, 280 * 16)
        _line(p, 19.4, 3.2, 19.4, 8.2)
        _line(p, 14.6, 6.0, 19.6, 8.2)

    elif name == "link":
        p.save()
        p.translate(12, 12)
        p.rotate(-45)
        _rr(p, -7.4, -3.4, 8.6, 6.8, 3.2)
        _rr(p, -1.4, -3.4, 8.6, 6.8, 3.2)
        p.restore()

    elif name == "plug":
        _line(p, 12.0, 13.6, 12.0, 20.6)
        _line(p, 7.6, 20.6, 16.4, 20.6)
        path = QPainterPath()
        path.moveTo(8.0, 4.0)
        path.lineTo(8.0, 9.0)
        path.quadTo(8.0, 13.6, 12.0, 13.6)
        path.quadTo(16.0, 13.6, 16.0, 9.0)
        path.lineTo(16.0, 4.0)
        p.drawPath(path)

    elif name == "wifi":
        # 参考项目 Icons.qml 的原样几何：三段同心圆弧（圆心 12,20，半径 15/10/5）+ 底部小点
        _pen(p, color, 1.8)
        for r in (15.0, 10.0, 5.0):
            box = QRectF(12 - r, 20 - r, r * 2, r * 2)
            if r == 15.0:
                p.drawArc(box, 138.19 * 16, -96.38 * 16)
            else:
                p.drawArc(box, 135.57 * 16, -91.14 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 20.0), 0.9, 0.9)
        p.setBrush(Qt.NoBrush)

    elif name == "usb":
        # 参考项目 Icons.qml 的 usb：上面两根针、圆角插头、下面一根线
        _pen(p, color, 1.8)
        _line(p, 10.0, 3.0, 10.0, 7.0)
        _line(p, 14.0, 3.0, 14.0, 7.0)
        p.drawRoundedRect(QRectF(7.0, 7.0, 10.0, 7.0), 2.0, 2.0)
        _line(p, 12.0, 14.0, 12.0, 21.0)

    elif name == "close":
        _line(p, 6.4, 6.4, 17.6, 17.6)
        _line(p, 17.6, 6.4, 6.4, 17.6)

    elif name == "check":
        _line(p, 4.8, 12.6, 9.8, 17.4)
        _line(p, 9.8, 17.4, 19.4, 6.8)

    elif name == "chevron":
        _line(p, 9.6, 5.4, 16.2, 12.0)
        _line(p, 16.2, 12.0, 9.6, 18.6)

    elif name == "chevron_down":
        _line(p, 5.8, 9.6, 12.0, 15.6)
        _line(p, 12.0, 15.6, 18.2, 9.6)

    elif name == "chevron_up":
        _line(p, 5.8, 14.4, 12.0, 8.4)
        _line(p, 12.0, 8.4, 18.2, 14.4)

    elif name == "lock":
        _rr(p, 4.8, 10.6, 14.4, 10.2, 2.4)
        path = QPainterPath()
        path.moveTo(8.0, 10.6)
        path.lineTo(8.0, 7.6)
        path.arcTo(QRectF(8.0, 3.4, 8.0, 8.4), 180, -180)
        path.lineTo(16.0, 10.6)
        p.drawPath(path)

    elif name == "shield":
        path = QPainterPath()
        path.moveTo(12.0, 2.8)
        path.lineTo(19.6, 6.0)
        path.lineTo(19.6, 12.0)
        path.quadTo(19.6, 18.4, 12.0, 21.4)
        path.quadTo(4.4, 18.4, 4.4, 12.0)
        path.lineTo(4.4, 6.0)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "text":
        _line(p, 5.0, 5.6, 19.0, 5.6)
        _line(p, 12.0, 5.6, 12.0, 18.6)
        _line(p, 8.6, 18.6, 15.4, 18.6)

    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.2, 7.0)
        path.lineTo(9.2, 7.0)
        path.lineTo(11.0, 9.2)
        path.lineTo(20.8, 9.2)
        path.lineTo(20.8, 18.8)
        path.lineTo(3.2, 18.8)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "search":
        p.drawEllipse(QPointF(10.6, 10.6), 6.2, 6.2)
        _line(p, 15.4, 15.4, 20.2, 20.2)

    elif name == "grid":
        for x in (3.6, 13.2):
            for y in (3.6, 13.2):
                _rr(p, x, y, 7.2, 7.2, 1.8)

    elif name == "expand":
        for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            cx = 12 + sx * 6.4
            cy = 12 + sy * 6.4
            _line(p, cx, cy - sy * 4.0, cx, cy)
            _line(p, cx, cy, cx - sx * 4.0, cy)

    elif name == "more":
        p.setBrush(QColor(color))
        for x in (6.4, 12.0, 17.6):
            p.drawEllipse(QPointF(x, 12.0), 1.4, 1.4)
        p.setBrush(Qt.NoBrush)

    elif name == "plus":
        _line(p, 12.0, 5.6, 12.0, 18.4)
        _line(p, 5.6, 12.0, 18.4, 12.0)

    elif name == "trash":
        _line(p, 3.8, 6.6, 20.2, 6.6)
        _line(p, 9.2, 6.6, 9.2, 3.8)
        _line(p, 9.2, 3.8, 14.8, 3.8)
        _line(p, 14.8, 3.8, 14.8, 6.6)
        path = QPainterPath()
        path.moveTo(5.8, 6.6)
        path.lineTo(6.8, 20.2)
        path.lineTo(17.2, 20.2)
        path.lineTo(18.2, 6.6)
        p.drawPath(path)

    elif name == "power":
        p.drawArc(QRectF(4.2, 4.2, 15.6, 15.6), 120 * 16, 300 * 16)
        _line(p, 12.0, 2.8, 12.0, 11.0)

    elif name == "dot":
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 12.0), 4.0, 4.0)

    elif name == "cast_off":
        _rr(p, 3.0, 4.6, 18.0, 12.4, 2.4)
        _line(p, 4.4, 20.2, 19.6, 3.8)

    elif name == "bell":
        path = QPainterPath()
        path.moveTo(6.0, 17.0)
        path.lineTo(6.0, 10.6)
        path.quadTo(6.0, 5.0, 12.0, 5.0)
        path.quadTo(18.0, 5.0, 18.0, 10.6)
        path.lineTo(18.0, 17.0)
        p.drawPath(path)
        _line(p, 4.4, 17.0, 19.6, 17.0)
        p.drawArc(QRectF(9.6, 17.4, 4.8, 4.2), 180 * 16, 180 * 16)

    elif name == "pause":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        _rr(p, 8.0, 5.6, 2.6, 12.8, 1.2)
        _rr(p, 13.4, 5.6, 2.6, 12.8, 1.2)

    elif name == "rewind":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        path = QPainterPath()
        path.moveTo(11.4, 6.2)
        path.lineTo(11.4, 17.8)
        path.lineTo(3.6, 12.0)
        path.closeSubpath()
        path.moveTo(20.0, 6.2)
        path.lineTo(20.0, 17.8)
        path.lineTo(12.2, 12.0)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "forward":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        path = QPainterPath()
        path.moveTo(12.6, 6.2)
        path.lineTo(12.6, 17.8)
        path.lineTo(4.0, 12.0)
        path.closeSubpath()
        path.moveTo(21.0, 6.2)
        path.lineTo(21.0, 17.8)
        path.lineTo(12.4, 12.0)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "cinema":
        _rr(p, 2.8, 5.6, 18.4, 12.8, 2.2)
        for x in (5.6, 18.4):
            for y in (8.0, 12.0, 16.0):
                p.drawEllipse(QPointF(x, y), 0.85, 0.85)
        _line(p, 8.4, 5.8, 8.4, 18.2)

    elif name == "sparkle":
        path = QPainterPath()
        path.moveTo(12.0, 3.4)
        path.quadTo(13.1, 10.9, 20.6, 12.0)
        path.quadTo(13.1, 13.1, 12.0, 20.6)
        path.quadTo(10.9, 13.1, 3.4, 12.0)
        path.quadTo(10.9, 10.9, 12.0, 3.4)
        p.drawPath(path)

    elif name == "eye":
        path = QPainterPath()
        path.moveTo(2.6, 12.0)
        path.quadTo(12.0, 3.8, 21.4, 12.0)
        path.quadTo(12.0, 20.2, 2.6, 12.0)
        p.drawPath(path)
        p.drawEllipse(QPointF(12.0, 12.0), 3.0, 3.0)

    elif name == "eye_off":
        path = QPainterPath()
        path.moveTo(2.6, 12.0)
        path.quadTo(12.0, 3.8, 21.4, 12.0)
        path.quadTo(12.0, 20.2, 2.6, 12.0)
        p.drawPath(path)
        _line(p, 4.2, 19.8, 19.8, 4.2)

    elif name == "keyboard":
        _rr(p, 2.8, 6.8, 18.4, 10.4, 2.2)
        for x in (6.2, 9.6, 13.0, 16.4):
            _line(p, x, 10.2, x + 0.6, 10.2)
        _line(p, 7.4, 13.8, 16.6, 13.8)

    elif name == "moon":
        path = QPainterPath()
        path.moveTo(16.4, 3.6)
        path.cubicTo(10.2, 4.4, 6.6, 11.4, 10.8, 16.2)
        path.cubicTo(13.6, 19.4, 18.0, 19.0, 19.8, 16.4)
        path.cubicTo(14.0, 16.6, 11.0, 10.4, 16.4, 3.6)
        p.drawPath(path)

    elif name == "flashlight":
        path = QPainterPath()
        path.moveTo(9.2, 3.4)
        path.lineTo(14.8, 3.4)
        path.lineTo(13.8, 8.2)
        path.lineTo(10.2, 8.2)
        path.closeSubpath()
        p.drawPath(path)
        _rr(p, 10.2, 8.2, 3.6, 12.4, 1.6)
        _line(p, 10.2, 12.4, 13.8, 12.4)

    elif name == "bluetooth":
        path = QPainterPath()
        path.moveTo(12.0, 3.0)
        path.lineTo(17.0, 7.4)
        path.lineTo(7.0, 16.6)
        path.moveTo(12.0, 3.0)
        path.lineTo(7.0, 7.4)
        path.lineTo(17.0, 16.6)
        path.lineTo(12.0, 21.0)
        p.drawPath(path)

    elif name == "hotspot":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(12.0, 12.0), 1.8, 1.8)
        _pen(p, color, 1.6)
        p.drawArc(QRectF(6.6, 6.6, 10.8, 10.8), 45 * 16, 90 * 16)
        p.drawArc(QRectF(6.6, 6.6, 10.8, 10.8), 225 * 16, 90 * 16)
        p.drawArc(QRectF(3.4, 3.4, 17.2, 17.2), 45 * 16, 90 * 16)
        p.drawArc(QRectF(3.4, 3.4, 17.2, 17.2), 225 * 16, 90 * 16)

    elif name == "send":
        path = QPainterPath()
        path.moveTo(3.2, 11.2)
        path.lineTo(21.0, 3.8)
        path.lineTo(13.6, 20.8)
        path.lineTo(10.6, 13.2)
        path.closeSubpath()
        p.drawPath(path)
        _line(p, 10.6, 13.2, 21.0, 3.8)

    elif name == "locate":
        p.drawEllipse(QPointF(12.0, 12.0), 6.2, 6.2)
        _line(p, 12.0, 2.4, 12.0, 5.4)
        _line(p, 12.0, 18.6, 12.0, 21.6)
        _line(p, 2.4, 12.0, 5.4, 12.0)
        _line(p, 18.6, 12.0, 21.6, 12.0)
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(12.0, 12.0), 1.6, 1.6)

    elif name == "mic":
        _rr(p, 9.4, 2.8, 5.2, 10.2, 2.6)
        path = QPainterPath()
        path.moveTo(6.2, 11.4)
        path.cubicTo(6.2, 17.4, 17.8, 17.4, 17.8, 11.4)
        p.drawPath(path)
        _line(p, 12.0, 16.6, 12.0, 21.0)
        _line(p, 9.0, 21.0, 15.0, 21.0)

    elif name == "pencil":
        _line(p, 4.2, 19.8, 8.2, 18.8)
        path = QPainterPath()
        path.moveTo(8.2, 18.8)
        path.lineTo(19.2, 7.8)
        path.lineTo(16.2, 4.8)
        path.lineTo(5.2, 15.8)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "clipboard":
        _rr(p, 5.0, 4.4, 14.0, 16.6, 2.4)
        _rr(p, 9.0, 2.6, 6.0, 3.4, 1.4)
        _line(p, 8.2, 10.0, 15.8, 10.0)
        _line(p, 8.2, 13.4, 15.8, 13.4)
        _line(p, 8.2, 16.8, 13.0, 16.8)

    else:  # 兜底：细描边圆
        p.drawEllipse(QPointF(12.0, 12.0), 7.0, 7.0)


def pixmap(name: str, size: int = 18, color: str = TEXT2, dpr: float = 2.0) -> QPixmap:
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    try:
        _draw(name, p, color)
    finally:
        p.end()
    return px


def icon(name: str, size: int = 18, color: str = TEXT2) -> QIcon:
    return QIcon(pixmap(name, size, color))


def colorize(name: str, size: int, color: str) -> QIcon:
    return QIcon(pixmap(name, size, color))
