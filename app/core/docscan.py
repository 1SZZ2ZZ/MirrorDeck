"""文档扫描：自动找纸张四角、透视拉平、增强后保存为 JPG。

参考项目 NectarLink 的 DocumentScannerProcessor 是纯 Kotlin 实现；这里按同样
的思路用 PIL 做一个轻量版，不额外引入 OpenCV/NumPy，打包体积不变。
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]


def _default_quad() -> Quad:
    return ((0.07, 0.07), (0.93, 0.07), (0.93, 0.93), (0.07, 0.93))


def _dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _order(points: Iterable[Point]) -> Quad:
    pts = list(points)
    if len(pts) != 4:
        return _default_quad()
    tl = min(pts, key=lambda p: p[0] + p[1])
    br = max(pts, key=lambda p: p[0] + p[1])
    rest = [p for p in pts if p is not tl and p is not br]
    if len(rest) != 2:
        rest = sorted(pts, key=lambda p: p[0] + p[1])[1:3]
    tr = min(rest, key=lambda p: p[1] - p[0])
    bl = max(rest, key=lambda p: p[1] - p[0])
    return (tl, tr, br, bl)


def _area(quad: Quad) -> float:
    total = 0.0
    for i in range(4):
        x1, y1 = quad[i]
        x2, y2 = quad[(i + 1) % 4]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _valid(quad: Quad) -> bool:
    if any(not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0) for x, y in quad):
        return False
    if _area(quad) < 0.12:
        return False
    for i in range(4):
        prev = quad[(i + 3) % 4]
        cur = quad[i]
        nxt = quad[(i + 1) % 4]
        ux, uy = prev[0] - cur[0], prev[1] - cur[1]
        vx, vy = nxt[0] - cur[0], nxt[1] - cur[1]
        lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
        if lu < 0.05 or lv < 0.05:
            return False
        cosang = max(-1.0, min(1.0, (ux * vx + uy * vy) / (lu * lv)))
        angle = math.degrees(math.acos(cosang))
        if not (45.0 <= angle <= 135.0):
            return False
    return True


def _otsu(values: list[int]) -> int:
    hist = [0] * 256
    for v in values:
        hist[max(0, min(255, int(v)))] += 1
    total = len(values)
    if not total:
        return 128
    sum_all = sum(i * hist[i] for i in range(256))
    sum_b = 0.0
    wb = 0
    best = -1.0
    threshold = 128
    for t in range(256):
        wb += hist[t]
        if not wb:
            continue
        wf = total - wb
        if not wf:
            break
        sum_b += t * hist[t]
        mb = sum_b / wb
        mf = (sum_all - sum_b) / wf
        between = wb * wf * (mb - mf) ** 2
        if between > best:
            best = between
            threshold = t
    return threshold


def detect_document_quad(image: Image.Image) -> Quad:
    """在整张图里找最像纸张的四角；找不到就返回画面内缩 7% 的默认框。"""
    try:
        gray = image.convert("L")
        longest = max(gray.size)
        if longest > 220:
            scale = 220.0 / longest
            gray = gray.resize(
                (max(16, int(gray.width * scale)), max(16, int(gray.height * scale))),
                Image.Resampling.BILINEAR,
            )
        gray = gray.filter(ImageFilter.GaussianBlur(1.2))
        w, h = gray.size
        raw = list(gray.getdata())
        th = _otsu(raw)
        # 文档通常是画面里较亮的一块；如果亮块几乎铺满，就换暗块试试。
        masks = [raw[i] > th for i in range(len(raw))]
        if sum(masks) / len(masks) > 0.94:
            masks = [raw[i] <= th for i in range(len(raw))]
        if sum(masks) / len(masks) < 0.12:
            return _default_quad()

        pts = [(x, y) for y in range(h) for x in range(w) if masks[y * w + x]]
        if len(pts) < 16:
            return _default_quad()
        # 只保留亮块边界，内部点会把四角“拉圆”。
        boundary = []
        for x, y in pts:
            if x <= 0 or y <= 0 or x >= w - 1 or y >= h - 1:
                boundary.append((x, y))
                continue
            if not (masks[(y - 1) * w + x] and masks[(y + 1) * w + x]
                    and masks[y * w + x - 1] and masks[y * w + x + 1]):
                boundary.append((x, y))
        if len(boundary) < 16:
            boundary = pts

        cx = sum(p[0] for p in boundary) / len(boundary)
        cy = sum(p[1] for p in boundary) / len(boundary)
        mu20 = sum((p[0] - cx) ** 2 for p in boundary)
        mu02 = sum((p[1] - cy) ** 2 for p in boundary)
        mu11 = sum((p[0] - cx) * (p[1] - cy) for p in boundary)
        theta = 0.5 * math.atan2(2.0 * mu11, mu20 - mu02)
        ct, st = math.cos(theta), math.sin(theta)
        xi = [(p[0] - cx) * ct + (p[1] - cy) * st for p in boundary]
        eta = [-(p[0] - cx) * st + (p[1] - cy) * ct for p in boundary]
        sx = max(1.0, math.sqrt(sum(v * v for v in xi) / len(xi)))
        sy = max(1.0, math.sqrt(sum(v * v for v in eta) / len(eta)))
        scored = [((xi[i] / sx) + (eta[i] / sy), (xi[i] / sx) - (eta[i] / sy), boundary[i])
                  for i in range(len(boundary))]
        picks = [
            min(scored, key=lambda t: t[0])[2],
            max(scored, key=lambda t: t[1])[2],
            max(scored, key=lambda t: t[0])[2],
            min(scored, key=lambda t: t[1])[2],
        ]
        quad = _order((x / max(1, w - 1), y / max(1, h - 1)) for x, y in picks)
        return quad if _valid(quad) else _default_quad()
    except Exception:
        return _default_quad()


def _perspective_coeffs(dst: Quad, src: Quad) -> tuple[float, ...]:
    """求 PIL Image.transform(PERSPECTIVE) 的 8 个系数：输出坐标 -> 原图坐标。"""
    # PIL 的方程是 (x,y) -> (u,v)；未知量是 a,b,c,d,e,f,g,h
    rows: list[list[float]] = []
    for (x, y), (u, v) in zip(dst, src):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    for col in range(8):
        pivot = max(range(col, 8), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError("文档四角退化，无法拉平")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        div = rows[col][col]
        for j in range(col, 9):
            rows[col][j] /= div
        for r in range(8):
            if r == col:
                continue
            mul = rows[r][col]
            if abs(mul) < 1e-15:
                continue
            for j in range(col, 9):
                rows[r][j] -= mul * rows[col][j]
    return tuple(rows[i][8] for i in range(8))


def rectify_document(image: Image.Image, quad: Quad | None = None, enhance: bool = True) -> Image.Image:
    rgb = image.convert("RGB")
    q = _order(quad or detect_document_quad(rgb))
    w, h = rgb.size
    src = [(x * (w - 1), y * (h - 1)) for x, y in q]
    dst_w = max(64, int(max(_dist(src[0], src[1]), _dist(src[3], src[2]))))
    dst_h = max(64, int(max(_dist(src[0], src[3]), _dist(src[1], src[2]))))
    longest = max(dst_w, dst_h)
    if longest > 2400:
        scale = 2400.0 / longest
        dst_w = max(64, int(dst_w * scale))
        dst_h = max(64, int(dst_h * scale))
    dst = ((0.0, 0.0), (float(dst_w - 1), 0.0), (float(dst_w - 1), float(dst_h - 1)), (0.0, float(dst_h - 1)))
    coeffs = _perspective_coeffs(dst, src)
    out = rgb.transform((dst_w, dst_h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    if enhance:
        out = ImageOps.autocontrast(out, cutoff=1)
        out = ImageEnhance.Contrast(out).enhance(1.18)
        out = ImageEnhance.Sharpness(out).enhance(1.15)
    return out


def qimage_to_pil(qimage) -> Image.Image:
    """QImage -> PIL；不依赖 QApplication，可在后台线程调用。"""
    from PySide6.QtGui import QImage

    if qimage is None or qimage.isNull():
        raise ValueError("没有可保存的画面")
    img = qimage.convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(img.bits())
    return Image.frombuffer(
        "RGBA", (img.width(), img.height()), data, "raw", "RGBA", img.bytesPerLine(), 1
    ).convert("RGB")


def save_scanned(qimage, destination: Path) -> tuple[Path, tuple[int, int]]:
    """把当前画面裁成扫描件并写入 destination，返回文件与输出尺寸。"""
    src = qimage_to_pil(qimage)
    quad = detect_document_quad(src)
    out = rectify_document(src, quad, enhance=True)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    out.save(destination, "JPEG", quality=92, optimize=True)
    return destination, out.size
