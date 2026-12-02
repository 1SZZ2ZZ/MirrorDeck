"""视觉基调：深石墨底 + 铜金强调色，克制圆角与细边框，贴近桌面工具的真实质感。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# 勾选图标：选中态必须能看见一个对勾，只填一块橙色看不出来选没选
CHECK_ON = (Path(__file__).resolve().parent / "assets" / "check_on.png").as_posix()

BG = "#0E1014"
PANEL = "#15181E"
CARD = "#171B21"
ELEV = "#1B2028"
ELEV2 = "#212832"
HOVER = "#232A34"
INSET = "#111519"
BORDER = "#232A33"
BORDER2 = "#333C4A"
TEXT = "#E7EAF0"
TEXT2 = "#9BA4B4"
TEXT3 = "#6B7484"
ACCENT = "#E4A254"
ACCENT_HOVER = "#EFB268"
ACCENT_SOFT = "#3A2F1F"
OK = "#54C08A"
WARN = "#E3B341"
ERR = "#E5625E"
INFO = "#5C9CFF"

FONT_UI = '"Microsoft YaHei UI", "Segoe UI", "PingFang SC"'
FONT_MONO = '"Cascadia Mono", "Consolas", "JetBrains Mono"'

QSS = f"""
QWidget {{
    color: {TEXT};
    font-family: {FONT_UI};
    font-size: 13px;
}}
QWidget#Root {{ background: {BG}; }}
QFrame#Panel, QFrame#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#Inset {{
    background: {INSET};
    border: 1px solid #1D232B;
    border-radius: 8px;
}}
QFrame#Divider {{ background: {BORDER}; max-height: 1px; border: none; }}
QFrame#VDivider {{ background: {BORDER}; max-width: 1px; border: none; }}

QLabel {{ background: transparent; }}
QLabel#H1 {{ font-size: 20px; font-weight: 600; letter-spacing: 0.2px; }}
QLabel#H2 {{ font-size: 15px; font-weight: 600; }}
QLabel#H3 {{ font-size: 13px; font-weight: 600; }}
QLabel#Dim {{ color: {TEXT2}; }}
QLabel#Mute {{ color: {TEXT3}; font-size: 12px; }}
QLabel#Mono {{ font-family: {FONT_MONO}; font-size: 12px; color: {TEXT2}; }}
QLabel#Big {{ font-size: 26px; font-weight: 600; }}
QLabel#Accent {{ color: {ACCENT}; }}
QLabel#Danger {{ color: {ERR}; }}

QPushButton {{
    background: {ELEV2};
    border: 1px solid {BORDER2};
    border-radius: 7px;
    padding: 5px 14px;
    color: {TEXT};
    min-height: 18px;
}}
QPushButton:hover {{ background: #28303C; border-color: #3E4857; }}
QPushButton:pressed {{ background: #1A1F27; }}
QPushButton:disabled {{ color: #565F6E; background: #171C23; border-color: #222832; }}
QPushButton#Primary {{
    background: {ACCENT}; border-color: {ACCENT}; color: #1C1305; font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#Primary:pressed {{ background: #CE8F45; }}
QPushButton#Primary:disabled {{ background: #3B3629; border-color: #3B3629; color: #8A7C64; }}
QPushButton#Ghost {{ background: transparent; border-color: transparent; color: {TEXT2}; }}
QPushButton#Ghost:hover {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#Danger {{ background: #241A1B; border-color: #4B2A2C; color: {ERR}; }}
QPushButton#Danger:hover {{ background: #2E1F21; border-color: #6A3638; }}
QPushButton#Seg {{
    background: transparent; border: none; border-radius: 6px;
    padding: 4px 13px; color: {TEXT2}; font-size: 12px;
}}
QPushButton#Seg:hover {{ color: {TEXT}; }}
QPushButton#Seg:disabled {{ color: #454D5A; }}
QPushButton#Seg:checked {{
    background: #2B323E; color: #F3F5F9; border: 1px solid #3B4453;
}}
QFrame#SegBar {{
    background: {INSET}; border: 1px solid {BORDER}; border-radius: 8px;
}}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox {{
    background: {INSET};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 6px 10px;
    color: {TEXT};
    selection-background-color: #3C5372;
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled {{ color: {TEXT3}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {ELEV}; border: 1px solid {BORDER2}; border-radius: 6px;
    selection-background-color: #2B323E; padding: 4px;
}}

QCheckBox {{ spacing: 8px; color: {TEXT2}; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #556070; background: {INSET};
}}
QCheckBox::indicator:checked {{
    background: transparent; border: none;
    border-image: url("{CHECK_ON}") 0 0 0 0 stretch stretch;
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox:disabled {{ color: {TEXT3}; }}

QSlider::groove:horizontal {{ height: 4px; background: #292F39; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 13px; height: 13px; margin: -5px 0; border-radius: 7px;
    background: #F0E4D2; border: 2px solid {ACCENT};
}}
QSlider::handle:horizontal:hover {{ background: #FFFFFF; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 0; }}
QScrollBar::handle:vertical {{ background: #2C333E; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #3B4451; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #2C333E; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

QListWidget, QTreeWidget, QTableWidget {{
    background: transparent; border: none; outline: none;
}}
QListWidget::item {{ border-radius: 7px; padding: 0px; }}
QListWidget::item:selected {{ background: #232B36; }}
QListWidget::item:hover {{ background: #1C222A; }}

QToolTip {{
    background: #232A34; color: {TEXT}; border: 1px solid {BORDER2};
    padding: 5px 8px; border-radius: 5px;
}}
QMenu {{
    background: {ELEV}; border: 1px solid {BORDER2}; border-radius: 8px; padding: 5px;
}}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; color: {TEXT2}; }}
QMenu::item:selected {{ background: #2B323E; color: {TEXT}; }}
QProgressBar {{
    background: #232A33; border: none; border-radius: 3px; height: 6px; text-align: center;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSplitter::handle {{ background: transparent; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.Base, QColor(INSET))
    pal.setColor(QPalette.AlternateBase, QColor(CARD))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(ELEV2))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor("#3C5372"))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipBase, QColor(ELEV))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.PlaceholderText, QColor(TEXT3))
    app.setPalette(pal)

    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(13)
    f.setHintingPreference(QFont.PreferFullHinting)
    app.setFont(f)
    app.setStyleSheet(QSS)


def mono_font(px: int = 12) -> QFont:
    f = QFont("Cascadia Mono")
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(px)
    return f
