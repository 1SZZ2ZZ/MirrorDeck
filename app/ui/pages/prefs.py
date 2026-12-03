"""设置页：权限开关、水印、已配对设备、组件与存储。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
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
from .common import body, card, h3, mono, mute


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


class PrefsPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        host = QWidget()
        scroll.setWidget(host)
        self.scroll = scroll

        self._cinema_timer = QTimer(self)
        self._cinema_timer.setSingleShot(True)
        self._cinema_timer.setInterval(240)
        self._cinema_timer.timeout.connect(self._apply_cinema)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(18, 14, 22, 24)
        lay.setSpacing(14)

        # ------------------------------------------------------------- 画质
        from ..hd_panel import HDPanel

        qcard, ql, qhead = card("投屏画质", padding=(16, 14, 16, 14), spacing=12)
        self.quality_card = qcard
        qtag = QLabel("改动立即生效")
        qtag.setStyleSheet("color: #4C5563; font-size: 11px;")
        qhead.addWidget(qtag)
        self.hd_panel = HDPanel()
        self.hd_panel.changed.connect(lambda hd: self.app.on_hd_changed(hd))
        ql.addWidget(self.hd_panel)
        lay.addWidget(qcard)

        # ------------------------------------------------------- 权限与隐私
        pcard, pl, _ = card("权限与隐私", padding=(16, 14, 16, 10), spacing=2)
        pl.addWidget(mute("每一项都可以单独关闭，关闭后对应功能立即失效。", 12))
        pl.addSpacing(4)
        self.perm_rows: list[PermRow] = []
        for i, item in enumerate(PERMISSION_ITEMS):
            if i:
                pl.addWidget(HLine())
            row = PermRow(item, app)
            self.perm_rows.append(row)
            pl.addWidget(row)
        lay.addWidget(pcard)

        # ----------------------------------------------------------- 追剧优化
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

        # ------------------------------------------------------- 独立画面窗口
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

        # --------------------------------------------------------- 系统通知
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

        # --------------------------------------------------------------- 水印
        wcard, wl, _ = card("投屏水印", padding=(16, 14, 16, 14), spacing=10)
        top = QHBoxLayout()
        top.setSpacing(10)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(body("在画面角标显示公司或姓名，防止外泄", 13))
        box.addWidget(mute("开启后会烧录到录制文件与快照中。", 12))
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

        # ------------------------------------------------------- 已配对设备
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

        # ----------------------------------------------------------- 组件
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

        # ----------------------------------------------------------- 存储
        dcard, dl, _ = card("存储位置", padding=(16, 14, 16, 12), spacing=8)
        self.record_label = mono(CFG.record_dir, 11, TEXT2)
        dl.addLayout(self._dir_row("录制", self.record_label, lambda: self._pick_dir("record_dir")))
        self.transfer_label = mono(CFG.transfer_dir, 11, TEXT2)
        dl.addLayout(self._dir_row("接收", self.transfer_label, lambda: self._pick_dir("transfer_dir")))
        lay.addWidget(dcard)

        # ----------------------------------------------------------- 关于
        acard, al, _ = card("关于", padding=(16, 14, 16, 14), spacing=6)
        al.addWidget(body(f"MirrorDeck v{VERSION}", 13))
        al.addWidget(
            mute(
                f"投屏引擎：scrcpy（USB / 无线）与自研伴侣通道（二维码直连）· 配置文件：{config_path()}",
                11,
            )
        )
        al.addWidget(mute("本地运行，不上传任何画面、短信与相册内容。", 11))
        opening = QPushButton("重新查看首次设置")
        opening.setCursor(Qt.PointingHandCursor)
        opening.setFixedHeight(28)
        opening.clicked.connect(lambda: self.app.open_onboarding())
        al.addWidget(opening, 0, Qt.AlignLeft)
        lay.addWidget(acard)
        lay.addStretch(1)

        self.refresh_history()
        self.refresh_components()
        self._wm_changed()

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
            ("adb", st.adb, "Android 调试桥：设备连接、短信、相册"),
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

    # ---------------------------------------------------------------- 追剧
    def _on_cinema_changed(self) -> None:
        self._cinema_timer.start()

    def _apply_cinema(self) -> None:
        CFG.cinema = self.cinema_panel.current_config()
        CFG.save()
        self.app.apply_cinema(changed=True)

    def focus_cinema(self) -> None:
        """从投屏页的「追剧优化」按钮跳过来时，把卡片滚到视线里。"""
        self.scroll.ensureWidgetVisible(self.cinema_card, 0, 10)

    # ---------------------------------------------------------------- 画质
    def focus_quality(self) -> None:
        """从投屏页跳过来时，把画质卡片滚到视野里并短暂描边。"""
        self.scroll.verticalScrollBar().setValue(0)
        self.scroll.ensureWidgetVisible(self.quality_card, 0, 24)
        card = self.quality_card
        card.setStyleSheet(f"QFrame#Card {{ border: 1px solid {ACCENT}; }}")
        QTimer.singleShot(1500, lambda: card.setStyleSheet(""))
