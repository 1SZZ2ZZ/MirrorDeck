"""二维码渲染：把配对链接画成干净的方形码。

自己按 qrcode 的模块矩阵填方块，不再借 Pillow 生成位图——省掉一整个图像库，
而且方块是整数倍绘制，边缘比缩放大图更实。
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap

DARK = "#0F1317"
LIGHT = "#FFFFFF"


def qr_pixmap(text: str, size: int = 216) -> QPixmap:
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M
    except ImportError:
        return QPixmap()
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=1, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    if n <= 0:
        return QPixmap()
    # 每格按整数像素画，再整体缩放到目标尺寸，扫描识别比直接缩略图更稳
    cell = max(2, size // max(1, n) + 1)
    pm = QPixmap(n * cell, n * cell)
    pm.fill(QColor(LIGHT))
    p = QPainter(pm)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(DARK))
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                p.drawRect(QRect(x * cell, y * cell, cell, cell))
    p.end()
    return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
