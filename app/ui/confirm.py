"""带后果说明的二次确认弹窗。

用于"关掉画面窗口 = 断开连接"这类不可挽回的动作：先把后果一条条写清楚，
默认焦点落在取消上，误触回车或误点右上角都不会真的执行。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from . import icons
from .theme import BORDER, BORDER2, CARD, ERR, TEXT, TEXT2, TEXT3


class ConfirmDialog(QDialog):
    def __init__(
        self,
        parent=None,
        *,
        title: str,
        message: str = "",
        items: tuple[str, ...] = (),
        ok_text: str = "确认",
        cancel_text: str = "取消",
        icon: str = "cast_off",
        tone: str = ERR,
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(432)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        shell = QFrame()
        shell.setObjectName("CShell")
        shell.setStyleSheet(
            f"QFrame#CShell {{ background: {CARD}; border: 1px solid {BORDER2};"
            " border-radius: 12px; }"
        )
        outer.addWidget(shell)
        lay = QVBoxLayout(shell)
        lay.setContentsMargins(24, 20, 20, 18)
        lay.setSpacing(0)

        # ------------------------------------------------------------ 标题行
        head = QHBoxLayout()
        head.setSpacing(10)
        badge = QLabel()
        badge.setPixmap(icons.pixmap(icon, 20, tone))
        head.addWidget(badge, 0, Qt.AlignVCenter)
        t = QLabel(title)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        t.setFont(f)
        t.setStyleSheet(f"QLabel {{ color: {TEXT}; background: transparent; }}")
        head.addWidget(t, 1, Qt.AlignVCenter)
        close = QPushButton()
        close.setFixedSize(26, 26)
        close.setIcon(icons.icon("close", 13, TEXT3))
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 6px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.08); }"
        )
        close.clicked.connect(self.reject)
        head.addWidget(close, 0, Qt.AlignVCenter)
        lay.addLayout(head)

        # ------------------------------------------------------------ 正文
        lay.addSpacing(12)
        body = QLabel(message)
        body.setObjectName("Mute")
        body.setWordWrap(True)
        body.setStyleSheet(
            f"QLabel {{ color: {TEXT2}; font-size: 12.5px; background: transparent; }}"
        )
        lay.addWidget(body)

        if items:
            lay.addSpacing(10)
            for line in items:
                row = QHBoxLayout()
                row.setContentsMargins(2, 0, 0, 0)
                row.setSpacing(9)
                dot = QLabel()
                dot.setFixedSize(5, 5)
                dot.setStyleSheet(f"background: {tone}; border-radius: 2px;")
                row.addWidget(dot, 0, Qt.AlignTop)
                row.addSpacing(0)
                txt = QLabel(line)
                txt.setWordWrap(True)
                txt.setStyleSheet(
                    f"QLabel {{ color: {TEXT2}; font-size: 12.5px; background: transparent; }}"
                )
                row.addWidget(txt, 1)
                lay.addSpacing(7)
                lay.addLayout(row)

        # ------------------------------------------------------------ 按钮
        lay.addSpacing(20)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)

        self.btn_cancel = QPushButton(cancel_text)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setFixedHeight(32)
        self.btn_cancel.setMinimumWidth(96)
        self.btn_cancel.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {TEXT2};"
            f" border: 1px solid {BORDER2}; border-radius: 8px; padding: 0 16px;"
            " font-size: 12.5px; }"
            f"QPushButton:hover {{ background: rgba(255,255,255,0.05); color: {TEXT}; }}"
        )
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_ok = QPushButton(ok_text)
        self.btn_ok.setCursor(Qt.PointingHandCursor)
        self.btn_ok.setFixedHeight(32)
        self.btn_ok.setMinimumWidth(112)
        self.btn_ok.setStyleSheet(
            f"QPushButton {{ background: {tone}; color: #14181D; border: none;"
            " border-radius: 8px; padding: 0 16px; font-size: 12.5px; font-weight: 600; }"
            "QPushButton:hover { background: #F07A76; }"
        )
        self.btn_ok.clicked.connect(self.accept)

        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

        # 默认焦点给"取消"，误按回车不会断连
        self.btn_cancel.setDefault(True)
        self.btn_cancel.setFocus()
        self.btn_ok.setDefault(False)
        self.btn_ok.setAutoDefault(False)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.reject()
            return
        super().keyPressEvent(event)
