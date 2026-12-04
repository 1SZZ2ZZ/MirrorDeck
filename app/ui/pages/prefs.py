"""设置页：左侧固定导航 + 右侧独立设置面板。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...constants import PERMISSION_ITEMS, POSITIONS
from ...core import tools
from ...core import wintoast
from ...core.recorder import draw_watermark
from ...paths import VERSION, config_path
from ...settings import CFG
from .. import icons
from ..cinema import CinemaSettings
from ..theme import ACCENT, BORDER, ERR, OK, TEXT, TEXT2, TEXT3, WARN
from ..widgets import Chip, ElidedLabel, HLine, IconButton, Segmented, ToggleSwitch
from .common import body, card, h3, mono, mute, page_header


class PermRow(QWidget):
    def __init__(self, item: dict, app, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setSpacing(14)
        box = QVBoxLayout()
        box.setSpacing(2)
        name = QLabel(item["name"])
        name.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        box.addWidget(name)
        desc = QLabel(item["desc"])
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        box.addWidget(desc)
        lay.addLayout(box, 1)
        self.switch = ToggleSwitch(checked=CFG.perm(item["key"]))
        self.switch.toggled.connect(lambda on, k=item["key"]: app.set_permission(k, on))
        lay.addWidget(self.switch, 0, Qt.AlignVCenter)


class HistoryRow(QWidget):
    def __init__(self, rec, app, parent=None):
        super().__init__(parent)
        self.rec = rec
        self.app = app
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 7, 0, 7)
        lay.setSpacing(12)
        icon = QLabel()
        icon.setFixedSize(32, 32)
        icon.setAlignment(Qt.AlignCenter)
        icon.setPixmap(icons.pixmap("usb" if rec.kind == "usb" else "phone", 16, TEXT2))
        icon.setStyleSheet("background: #1A1F27; border: 1px solid #242B35; border-radius: 8px;")
        lay.addWidget(icon)
        box = QVBoxLayout()
        box.setSpacing(1)
        name = QLabel(rec.name or rec.serial)
        name.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        box.addWidget(name)
        sub = QLabel(f"{rec.serial} · {rec.last_seen_text()} · 已连接 {rec.count} 次")
        sub.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        box.addWidget(sub)
        lay.addLayout(box, 1)
        lay.addWidget(Chip("有线" if rec.kind == "usb" else "无线", "ok" if rec.kind == "usb" else "info"))
        conn = QPushButton("连接")
        conn.setCursor(Qt.PointingHandCursor)
        conn.setFixedHeight(26)
        conn.clicked.connect(lambda: app.connect_record(rec))
        lay.addWidget(conn)
        rm = IconButton("trash", "从历史中移除", 26, 13)
        rm.clicked.connect(lambda: app.forget_record(rec))
        lay.addWidget(rm)


class NavItem(QWidget):
    """设置侧栏条目：图标 + 文字 + 可选计数，选中时整行琥珀底。

    参考项目的做法是「图标在左、文字在右，选中项铺满一条圆角底」，
    这里按深色主题还原：选中底 #2A2216、图标与文字用琥珀色。
    """

    clicked = Signal()

    def __init__(self, icon_name: str, text: str, parent=None):
        super().__init__(parent)
        self._icon = icon_name
        self._text = text
        self._selected = False
        self._hover = False
        self._badge = 0
        self._query = ""
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

    def set_query(self, text: str) -> None:
        q = (text or "").strip().lower()
        if self._query != q:
            self._query = q
            self.update()

    def set_selected(self, on: bool) -> None:
        if self._selected != bool(on):
            self._selected = bool(on)
            self.update()

    def set_badge(self, count: int) -> None:
        count = max(0, int(count))
        if self._badge != count:
            self._badge = count
            self.update()

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 1, self.width(), self.height() - 2)
        if self._selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2A2216"))
            p.drawRoundedRect(r, 9, 9)
        elif self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#151C24"))
            p.drawRoundedRect(r, 9, 9)

        if self._selected:
            ic, tc = ACCENT, "#F1DDB6"
        elif self._hover:
            ic, tc = TEXT2, TEXT
        else:
            ic, tc = TEXT3, TEXT2

        pm = icons.pixmap(self._icon, 16, ic)
        p.drawPixmap(QRectF(14, (self.height() - 16) / 2, 16, 16), pm,
                     QRectF(0, 0, pm.width(), pm.height()))

        p.setPen(QColor(tc))
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold if self._selected else QFont.Normal)
        p.setFont(f)
        tx, ty = 42.0, 0.0
        if self._query:
            idx = self._text.lower().find(self._query)
            if idx >= 0:
                fm = QFontMetricsF(f)
                x0 = tx + fm.horizontalAdvance(self._text[:idx])
                w = fm.horizontalAdvance(self._text[idx:idx + len(self._query)])
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#4A3A24"))
                p.drawRoundedRect(
                    QRectF(x0 - 2, self.height() / 2 - 9, w + 4, 18), 4, 4
                )
                p.setPen(QColor("#FFD489" if self._selected else tc))
        p.drawText(QRectF(tx, ty, self.width() - 78, self.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, self._text)

        if self._badge > 0:
            txt = str(self._badge)
            bw = max(20, 8 + 7 * len(txt))
            br = QRectF(self.width() - bw - 12, (self.height() - 18) / 2, bw, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2B333F"))
            p.drawRoundedRect(br, 9, 9)
            p.setPen(QColor("#A9B4C4"))
            bf = QFont("Microsoft YaHei UI")
            bf.setPixelSize(10)
            p.setFont(bf)
            p.drawText(br, Qt.AlignCenter, txt)
        p.end()


class PrefsPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._scrolls: list[QScrollArea] = []
        self._nav_buttons: list[NavItem] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------------------------------------------------- 左侧导航
        nav = QWidget()
        nav.setObjectName("PrefsNav")
        nav.setFixedWidth(228)
        nav.setStyleSheet("QWidget#PrefsNav { background: transparent; }")
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(16, 18, 12, 16)
        nl.setSpacing(2)

        nav_title = QLabel("设置")
        nav_title.setStyleSheet(
            f"color: {TEXT}; font-size: 20px; font-weight: 600; padding-left: 4px;"
        )
        nl.addWidget(nav_title)
        nl.addSpacing(16)

        sections = [
            ("画质与性能", "monitor"),
            ("权限与隐私", "lock"),
            ("窗口与通知", "bell"),
            ("投屏水印", "pencil"),
            ("设备与历史", "phone"),
            ("组件与存储", "grid"),
            ("关于", "info"),
        ]
        for i, (name, icon_name) in enumerate(sections):
            item = NavItem(icon_name, name)
            item.clicked.connect(lambda idx=i: self._select(idx))
            self._nav_buttons.append(item)
            nl.addWidget(item)
            if name == "设备与历史":
                self.nav_devices = item
        self._nav_labels = [s[0] for s in sections]
        nl.addStretch(1)

        meta = QLabel(f"MirrorDeck v{VERSION}")
        meta.setStyleSheet(f"color: #46505F; font-size: 10.5px; padding-left: 20px;")
        nl.addWidget(meta)
        root.addWidget(nav)

        # ---------------------------------------------------------- 右侧面板
        self.stack = QStackedWidget()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        search_wrap = QWidget()
        sw = QHBoxLayout(search_wrap)
        sw.setContentsMargins(26, 18, 26, 4)
        sw.setSpacing(0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索设置")
        self.search.setFixedHeight(38)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", 14, TEXT3), QLineEdit.LeadingPosition)
        self.search.setStyleSheet(
            "QLineEdit {"
            "  background: #141A21; border: 1px solid #232B35; border-radius: 10px;"
            f" color: {TEXT}; font-size: 12.5px; padding-left: 8px;"
            "}"
            "QLineEdit:focus { border: 1px solid #3A4553; }"
        )
        self.search.textChanged.connect(self._on_search)
        sw.addWidget(self.search)
        rl.addWidget(search_wrap)
        rl.addWidget(self.stack, 1)
        root.addWidget(right, 1)

        self._page_quality()
        self._page_privacy()
        self._page_window()
        self._page_watermark()
        self._page_devices()
        self._page_tools()
        self._page_about()

        self._cinema_timer = QTimer(self)
        self._cinema_timer.setSingleShot(True)
        self._cinema_timer.setInterval(240)
        self._cinema_timer.timeout.connect(self._apply_cinema)

        self._select(0)
        self._collect_search_labels()
        self.refresh_history()
        self.refresh_components()
        self._wm_changed()

    # ------------------------------------------------------------- 页面骨架
    def _new_page(self, title: str, desc: str) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(26, 22, 26, 26)
        lay.setSpacing(14)
        lay.addWidget(page_header(title, desc))
        lay.addSpacing(2)
        scroll.setWidget(host)
        self.stack.addWidget(scroll)
        self._scrolls.append(scroll)
        return scroll, lay

    def _select(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, item in enumerate(self._nav_buttons):
            item.set_selected(i == index)
        if 0 <= index < len(self._scrolls):
            self.scroll = self._scrolls[index]

    def _collect_search_labels(self) -> None:
        """设置页里的普通文字标签，用于搜索高亮。"""
        self._search_labels: list[QLabel] = []
        for lb in self.findChildren(QLabel):
            if isinstance(lb, ElidedLabel):
                continue
            pm = lb.pixmap()
            if pm is not None and not pm.isNull():
                continue
            txt = lb.text()
            if not txt or "<" in txt:
                continue
            self._search_labels.append(lb)
        self._search_originals: dict[QLabel, str] = {}

    def _on_search(self, text: str) -> None:
        q = (text or "").strip()
        for item in self._nav_buttons:
            item.set_query(q)
        if not hasattr(self, "_search_labels"):
            return

        import html as html_mod

        # 刷新过的动态标签（开关提示、透明度值）先记下最新原文
        for lb in self._search_labels:
            cur = lb.text()
            if "<span" not in cur:
                self._search_originals[lb] = cur

        for lb in self._search_labels:
            orig = self._search_originals.get(lb, "")
            if not q:
                if lb.text() != orig:
                    lb.setText(orig)
                continue
            low = orig.lower()
            pos = low.find(q.lower())
            if pos < 0:
                if lb.text() != orig:
                    lb.setText(orig)
                continue
            out = []
            last = 0
            while pos >= 0:
                out.append(html_mod.escape(orig[last:pos]))
                seg = orig[pos:pos + len(q)]
                out.append(
                    '<span style="background-color:#4A3A24;color:#FFD489;">'
                    f"{html_mod.escape(seg)}</span>"
                )
                last = pos + len(q)
                pos = low.find(q.lower(), last)
            out.append(html_mod.escape(orig[last:]))
            lb.setText("".join(out).replace("\n", "<br>"))

        # 当前页没有命中时，自动跳到第一个有命中的分区
        if q and self._search_labels:
            idx = self.stack.currentIndex()
            if not self._page_has_match(idx, q):
                for i in range(len(self._scrolls)):
                    if self._page_has_match(i, q):
                        self._select(i)
                        break

    def _page_has_match(self, index: int, q: str) -> bool:
        if not (0 <= index < len(self._scrolls)):
            return False
        page = self._scrolls[index].widget()
        ql = q.lower()
        return any(
            ql in self._search_originals.get(lb, "").lower()
            for lb in self._search_labels
            if page.isAncestorOf(lb)
        )

    def _filter_nav(self, text: str) -> None:
        # 兼容旧调用：现在搜索只做高亮，不再隐藏导航项
        self._on_search(text)

    # ------------------------------------------------------------- 画质与性能
    def _page_quality(self) -> None:
        from ..hd_panel import HDPanel

        _, lay = self._new_page("画质与性能", "投屏清晰度、帧率和追剧时的编码策略，改动立即生效。")

        qcard, ql, qhead = card("投屏画质", padding=(16, 14, 16, 14), spacing=12)
        self.quality_card = qcard
        qtag = QLabel("改动立即生效")
        qtag.setStyleSheet("color: #4C5563; font-size: 11px;")
        qhead.addWidget(qtag)
        self.hd_panel = HDPanel()
        self.hd_panel.changed.connect(lambda hd: self.app.on_hd_changed(hd))
        ql.addWidget(self.hd_panel)
        lay.addWidget(qcard)

        ccard, cl, chead = card("追剧优化", padding=(16, 14, 16, 14), spacing=12)
        ctag = QLabel("改动立即生效")
        ctag.setStyleSheet("color: #4C5563; font-size: 11px;")
        chead.addWidget(ctag)
        self.cinema_panel = CinemaSettings()
        self.cinema_panel.changed.connect(self._on_cinema_changed)
        creset = QPushButton("恢复默认")
        creset.setObjectName("Ghost")
        creset.setCursor(Qt.PointingHandCursor)
        creset.setFixedHeight(24)
        creset.setStyleSheet(creset.styleSheet() + "QPushButton { font-size: 11px; padding: 0 10px; }")
        creset.clicked.connect(self.cinema_panel.reset)
        chead.addWidget(creset)
        cl.addWidget(self.cinema_panel)
        lay.addWidget(ccard)
        self.cinema_card = ccard
        lay.addStretch(1)

    # ------------------------------------------------------------- 权限与隐私
    def _page_privacy(self) -> None:
        _, lay = self._new_page("权限与隐私", "逐项授权，关闭后对应功能立即失效。")
        pcard, pl, _ = card("功能权限", padding=(16, 14, 16, 10), spacing=2)
        pl.addWidget(mute("只影响对应能力，不影响投屏本身。", 12))
        pl.addSpacing(4)
        self.perm_rows: list[PermRow] = []
        for i, item in enumerate(PERMISSION_ITEMS):
            if i:
                pl.addWidget(HLine())
            row = PermRow(item, self.app)
            self.perm_rows.append(row)
            pl.addWidget(row)
        lay.addWidget(pcard)
        lay.addStretch(1)

    # ------------------------------------------------------------- 窗口与通知
    def _page_window(self) -> None:
        _, lay = self._new_page("窗口与通知", "独立画面窗口与 Windows 通知的行为。")

        fcard, fl, _ = card("独立画面窗口", padding=(16, 14, 16, 14), spacing=10)
        frow = QHBoxLayout()
        frow.setSpacing(10)
        fbox = QVBoxLayout()
        fbox.setSpacing(2)
        fbox.addWidget(body("连上手机后单独弹一个窗口，里面只有画面", 13))
        self.float_hint = mute("双击画面进全屏，右键切填充，Esc 退出全屏", 12)
        fbox.addWidget(self.float_hint)
        frow.addLayout(fbox, 1)
        self.float_switch = ToggleSwitch(checked=CFG.float_window)
        self.float_switch.toggled.connect(self._float_changed)
        frow.addWidget(self.float_switch)
        fl.addLayout(frow)
        fbtn_row = QHBoxLayout()
        fbtn_row.setSpacing(8)
        fopen = QPushButton("现在打开")
        fopen.setCursor(Qt.PointingHandCursor)
        fopen.clicked.connect(lambda: self.app.show_float_view())
        fbtn_row.addWidget(fopen)
        fbtn_row.addStretch(1)
        fl.addLayout(fbtn_row)
        lay.addWidget(fcard)

        ncard, nl2, _ = card("Windows 通知", padding=(16, 14, 16, 14), spacing=10)
        nrow = QHBoxLayout()
        nrow.setSpacing(10)
        nbox = QVBoxLayout()
        nbox.setSpacing(2)
        nbox.addWidget(body("手机来消息时，像别的桌面程序一样弹到右下角", 13))
        nbox.addWidget(mute("点通知会把窗口叫回前台；关掉后只在首页通知卡里显示。", 12))
        nrow.addLayout(nbox, 1)
        self.notify_switch = ToggleSwitch(checked=CFG.notify_toast)
        self.notify_switch.toggled.connect(self._notify_changed)
        nrow.addWidget(self.notify_switch)
        nl2.addLayout(nrow)
        self.notify_hint = mute("", 11)
        nl2.addWidget(self.notify_hint)
        nbtn = QHBoxLayout()
        ntest = QPushButton("发一条测试通知")
        ntest.setCursor(Qt.PointingHandCursor)
        ntest.clicked.connect(lambda: self.app.test_toast())
        nbtn.addWidget(ntest)
        nbtn.addStretch(1)
        nl2.addLayout(nbtn)
        lay.addWidget(ncard)
        lay.addStretch(1)

    # ------------------------------------------------------------------ 水印
    def _page_watermark(self) -> None:
        _, lay = self._new_page("投屏水印", "在画面角标显示归属信息，可同时烧录到录像与快照。")
        wcard, wl, _ = card("水印内容", padding=(16, 14, 16, 14), spacing=10)
        top = QHBoxLayout()
        top.setSpacing(10)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(body("开启后在画面角标显示文字", 13))
        box.addWidget(mute("只在本地渲染，不上传任何内容。", 12))
        top.addLayout(box, 1)
        self.wm_switch = ToggleSwitch(checked=CFG.watermark.enabled)
        self.wm_switch.toggled.connect(self._wm_changed)
        top.addWidget(self.wm_switch)
        wl.addLayout(top)

        self.wm_body = QWidget()
        grid = QHBoxLayout(self.wm_body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)

        self.wm_text = QLineEdit(CFG.watermark.text)
        self.wm_text.setPlaceholderText("水印文字，例如：MirrorDeck · 内部资料")
        self.wm_text.textChanged.connect(self._wm_changed)
        left.addWidget(self.wm_text)

        pos_row = QHBoxLayout()
        pos_row.setSpacing(8)
        lb = QLabel("位置")
        lb.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        pos_row.addWidget(lb)
        self.wm_pos = Segmented(POSITIONS, CFG.watermark.position)
        self.wm_pos.changed.connect(lambda _v: self._wm_changed())
        pos_row.addWidget(self.wm_pos)
        pos_row.addStretch(1)
        left.addLayout(pos_row)

        op_row = QHBoxLayout()
        op_row.setSpacing(8)
        ol = QLabel("透明度")
        ol.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        ol.setFixedWidth(40)
        op_row.addWidget(ol)
        self.wm_opacity = QSlider(Qt.Horizontal)
        self.wm_opacity.setRange(10, 100)
        self.wm_opacity.setValue(CFG.watermark.opacity)
        self.wm_opacity.valueChanged.connect(self._wm_changed)
        op_row.addWidget(self.wm_opacity, 1)
        self.wm_op_value = mono(f"{CFG.watermark.opacity}%", 11, TEXT3)
        self.wm_op_value.setFixedWidth(42)
        self.wm_op_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        op_row.addWidget(self.wm_op_value)
        left.addLayout(op_row)

        sz_row = QHBoxLayout()
        sz_row.setSpacing(8)
        sl = QLabel("字号")
        sl.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        sl.setFixedWidth(40)
        sz_row.addWidget(sl)
        self.wm_size = QSlider(Qt.Horizontal)
        self.wm_size.setRange(9, 40)
        self.wm_size.setValue(CFG.watermark.size)
        self.wm_size.valueChanged.connect(self._wm_changed)
        sz_row.addWidget(self.wm_size, 1)
        self.wm_size_value = mono(f"{CFG.watermark.size}px", 11, TEXT3)
        self.wm_size_value.setFixedWidth(42)
        self.wm_size_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sz_row.addWidget(self.wm_size_value)
        left.addLayout(sz_row)

        self.wm_burn = QCheckBox("同时烧录到录制文件与快照")
        self.wm_burn.setChecked(CFG.watermark.burn)
        self.wm_burn.toggled.connect(self._wm_changed)
        left.addWidget(self.wm_burn)
        left.addStretch(1)
        grid.addLayout(left, 1)

        self.wm_preview = QLabel()
        self.wm_preview.setFixedSize(300, 176)
        self.wm_preview.setStyleSheet("background: #0E1216; border: 1px solid #232A34; border-radius: 8px;")
        grid.addWidget(self.wm_preview, 0, Qt.AlignTop)
        self._wm_op = QGraphicsOpacityEffect(self.wm_body)
        self._wm_op.setOpacity(1.0 if CFG.watermark.enabled else 0.4)
        self.wm_body.setGraphicsEffect(self._wm_op)
        self.wm_body.setEnabled(CFG.watermark.enabled)
        wl.addWidget(self.wm_body)
        lay.addWidget(wcard)
        lay.addStretch(1)

    # ------------------------------------------------------------- 设备与历史
    def _page_devices(self) -> None:
        _, lay = self._new_page("设备与历史", "连接过的手机会记在这里，可直接重连或移除。")
        hcard, hl, head = card("已配对设备", padding=(16, 14, 16, 10), spacing=2)
        clear = QPushButton("清空历史")
        clear.setObjectName("Ghost")
        clear.setCursor(Qt.PointingHandCursor)
        clear.clicked.connect(self.app.clear_history)
        head.addWidget(clear)
        self.history_host = QVBoxLayout()
        self.history_host.setSpacing(0)
        hl.addLayout(self.history_host)
        self.empty_hist = mute("还没有配对记录，连接过的手机会自动出现在这里。", 12)
        hl.addWidget(self.empty_hist)
        lay.addWidget(hcard)
        lay.addStretch(1)

    # ------------------------------------------------------------- 组件与存储
    def _page_tools(self) -> None:
        _, lay = self._new_page("组件与存储", "投屏依赖的本地组件状态，以及录制与接收目录。")

        ccard, cl, _ = card("运行组件", padding=(16, 14, 16, 12), spacing=8)
        self.comp_host = QVBoxLayout()
        self.comp_host.setSpacing(6)
        cl.addLayout(self.comp_host)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        b1 = QPushButton("下载 scrcpy")
        b1.setCursor(Qt.PointingHandCursor)
        b1.clicked.connect(lambda: tools.open_url(tools.SCRCPY_RELEASE))
        b2 = QPushButton("下载 platform-tools")
        b2.setCursor(Qt.PointingHandCursor)
        b2.clicked.connect(lambda: tools.open_url(tools.PLATFORM_TOOLS))
        b3 = QPushButton("打开 bin 目录")
        b3.setCursor(Qt.PointingHandCursor)
        b3.clicked.connect(lambda: tools.open_url(str(tools.bin_dir())))
        b4 = QPushButton("下载 ffmpeg")
        b4.setCursor(Qt.PointingHandCursor)
        b4.clicked.connect(lambda: tools.open_url(tools.FFMPEG_BUILD))
        for b in (b1, b2, b3, b4):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        cl.addLayout(btn_row)
        lay.addWidget(ccard)

        dcard, dl, _ = card("存储位置", padding=(16, 14, 16, 12), spacing=8)
        self.record_label = mono(CFG.record_dir, 11, TEXT2)
        dl.addLayout(self._dir_row("录制", self.record_label, lambda: self._pick_dir("record_dir")))
        self.transfer_label = mono(CFG.transfer_dir, 11, TEXT2)
        dl.addLayout(self._dir_row("接收", self.transfer_label, lambda: self._pick_dir("transfer_dir")))
        lay.addWidget(dcard)
        lay.addStretch(1)

    # ------------------------------------------------------------------ 关于
    def _page_about(self) -> None:
        _, lay = self._new_page("关于", "版本信息与本地运行说明。")
        acard, al, _ = card("MirrorDeck", padding=(16, 14, 16, 14), spacing=6)
        al.addWidget(body(f"MirrorDeck v{VERSION}", 13))
        al.addWidget(
            mute(
                f"投屏引擎：scrcpy（USB / 无线）与自研伴侣通道（二维码直连）· 配置文件：{config_path()}",
                11,
            )
        )
        al.addWidget(mute("本地运行，不上传任何画面、短信与照片内容。", 11))
        lay.addWidget(acard)
        lay.addStretch(1)

    # --------------------------------------------------------------- helpers
    def _dir_row(self, label: str, value: QLabel, on_pick) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        lb = QLabel(label)
        lb.setFixedWidth(34)
        lb.setStyleSheet(f"color: {TEXT3}; font-size: 12px;")
        row.addWidget(lb)
        row.addWidget(value, 1)
        btn = QPushButton("更改")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(26)
        btn.clicked.connect(on_pick)
        row.addWidget(btn)
        openb = QPushButton("打开")
        openb.setCursor(Qt.PointingHandCursor)
        openb.setFixedHeight(26)
        openb.clicked.connect(lambda: tools.open_url(value.text()))
        row.addWidget(openb)
        return row

    def _pick_dir(self, attr: str) -> None:
        current = getattr(CFG, attr)
        d = QFileDialog.getExistingDirectory(self, "选择目录", current)
        if d:
            setattr(CFG, attr, d)
            CFG.save()
            self.record_label.setText(CFG.record_dir)
            self.transfer_label.setText(CFG.transfer_dir)
            self.app.toast("已更新存储位置", "ok")

    # --------------------------------------------------------------- 水印
    def _float_changed(self, on: bool) -> None:
        CFG.float_window = bool(on)
        CFG.save()
        if not on:
            self.app.hide_float_view()
        self.float_hint.setText(
            "连上手机就会自动弹出；双击画面进全屏，右键切填充"
            if on else
            "已关闭自动弹窗，需要时可以在右上角「⋯」里手动打开"
        )

    def _notify_changed(self, on: bool) -> None:
        CFG.notify_toast = bool(on)
        CFG.save()
        self._refresh_notify_hint()
        if on:
            self.app.toast("已开启：手机来消息会弹到 Windows 通知中心", "ok")
        else:
            self.app.toast("已关闭，只在首页通知卡里显示")

    def _refresh_notify_hint(self) -> None:
        if not hasattr(self, "notify_hint"):
            return
        if not self.notify_switch.isChecked():
            self.notify_hint.setText("")
            return
        if not wintoast.os_enabled():
            text = "Windows 里这个程序的通知是关着的：设置 → 系统 → 通知 → MirrorDeck 打开"
        elif wintoast.dnd_active():
            text = "当前开着「勿扰 / 专注」，通知只会进通知中心，不弹横幅"
        else:
            text = ""
        self.notify_hint.setText(text)
        if text:
            self.notify_hint.setStyleSheet(f"color: {WARN}; font-size: 11px;")

    def _wm_changed(self) -> None:
        text = self.wm_text.text().strip() or "MirrorDeck"
        CFG.watermark.enabled = self.wm_switch.isChecked()
        CFG.watermark.text = text
        CFG.watermark.position = str(self.wm_pos.value())
        CFG.watermark.opacity = self.wm_opacity.value()
        CFG.watermark.size = self.wm_size.value()
        CFG.watermark.burn = self.wm_burn.isChecked()
        CFG.save()
        on = CFG.watermark.enabled
        self.wm_body.setEnabled(on)
        if hasattr(self, "_wm_op"):
            self._wm_op.setOpacity(1.0 if on else 0.4)
        self.wm_op_value.setText(f"{CFG.watermark.opacity}%")
        self.wm_size_value.setText(f"{CFG.watermark.size}px")
        self._render_preview()
        self.app.refresh_permission_ui()

    def _render_preview(self) -> None:
        img = QImage(300, 176, QImage.Format_RGB32)
        img.fill(QColor("#0F1419"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#151B22"))
        p.drawRect(img.rect())
        p.setBrush(QColor("#20262F"))
        p.drawRoundedRect(14, 12, 118, 8, 4, 4)
        p.setBrush(QColor("#1E242D"))
        p.drawRoundedRect(14, 34, 208, 30, 9, 9)
        p.setBrush(QColor("#3A3021"))
        p.drawRoundedRect(88, 72, 196, 26, 9, 9)
        p.setBrush(QColor("#1E242D"))
        p.drawRoundedRect(14, 106, 158, 26, 9, 9)
        p.setBrush(QColor("#20262F"))
        p.drawRoundedRect(14, 148, 270, 16, 6, 6)
        p.end()
        wm = {
            "enabled": True,
            "text": CFG.watermark.text,
            "position": CFG.watermark.position,
            "opacity": CFG.watermark.opacity,
            "size": CFG.watermark.size,
        }
        self.wm_preview.setPixmap(QPixmap.fromImage(draw_watermark(img, wm)))

    # ------------------------------------------------------------- history
    def refresh_history(self) -> None:
        while self.history_host.count():
            item = self.history_host.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        records = CFG.history
        if hasattr(self, "nav_devices"):
            self.nav_devices.set_badge(len(records))
        self.empty_hist.setVisible(not records)
        for i, rec in enumerate(records):
            if i:
                self.history_host.addWidget(HLine())
            self.history_host.addWidget(HistoryRow(rec, self.app))

    def refresh_components(self) -> None:
        while self.comp_host.count():
            item = self.comp_host.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        st = tools.status()
        rows = [
            ("adb", st.adb, "Android 调试桥：设备连接、短信、照片"),
            ("scrcpy", st.scrcpy, "投屏引擎：画面、控制、剪贴板与音频转发"),
            ("ffmpeg", st.ffmpeg, "伴侣端画面解码与录像编码"),
            ("ffplay", tools.locate_ffplay(), "伴侣端声音播放"),
        ]
        for name, path, desc in rows:
            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 2, 0, 2)
            hl.setSpacing(10)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(
                f"background: {OK if path else ERR}; border-radius: 4px;"
            )
            hl.addWidget(dot)
            tag = QLabel(name)
            tag.setFixedWidth(58)
            tag.setStyleSheet(f"color: {TEXT}; font-size: 12px; font-family: 'Cascadia Mono';")
            hl.addWidget(tag)
            if path:
                val = ElidedLabel(str(path), color=TEXT3, size=11)
                val.setMaximumWidth(620)
            else:
                val = QLabel("未找到")
                val.setStyleSheet(f"color: {WARN}; font-size: 11px;")
            hl.addWidget(val, 1)
            hint = QLabel(desc)
            hint.setStyleSheet("color: #4E5766; font-size: 11px;")
            hint.setWordWrap(False)
            hl.addWidget(hint, 0)
            self.comp_host.addWidget(row)

    def refresh(self) -> None:
        # 还没落盘的追剧改动先应用，避免切页时被旧配置覆盖
        if getattr(self, "_cinema_timer", None) is not None and self._cinema_timer.isActive():
            self._cinema_timer.stop()
            self._apply_cinema()
        for row, item in zip(self.perm_rows, PERMISSION_ITEMS):
            row.switch.blockSignals(True)
            row.switch.setChecked(CFG.perm(item["key"]))
            row.switch.blockSignals(False)
        self.wm_switch.blockSignals(True)
        self.wm_switch.setChecked(CFG.watermark.enabled)
        self.wm_switch.blockSignals(False)
        if hasattr(self, "cinema_panel"):
            self.cinema_panel.load(CFG.cinema)
        self.float_switch.blockSignals(True)
        self.float_switch.setChecked(CFG.float_window)
        self.float_switch.blockSignals(False)
        self.notify_switch.blockSignals(True)
        self.notify_switch.setChecked(CFG.notify_toast)
        self.notify_switch.blockSignals(False)
        self._refresh_notify_hint()
        if hasattr(self, "hd_panel"):
            self.hd_panel.sync_from_cfg()
        self.refresh_history()
        self.refresh_components()
        if hasattr(self, "search"):
            self._on_search(self.search.text())

    # ---------------------------------------------------------------- 追剧
    def _on_cinema_changed(self) -> None:
        self._cinema_timer.start()

    def _apply_cinema(self) -> None:
        CFG.cinema = self.cinema_panel.current_config()
        CFG.save()
        self.app.apply_cinema(changed=True)

    def focus_cinema(self) -> None:
        """从投屏页的「追剧优化」按钮跳过来时，切到画质页并滚到追剧卡片。"""
        self._select(0)
        self._scrolls[0].ensureWidgetVisible(self.cinema_card, 0, 10)

    # ---------------------------------------------------------------- 画质
    def focus_quality(self) -> None:
        """从投屏页跳过来时，切到画质页并短暂描边。"""
        self._select(0)
        self._scrolls[0].verticalScrollBar().setValue(0)
        self._scrolls[0].ensureWidgetVisible(self.quality_card, 0, 24)
        card_w = self.quality_card
        card_w.setStyleSheet(f"QFrame#Card {{ border: 1px solid {ACCENT}; }}")
        QTimer.singleShot(1500, lambda: card_w.setStyleSheet(""))
