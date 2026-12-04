"""投屏画布：空状态、画面绘制、原生窗口挂载区域、水印浮层。

画面永远是等比绘制，绝不拉伸；多出来的区域按“填充模式”处理：
- smart：画面自身虚化铺底 + 居中等比前景（追剧默认，最不像黑边）；
- fit：近黑底 + 极淡的环境光晕；
- crop：铺满裁切，开了字幕安全区就从底部对齐，避免把字幕裁掉。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import ACCENT, BORDER, TEXT3


class VideoCanvas(QWidget):
    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 260)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setAcceptDrops(True)
        self._mode = "idle"  # idle / image / embed
        self._frame: QImage | None = None
        self._aspect = 9 / 19.5
        self._wm: dict = {}
        self._hint = ""
        self._placeholder = ""
        self._notice = ""
        self._fill = "smart"
        self._subtitle_safe = True
        # 纯黑边：全屏看片时上下左右不要虚化环境光，就是干净的黑
        self._pure_black = True
        self._bare = False
        self._frame_seq = 0
        self._bd: QImage | None = None
        self._bd_seq = -1
        # 最近一次绘制用的「目标矩形 / 源矩形」，反向控制靠它把鼠标点换算成手机坐标
        self._paint_dst: QRectF | None = None
        self._paint_src: QRectF | None = None
        # 自动裁掉手机端自带的黑边（播放器自己的左右/上下留边），
        # 不裁的话竖屏手机看横屏视频时，画面两侧会一直挂着两条黑杠。
        # 默认就自动裁黑边：片源本身左右带黑边时（手机横屏播放器很常见），
        # 不裁的话电脑上会一直挂着两条黑杠；用户不想裁时再手动关。
        self._trim_on = True
        self._trim = (0.0, 0.0, 0.0, 0.0)
        self._trim_hist: list[tuple] = []
        self._trim_frame = -1
        self._trim_seq = -1
        self._trim_tick = 0
        # 定档：连上后先给 1.5 秒左右把量，量稳了就钉死，整场不再动。
        # 之前是每 1.5 秒允许再调一次，只要片子暗部一闪、字幕一进，裁切量就在两个值之间来回切，
        # 宽度铺满下裁切宽度一变就会带着画面缩放，看起来就是"一直在上下动"。
        self._trim_locked = False
        self._trim_lock_at = 0
        self._trim_wait = 0
        # 只认真实画面：加载页/纯黑屏不能拿来定黑边，否则会把“没有画面”当成
        # “没有黑边”钉死，等真正的片源出来又要等它重新量。
        self._content_seen = False
        # 定档后连续几次都量出不一样的裁切量，说明画面换了形态（进播放器全屏、切横屏片子），
        # 这时必须松档重量，不然整场都挂着两条黑杠
        self._trim_drift = 0
        self.host = QWidget(self)
        self.host.setStyleSheet("background: #000000;")
        self.host.hide()

    # ---------------------------------------------------------------- state
    def set_idle(self, hint: str = "") -> None:
        self._mode = "idle"
        self._frame = None
        self._hint = hint
        self._placeholder = ""
        self.host.hide()
        self.update()

    def set_placeholder(self, text: str) -> None:
        self._mode = "placeholder"
        self._frame = None
        self._placeholder = text
        self.host.hide()
        self.update()

    def set_notice(self, text: str) -> None:
        """在画面顶上挂一条提示（不清屏）：信号卡住时压在最后一帧上，别让人以为程序死了。"""
        if text == self._notice:
            return
        self._notice = text
        self.update()

    def set_embed_host(self) -> QWidget:
        self._mode = "embed"
        self._frame = None
        self.host.show()
        self.host.raise_()
        self._fit_host()
        self.update()
        return self.host

    def set_frame(self, image: QImage) -> None:
        if image.isNull():
            return
        if self._mode != "image":
            self._mode = "image"
            self.host.hide()
        if self._frame is not None and (
            image.width() != self._frame.width() or image.height() != self._frame.height()
        ):
            # 分辨率变了（转屏、改清晰度）就重新量黑边，别沿用上一种画幅的裁切量
            self._trim = (0.0, 0.0, 0.0, 0.0)
            self._trim_hist = []
            self._trim_seq = -1
            self._trim_tick = 0
            self._trim_locked = False
            self._trim_lock_at = self._frame_seq + 90
            self._trim_wait = 0
            self._trim_drift = 0
            self._content_seen = False
            self._bd = None
        self._frame = image
        self._frame_seq += 1
        self._aspect = image.width() / max(1, image.height())
        self.update()

    def set_fill(self, mode: str, subtitle_safe: bool = True) -> None:
        """切换画面填充方式；只影响绘制，不动码流。"""
        self._fill = mode if mode in ("smart", "fit", "crop", "width") else "smart"
        self._subtitle_safe = bool(subtitle_safe)
        self._bd = None
        self.update()

    def set_pure_black(self, on: bool) -> None:
        """上下补边用纯黑还是虚化环境光；全屏看片要纯黑。"""
        on = bool(on)
        if on == self._pure_black:
            return
        self._pure_black = on
        self.update()

    def set_trim_black(self, on: bool) -> None:
        """自动识别并裁掉画面自带的纯黑边（手机播放器的左右/上下留边）。"""
        self._trim_on = bool(on)
        if not on:
            self._trim = (0.0, 0.0, 0.0, 0.0)
            self._trim_hist = []
            self._trim_seq = -1
        else:
            self.retrim()
        self._bd = None
        self.update()

    def retrim(self) -> None:
        """重新量一次黑边（换片源、播放器进了全屏时用右键菜单手动触发）。"""
        self._trim_hist = []
        self._trim_seq = -1
        self._trim_tick = 0
        self._trim_locked = False
        self._trim_lock_at = self._frame_seq + 60
        self._trim_wait = 0
        self._trim_drift = 0
        self._content_seen = False
        self._bd = None
        self.update()

    def set_bare(self, bare: bool) -> None:
        """观影模式：去掉卡片边框与圆角，画面直接铺满窗口。"""
        self._bare = bool(bare)
        self.update()

    def set_watermark(self, cfg: dict) -> None:
        self._wm = dict(cfg or {})
        self.update()

    def mode(self) -> str:
        return self._mode

    # --------------------------------------------------------------- 去黑边
    def _compute_trim(self) -> tuple[float, float, float, float]:
        """从画面四边往里扫，找出连续的纯黑条（0~0.24 之间，最多各边裁 24%）。"""
        if not self._trim_on or self._frame is None:
            return (0.0, 0.0, 0.0, 0.0)
        if self._trim_seq == self._frame_seq:
            return self._trim
        # 每 6 帧算一次就够了（30fps 下 5 次/秒），但第一帧要立刻算出来，不能等
        self._trim_tick += 1
        if self._trim_tick % 6 != 1:
            return self._trim
        self._trim_seq = self._frame_seq
        img = self._frame
        tw = 320
        th = max(8, int(tw * img.height() / max(1, img.width())))
        small = img.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        small = small.convertToFormat(QImage.Format_RGB32)
        raw = small.constBits()
        buf = raw if isinstance(raw, (bytes, bytearray)) else bytes(raw)
        bpl = small.bytesPerLine()

        def col_dark(x: int) -> bool:
            for y in range(th):
                i = y * bpl + x * 4
                if buf[i] + buf[i + 1] + buf[i + 2] > 39:
                    return False
            return True

        def row_dark(y: int) -> bool:
            base = y * bpl
            for x in range(tw):
                i = base + x * 4
                if buf[i] + buf[i + 1] + buf[i + 2] > 39:
                    return False
            return True

        def run(getter, n: int, cap: float) -> float:
            k = 0
            while k < n and getter(k) and k < n * 0.9:
                k += 1
            if not k:
                return 0.0
            # 按实际黑边宽度裁，不再多裁一格：多裁会把画面比例裁窄，
            # 等比放进 16:9 窗口时又会在两边补出新的细黑边。
            return min(k / n, cap)

        # 先判断“到底有没有画面”：加载页、纯黑屏不参与量黑边，也不定档。
        # 只看平均亮度不够——黑底上一个小转圈/一行加载文字也能把均值拉过 6，
        # 于是把加载页当成片源量了黑边，真正画面出来时裁切是错的。
        step = 4
        total = 0
        count = 0
        lit = 0
        for y in range(0, th, step):
            base = y * bpl
            for x in range(0, tw, step):
                i = base + x * 4
                s = buf[i] + buf[i + 1] + buf[i + 2]
                total += s
                count += 1
                if s > 24:
                    lit += 1
        mean = total / (3.0 * count) if count else 0.0
        lit_ratio = lit / count if count else 0.0
        if mean < 5.0 or lit_ratio < 0.02:
            return self._trim
        if not self._content_seen:
            # 第一次看到真实画面：从现在开始重新计时，给 1.5 秒量稳定再定档。
            self._content_seen = True
            self._trim_hist = []
            self._trim_locked = False
            self._trim_lock_at = self._frame_seq + 90
            self._trim_wait = 0
            self._trim_drift = 0

        # 上限放到 0.46：竖屏手机里播横屏影片时，上下黑边各占四成，
        # 原来卡在 24% 就永远裁不掉，电脑上一直是"中间一条 + 大片黑边"。
        l = run(col_dark, tw, 0.46)
        r = run(lambda i: col_dark(tw - 1 - i), tw, 0.46)
        t = run(row_dark, th, 0.46)
        b = run(lambda i: row_dark(th - 1 - i), th, 0.46)

        def col_mean(x: int) -> float:
            x = max(0, min(tw - 1, x))
            return sum(buf[y * bpl + x * 4] + buf[y * bpl + x * 4 + 1] + buf[y * bpl + x * 4 + 2]
                       for y in range(th)) / (3.0 * th)

        def row_mean(y: int) -> float:
            y = max(0, min(th - 1, y))
            base = y * bpl
            return sum(buf[base + x * 4] + buf[base + x * 4 + 1] + buf[base + x * 4 + 2]
                       for x in range(tw)) / (3.0 * tw)

        # 紧挨着黑边的那一段必须是有内容的（够亮），否则整屏暗场景会被当成黑边一直往里裁。
        # 阈值不能按“正常亮度”定：科幻片、夜景画面边缘本身就只有十几的亮度，
        # 卡 26 会把真正的画面边缘当成黑边，结果左右两条黑杠永远裁不掉。
        # 纯黑条的平均亮度是 0，这里只要明显高于 0 就认作内容。
        def brightest(getter, start: int, span: int, limit: int) -> float:
            best = 0.0
            for i in range(max(0, start), min(limit, start + span)):
                best = max(best, getter(i))
            return best

        span_x = max(2, int(tw * 0.03))
        span_y = max(2, int(th * 0.03))
        if l > 0 and brightest(col_mean, int(l * tw) + 1, span_x, tw) < 8:
            l = 0.0
        if r > 0 and brightest(col_mean, tw - 1 - int(r * tw) - 1, span_x, tw) < 8:
            r = 0.0
        if t > 0 and brightest(row_mean, int(t * th) + 1, span_y, th) < 8:
            t = 0.0
        if b > 0 and brightest(row_mean, th - 1 - int(b * th) - 1, span_y, th) < 8:
            b = 0.0

        # 裁完至少要留一成多的画面：竖屏手机放横屏片，内容本来就只有两成高，
        # 门槛卡太高(0.45)就整块放弃，等于白裁
        if 1 - l - r < 0.12 or 1 - t - b < 0.12:
            l = r = t = b = 0.0
        raw_trim = (l, t, r, b)
        if self._trim_locked:
            # 已经定档，但每 6 帧还是顺手复核一次：黑边明显变了就松档重量。
            # 追剧时刚从竖屏桌面切进播放器，画面还是 1080×2400 没变分辨率，
            # 只靠"分辨率变了才重量"根本发现不了，画面就一直卡在竖屏比例上。
            if max(abs(raw_trim[i] - self._trim[i]) for i in range(4)) > 0.08:
                self._trim_drift += 1
                if self._trim_drift >= 2:
                    # 换剧/换集不做几秒的慢过渡：连续两次量到不同就直接切到新黑边，
                    # 否则每一集开头都要先挂着上一集比例的黑边，等半天才正常。
                    self._trim = raw_trim
                    self._trim_drift = 0
                    self._bd = None
            else:
                self._trim_drift = 0
            return self._trim
        # 连续 3 次量出来一致才认：视频里偶尔闪一条黑边、字幕进出，单帧就改会跳
        self._trim_hist.append(raw_trim)
        if len(self._trim_hist) > 3:
            self._trim_hist.pop(0)
        if self._frame_seq >= self._trim_lock_at:
            if not any(self._trim) and self._trim_wait < 3:
                # 还没量到黑边（视频可能刚起播，播放器还没进全屏）：再等 1.5 秒重来，
                # 免得一上来就把"不裁"钉死，之后两条黑杠一直挂着
                self._trim_wait += 1
                self._trim_lock_at = self._frame_seq + 45
                return self._trim
            # 前 1.5~2 秒量完就钉死，之后只有转屏/换清晰度或右键「重新检测黑边」才会再量
            self._trim_locked = True
            self._trim_hist = []
            return self._trim
        if len(self._trim_hist) < 3:
            return self._trim
        base = self._trim_hist[0]
        if any(max(abs(r_[i] - base[i]) for i in range(4)) > 0.01 for r_ in self._trim_hist[1:]):
            return self._trim
        target = tuple(sum(r_[i] for r_ in self._trim_hist) / 3.0 for i in range(4))
        if max(abs(target[i] - self._trim[i]) for i in range(4)) < 0.02:
            return self._trim
        # 定档前直接切到位，不做缓动：缓动本身就是一段肉眼可见的位移
        self._trim = target
        self._bd = None
        return self._trim

    def _advance_trim(self) -> None:
        """保留接口：裁切量已经改成「定档前切到位」，这里不再做任何缓动。"""
        return

    def _src_px(self) -> QRectF:
        l, t, r, b = self._trim if self._trim_on else (0.0, 0.0, 0.0, 0.0)
        fw = self._frame.width()
        fh = max(1, self._frame.height())
        return QRectF(
            l * fw,
            t * fh,
            max(1.0, (1 - l - r) * fw),
            max(1.0, (1 - t - b) * fh),
        )

    # -------------------------------------------------------------- geometry
    def _fit_host(self) -> None:
        r = self.rect().adjusted(1, 1, -1, -1)
        self.host.setGeometry(r)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit_host()

    # ---------------------------------------------------------------- paint
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._bare:
            r = QRectF(self.rect())
            p.fillRect(self.rect(), QColor("#000000"))
        else:
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            p.setPen(QPen(QColor(BORDER), 1))
            p.setBrush(QColor("#0A0C0F"))
            p.drawRoundedRect(r, 10, 10)

        if self._mode == "image" and self._frame is not None:
            p.save()
            path_r = r.adjusted(1, 1, -1, -1) if not self._bare else r
            p.setClipRect(path_r)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            self._paint_frame(p, path_r)
            p.restore()
        elif self._mode == "idle":
            self._paint_grid(p, r)
        elif self._mode == "placeholder":
            self._paint_placeholder(p, r)

        if self._wm.get("enabled") and self._mode == "image" and self._wm.get("text"):
            self._paint_watermark(p, r)

        if self._notice:
            self._paint_notice(p, r)

    def _paint_notice(self, p: QPainter, area: QRectF) -> None:
        text = self._notice
        p.save()
        f = QFont(p.font())
        f.setPixelSize(13)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        fm = QFontMetrics(f)
        tw = min(int(area.width()) - 40, fm.horizontalAdvance(text) + 46)
        th = 34
        x = area.x() + (area.width() - tw) / 2
        y = area.y() + 18
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(10, 12, 16, 216))
        p.drawRoundedRect(QRectF(x, y, tw, th), 17, 17)
        p.setPen(QPen(QColor(ACCENT), 1))
        p.drawRoundedRect(QRectF(x, y, tw, th), 17, 17)
        p.setBrush(QColor(ACCENT))
        p.drawEllipse(QPointF(x + 15, y + th / 2), 3.4, 3.4)
        p.setPen(QColor("#E7EAF0"))
        p.drawText(
            QRectF(x + 26, y, tw - 34, th),
            Qt.AlignVCenter | Qt.AlignLeft,
            fm.elidedText(text, Qt.ElideRight, tw - 34),
        )
        p.restore()

    def _fit_rect(self, area: QRectF) -> QRectF:
        src = self._src_px()
        fw = src.width()
        fh = max(1.0, src.height())
        scale = min(area.width() / fw, area.height() / fh)
        tw, th = fw * scale, fh * scale
        return QRectF(
            area.x() + (area.width() - tw) / 2,
            area.y() + (area.height() - th) / 2,
            tw,
            th,
        )

    def _cover_rect(self, area: QRectF) -> QRectF:
        src = self._src_px()
        fw = src.width()
        fh = max(1.0, src.height())
        scale = max(area.width() / fw, area.height() / fh)
        tw, th = fw * scale, fh * scale
        x = area.x() + (area.width() - tw) / 2
        y = area.y() + (area.height() - th) / 2
        if self._subtitle_safe:
            # 字幕通常在画面底部：裁切时对底部对齐，只裁上方
            y = area.bottom() - th
        return QRectF(x, y, tw, th)

    def _backdrop(self, area: QRectF) -> QImage:
        """把当前帧缩成一个很小的图，再由 QPainter 平滑放大成“虚化铺底”。"""
        if self._bd is not None and self._bd_seq == self._frame_seq:
            return self._bd
        w = max(8, int(area.width() // 14))
        h = max(8, int(area.height() // 14))
        bd = QImage(w, h, QImage.Format_RGB32)
        bd.fill(QColor(0, 0, 0))
        p = QPainter(bd)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(0, 0, w, h), self._frame, self._src_px())
        p.end()
        self._bd = bd
        self._bd_seq = self._frame_seq
        return bd

    def _crop_loss(self, area: QRectF) -> float:
        """铺满裁切会丢掉多少画面（0 = 一点不丢，0.7 = 丢掉七成）。"""
        src = self._src_px()
        fw = src.width()
        fh = max(1.0, src.height())
        scale = max(area.width() / fw, area.height() / fh)
        tw, th = fw * scale, fh * scale
        # 两个方向各保留多少，乘起来就是留下的画面占比
        keep = (area.width() / tw) * (area.height() / th)
        return 1.0 - keep

    def _paint_width(self, p: QPainter, area: QRectF, src: QRectF) -> None:
        """宽度铺满：左右绝不留黑边。画面不够高 → 上下补黑；画面更高 → 上下各裁一点。"""
        p.fillRect(area, QColor("#000000"))
        scale = area.width() / max(1.0, src.width())
        th = src.height() * scale
        if th > area.height() * 1.35:
            # 画面比窗口高太多（比如竖屏手机投进横屏窗口）：硬铺满会切掉一大半内容，
            # 这时退回等比完整显示，多出来的留黑边。
            dst = self._fit_rect(area)
            p.drawImage(dst, self._frame, src)
            self._paint_dst, self._paint_src = dst, src
            return
        if th <= area.height() + 0.5:
            y = area.y() + (area.height() - th) / 2
            dst = QRectF(area.x(), y, area.width(), th)
            p.drawImage(dst, self._frame, src)
            self._paint_dst, self._paint_src = dst, src
        else:
            vis = area.height() / scale
            sy = src.y() + (src.height() - vis) / 2
            s = QRectF(src.x(), sy, src.width(), vis)
            p.drawImage(area, self._frame, s)
            self._paint_dst, self._paint_src = QRectF(area), s

    def _paint_frame(self, p: QPainter, area: QRectF) -> None:
        frame = self._frame
        # 先量黑边、再缓动、再画：三步分开，画面才不会一上一下地抖
        self._compute_trim()
        self._advance_trim()
        src = self._src_px()
        if self._fill == "width":
            self._paint_width(p, area, src)
            return
        # 竖屏手机横着看的时候，铺满会把上下切掉一大半（就是“画面怎么成这样了”那种观感）。
        # 丢掉一半以上就说明这个窗口根本装不下，改用自适应，别把画面切得莫名其妙。
        if self._fill == "crop" and self._crop_loss(area) <= 0.5:
            dst = self._cover_rect(area)
            p.drawImage(dst, frame, src)
            self._paint_dst, self._paint_src = dst, src
            return

        if self._fill in ("smart", "crop"):
            # 自适应/铺满兜底：完整画面居中，空出来的边一律纯黑。
            # 不再拿画面做半透明虚化铺底，否则暗部会透出一层灰糊，看着像蒙了玻璃。
            p.fillRect(area, QColor("#000000"))
            dst = self._fit_rect(area)
            p.drawImage(dst, frame, src)
            self._paint_dst, self._paint_src = dst, src
            return

        # fit：近黑底 + 一点点从画面借来的环境光，避免死黑边
        if self._pure_black:
            p.fillRect(area, QColor("#000000"))
        else:
            p.fillRect(area, QColor("#08090C"))
            bd = self._backdrop(area)
            p.setOpacity(0.16)
            p.drawImage(area, bd)
            p.setOpacity(1.0)
        dst = self._fit_rect(area)
        p.drawImage(dst, frame, src)
        self._paint_dst, self._paint_src = dst, src

    def _paint_grid(self, p: QPainter, r: QRectF) -> None:
        p.save()
        path = QRectF(r).adjusted(1, 1, -1, -1)
        p.setClipRect(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 10))
        step = 26
        x = int(path.left()) + 8
        while x < path.right():
            y = int(path.top()) + 8
            while y < path.bottom():
                p.drawEllipse(QPointF(x, y), 0.9, 0.9)
                y += step
            x += step
        p.restore()

    def _paint_placeholder(self, p: QPainter, r: QRectF) -> None:
        p.save()
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QPen(QColor(TEXT3), 1))
        p.drawText(r, Qt.AlignCenter, self._placeholder)
        p.restore()

    def _paint_watermark(self, p: QPainter, r: QRectF) -> None:
        cfg = self._wm
        text = str(cfg.get("text", ""))
        if not text:
            return
        p.save()
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(int(cfg.get("size", 15)))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        m = 18
        pos = str(cfg.get("position", "br"))
        x = r.left() + m if pos in ("tl", "bl") else r.right() - tw - m
        y = r.top() + m + th if pos in ("tl", "tr") else r.bottom() - m
        alpha = int(255 * max(10, min(100, int(cfg.get("opacity", 55)))) / 100)
        p.setPen(QColor(0, 0, 0, int(alpha * 0.5)))
        p.drawText(QPointF(x + 1, y + 1), text)
        p.setPen(QColor(255, 255, 255, alpha))
        p.drawText(QPointF(x, y), text)
        p.restore()

    # --------------------------------------------------------------- events
    def content_aspect(self) -> float | None:
        """裁掉手机自带黑边后，画面本身的宽高比；还没有画面时返回 None。

        画面窗口靠它决定自己该多大：竖屏手机里播横屏片子时，
        整块屏幕是竖的，但真正的内容是横的，窗口按内容走才不会变成一条。
        """
        if self._frame is None:
            return None
        self._compute_trim()
        src = self._src_px()
        return src.width() / max(1.0, src.height())

    def screen_ratio(self, pos: QPointF, clamp: bool = False) -> tuple[float, float] | None:
        """把控件坐标换算成手机屏幕的 0~1 比例；点在黑边/虚化底上返回 None。

        画面是等比居中（或按填充模式裁切）绘制的，直接拿控件宽高算比例会整体偏掉，
        竖屏手机塞进横屏窗口时尤其明显——点中间会落到手机屏幕靠边的位置。
        """
        dst, src = self._paint_dst, self._paint_src
        frame = self._frame
        if dst is None or src is None or frame is None:
            return None
        fw, fh = frame.width(), max(1, frame.height())
        if dst.width() <= 0 or dst.height() <= 0 or src.width() <= 0 or src.height() <= 0:
            return None
        u = (pos.x() - dst.x()) / dst.width()
        v = (pos.y() - dst.y()) / dst.height()
        if u < -0.02 or u > 1.02 or v < -0.02 or v > 1.02:
            if not clamp:
                return None
        u = max(0.0, min(1.0, u))
        v = max(0.0, min(1.0, v))
        sx = (src.x() + u * src.width()) / fw
        sy = (src.y() + v * src.height()) / fh
        return max(0.0, min(1.0, sx)), max(0.0, min(1.0, sy))

    def mouseDoubleClickEvent(self, e) -> None:
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(e)

    def grab_frame(self) -> QImage:
        """取当前可见画面（用于快照/录制）。"""
        if self._mode == "image" and self._frame is not None:
            return QImage(self._frame)
        return self.grab().toImage()

