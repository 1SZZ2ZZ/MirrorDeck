"""矢量图标：全部用 QPainter 现画，避免图标字体与位图造成的“模板感”。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .theme import TEXT2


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

    if name == "cast":
        _rr(p, 3.0, 4.6, 18.0, 12.4, 2.4)
        _line(p, 8.6, 20.6, 15.4, 20.6)
        _line(p, 12.0, 17.0, 12.0, 20.6)
        p.drawArc(QRectF(5.4, 12.2, 5.6, 5.6), 90 * 16, 90 * 16)
        p.drawEllipse(QPointF(6.6, 16.2), 0.9, 0.9)

    elif name == "monitor":
        _rr(p, 2.6, 4.2, 18.8, 12.4, 2.2)
        _line(p, 12.0, 16.6, 12.0, 20.4)
        _line(p, 8.4, 20.4, 15.6, 20.4)

    elif name == "phone":
        _rr(p, 7.2, 2.4, 9.6, 19.2, 2.6)
        _line(p, 10.9, 18.4, 13.1, 18.4)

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
        for r in (8.4, 5.6, 2.8):
            p.drawArc(QRectF(12 - r, 17.2 - r, r * 2, r * 2), 42 * 16, 96 * 16)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 17.2), 1.25, 1.25)
        p.setBrush(Qt.NoBrush)

    elif name == "usb":
        _line(p, 12.0, 20.8, 12.0, 8.4)
        p.drawEllipse(QPointF(12.0, 5.6), 2.1, 2.1)
        _line(p, 12.0, 15.4, 8.0, 12.2)
        p.drawEllipse(QPointF(7.4, 11.2), 1.4, 1.4)
        _line(p, 12.0, 12.6, 16.2, 9.4)
        p.drawRect(QRectF(15.2, 6.6, 2.4, 2.4))

    elif name == "close":
        _line(p, 6.4, 6.4, 17.6, 17.6)
        _line(p, 17.6, 6.4, 6.4, 17.6)

    elif name == "check":
        _line(p, 4.8, 12.6, 9.8, 17.4)
        _line(p, 9.8, 17.4, 19.4, 6.8)

    elif name == "chevron":
        _line(p, 9.6, 5.4, 16.2, 12.0)
        _line(p, 16.2, 12.0, 9.6, 18.6)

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
