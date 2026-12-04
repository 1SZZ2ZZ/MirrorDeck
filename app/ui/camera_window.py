"""电脑端「手机相机」窗口：把手机 Camera2 推来的 H.264 解成画面显示。

只负责显示与两个动作（切前后摄 / 停止），推流本身由手机后台服务完成。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import ACCENT, BG, BORDER, CARD, ERR, OK, TEXT, TEXT2, TEXT3


class _Canvas(QWidget):
    """纯黑画布：等比缩放居中，不裁画面，窗口拉大也不糊。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._img: QImage | None = None
        self._status = "正在启动手机相机…"
        self._hint = ""
        self._scan = False
        self.setMinimumSize(360, 280)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

    def set_frame(self, img: QImage) -> None:
        self._img = img
        self.update()

    def current_image(self) -> QImage | None:
        if self._img is None or self._img.isNull():
            return None
        return self._img.copy()

    def set_scan_mode(self, on: bool) -> None:
        self._scan = bool(on)
        self.update()

    def set_status(self, text: str, hint: str = "") -> None:
        self._status = text
        self._hint = hint
        self._img = None
        self.update()

    def clear(self) -> None:
        self._img = None

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#05070A"))
        if self._img is not None and not self._img.isNull():
            scaled = self._img.scaled(
                self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            x = (self.width() - scaled.width()) / 2
            y = (self.height() - scaled.height()) / 2
            p.drawImage(QRectF(x, y, scaled.width(), scaled.height()), scaled)
            if self._scan:
                self._paint_scan_guide(p, QRectF(x, y, scaled.width(), scaled.height()))
            return
        p.setPen(QColor(TEXT2))
        f = QFont()
        f.setPointSizeF(12.5)
        p.setFont(f)
        p.drawText(self.rect().adjusted(24, 0, -24, -18), Qt.AlignCenter, self._status)
        if self._hint:
            p.setPen(QColor(TEXT3))
            f.setPointSizeF(10.5)
            p.setFont(f)
            p.drawText(
                self.rect().adjusted(24, 46, -24, 0), Qt.AlignCenter, self._hint
            )

    @staticmethod
    def _paint_scan_guide(p: QPainter, frame: QRectF) -> None:
        """扫描取景框：四角括号 + 中间提示，和参考项目的文档取景一致。"""
        inset_x = frame.width() * 0.07
        inset_y = frame.height() * 0.07
        r = frame.adjusted(inset_x, inset_y, -inset_x, -inset_y)
        pen = QPen(QColor(ACCENT))
        pen.setWidthF(2.0)
        p.setPen(pen)
        arm = min(28.0, r.width() * 0.12, r.height() * 0.12)
        corners = (
            (r.left(), r.top(), 1, 1),
            (r.right(), r.top(), -1, 1),
            (r.right(), r.bottom(), -1, -1),
            (r.left(), r.bottom(), 1, -1),
        )
        for x, y, dx, dy in corners:
            p.drawLine(QPointF(x, y), QPointF(x + dx * arm, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * arm))
        p.setPen(QColor(255, 255, 255, 185))
        f = QFont()
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.drawText(r.adjusted(0, 10, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                   "把文档放进取景框，尽量拍正")


class CameraWindow(QWidget):
    stop_requested = Signal()
    switch_requested = Signal()
    captured = Signal(object)  # QImage：扫描模式按下快门

    def __init__(self, parent=None):
        super().__init__(None, Qt.Window)
        self.setWindowTitle("MirrorDeck · 手机相机")
        self.setStyleSheet(f"background: {BG};")
        self.setMinimumSize(420, 360)
        self._rot = 0
        self._facing = "back"
        self._scan = False
        self._closing = False
        self._active = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QWidget()
        bar.setFixedHeight(52)
        bar.setStyleSheet(f"background: {CARD}; border-bottom: 1px solid {BORDER};")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 0, 12, 0)
        h.setSpacing(10)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color: {OK}; font-size: 11px;")
        h.addWidget(self.dot)
        title = QLabel("手机相机")
        self.lbl_title = title
        title.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        h.addWidget(title)
        self.lbl_state = QLabel("正在连接…")
        self.lbl_state.setStyleSheet(f"color: {TEXT3}; font-size: 11.5px;")
        h.addWidget(self.lbl_state)
        h.addStretch(1)

        self.btn_capture = self._button("拍下文档")
        self.btn_capture.setObjectName("ScanCap")
        self.btn_capture.clicked.connect(self.capture)
        self.btn_capture.hide()
        h.addWidget(self.btn_capture)
        self.btn_switch = self._button("切换摄像头")
        self.btn_switch.clicked.connect(self.switch_requested.emit)
        h.addWidget(self.btn_switch)
        self.btn_stop = self._button("停止", danger=True)
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        h.addWidget(self.btn_stop)
        root.addWidget(bar)

        self.canvas = _Canvas(self)
        root.addWidget(self.canvas, 1)

        foot = QWidget()
        foot.setFixedHeight(30)
        foot.setStyleSheet(f"background: {CARD}; border-top: 1px solid {BORDER};")
        f = QHBoxLayout(foot)
        f.setContentsMargins(14, 0, 14, 0)
        self.lbl_foot = QLabel("画面由手机摄像头实时推送")
        self.lbl_foot.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        f.addWidget(self.lbl_foot)
        f.addStretch(1)
        self.lbl_fps = QLabel("")
        self.lbl_fps.setStyleSheet(f"color: {TEXT3}; font-size: 10.5px;")
        f.addWidget(self.lbl_fps)
        root.addWidget(foot)

        self.resize(880, 620)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.timeout.connect(self._no_frame_yet)

    def _no_frame_yet(self) -> None:
        if self._active:
            self.set_status(
                "还没有收到手机画面",
                "确认手机 App 还在后台待命，或熄屏后系统没把相机掐掉",
            )

    def _button(self, text: str, danger: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(28)
        color = ERR if danger else TEXT2
        hover = "#2A1C1C" if danger else "#232A34"
        b.setStyleSheet(
            f"QPushButton {{ background: {CARD}; border: 1px solid {BORDER};"
            f" border-radius: 14px; color: {color}; font-size: 11.5px; padding: 0 13px; }}"
            f"QPushButton:hover {{ background: {hover};"
            f" border-color: {'#5A2E2E' if danger else '#39424F'}; }}"
        )
        return b

    # ------------------------------------------------------------ 状态
    def set_scan_mode(self, on: bool) -> None:
        self._scan = bool(on)
        self.setWindowTitle("MirrorDeck · 扫描文档" if self._scan else "MirrorDeck · 手机相机")
        self.lbl_title.setText("扫描文档" if self._scan else "手机相机")
        self.btn_capture.setVisible(self._scan)
        self.canvas.set_scan_mode(self._scan)
        if self._scan:
            self.btn_capture.setStyleSheet(
                f"QPushButton {{ background: #3A2C1B; border: 1px solid #6B4E2C;"
                f" border-radius: 14px; color: {ACCENT}; font-size: 11.5px; padding: 0 13px; }}"
                f"QPushButton:hover {{ background: #4A3A24; border-color: #8A6233; }}"
                f"QPushButton:disabled {{ color: {TEXT3}; background: #24211C; border-color: #3A3328; }}"
            )

    def capture(self) -> None:
        img = self.canvas.current_image()
        if img is None or img.isNull():
            self.set_status("画面还没出来", "等手机画面稳定后再拍")
            return
        self.btn_capture.setEnabled(False)
        self.btn_capture.setText("处理中…")
        self.captured.emit(img)

    def capture_done(self, text: str, hint: str = "") -> None:
        self.btn_capture.setEnabled(True)
        self.btn_capture.setText("拍下文档")
        self.set_status(text, hint)

    def begin(self, width: int, height: int, rot: int, facing: str) -> None:
        self._rot = int(rot or 0) % 360
        self._facing = "front" if facing == "front" else "back"
        self._active = True
        self.dot.setStyleSheet(f"color: {OK}; font-size: 11px;")
        self.lbl_state.setText("已连接")
        self.lbl_state.setStyleSheet(f"color: {OK}; font-size: 11.5px;")
        self.lbl_foot.setText(
            (f"扫描文档 · 手机{'前置' if self._facing == 'front' else '后置'}摄像头 · "
             if self._scan else
             f"手机{'前置' if self._facing == 'front' else '后置'}摄像头 · ")
            + f"{width}×{height}"
        )
        self.btn_switch.setText("切到前置" if self._facing == "back" else "切到后置")
        self.canvas.set_status("等待第一帧画面…")
        self._wait.start(8000)
        if not self.isVisible():
            self._fit_window(width, height)
            self.show()
        self.raise_()
        self.activateWindow()

    def set_frame(self, img: QImage) -> None:
        if img is None or img.isNull():
            return
        self._wait.stop()
        if self._rot:
            img = img.transformed(QTransform().rotate(self._rot), Qt.SmoothTransformation)
        self.canvas.set_frame(img)

    def set_status(self, text: str, hint: str = "", error: bool = False) -> None:
        self._wait.stop()
        self.lbl_state.setText("出错" if error else "等待中")
        self.lbl_state.setStyleSheet(
            f"color: {ERR if error else TEXT3}; font-size: 11.5px;"
        )
        self.dot.setStyleSheet(f"color: {ERR if error else ACCENT}; font-size: 11px;")
        self.canvas.set_status(text, hint)

    def finish(self) -> None:
        self._active = False
        self._wait.stop()
        self._closing = True
        try:
            self.hide()
        finally:
            self._closing = False

    def _fit_window(self, w: int, h: int) -> None:
        if w <= 0 or h <= 0:
            return
        aspect = (h / w) if self._rot in (90, 270) else (w / h)
        scr = self.screen().availableGeometry() if self.screen() else None
        max_h = int((scr.height() if scr else 900) * 0.78)
        max_w = int((scr.width() if scr else 1400) * 0.55)
        height = max_h
        width = int(height * aspect) + 2
        if width > max_w:
            width = max_w
            height = int(width / max(aspect, 0.01)) + 54
        self.resize(max(420, width), max(360, height + 84))

    # ------------------------------------------------------------ 事件
    def closeEvent(self, e) -> None:  # noqa: N802
        if not self._closing:
            self.stop_requested.emit()
        self._active = False
        super().closeEvent(e)
