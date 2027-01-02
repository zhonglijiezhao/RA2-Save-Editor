# -*- coding: utf-8 -*-
"""Apple HIG 视觉规范 token（macOS 浅色外观）。"""

# 色板（取自 Apple Human Interface Guidelines 系统色与中性灰阶）
BG = '#F5F5F7'             # 窗口内容底色（systemGroupedBackground 近似）
SIDEBAR_BG = '#EBEBF0'     # 侧栏源列表底色（underWindowBackground 近似）
SURFACE = '#FFFFFF'        # 卡片 / 内容面板
SURFACE_ALT = '#FAFAFC'    # 表头 / 次表面
SIDEBAR_HOVER = '#E0E0E6'
BORDER = '#E3E3E8'         # 卡片描边
SEPARATOR = '#EEEEF2'      # 行内分隔线
TRACK = '#E5E5EA'          # 分段控件 / 开关未激活轨道

TEXT = '#1D1D1F'           # labelColor
TEXT_SEC = '#6E6E73'       # secondaryLabelColor
TEXT_TER = '#98989F'       # tertiaryLabelColor

ACCENT = '#007AFF'         # systemBlue (浅色)
ACCENT_HOVER = '#1A86FF'
ACCENT_PRESSED = '#0066D6'
ACCENT_SOFT = '#E6F0FF'    # 选中浅蓝
ACCENT_SOFT_TEXT = '#0071E3'

GREEN = '#34C759'          # systemGreen
GREEN_TEXT = '#248A3D'
GREEN_BG = '#E4F7E9'
ORANGE = '#FF9500'         # systemOrange
ORANGE_TEXT = '#C93400'
ORANGE_BG = '#FFF0E0'
RED = '#FF3B30'            # systemRed
GRAY_BADGE_BG = '#F0F0F4'
GRAY_BADGE_TEXT = '#6E6E73'
PURPLE_BG = '#F3ECFF'
PURPLE_TEXT = '#7C3AED'

FONT_FAMILY = '"Segoe UI Variable Text", "SF Pro Text", "PingFang SC", "Microsoft YaHei UI", sans-serif'
MONO_FAMILY = '"SF Mono", "Cascadia Mono", "Consolas", monospace'

# 圆角规范：小控件 6~7，输入框/按钮 8，卡片 12，胶囊 999
RADIUS_SM = 6
RADIUS_MD = 8
RADIUS_LG = 12


def global_qss():
    return f"""
* {{
    font-family: {FONT_FAMILY};
    color: {TEXT};
    outline: none;
}}
QWidget#Root, QStackedWidget#ContentStack {{
    background: {BG};
}}
QWidget {{
    font-size: 13px;
}}
QLabel {{
    background: transparent;
}}
QLabel#Eyebrow {{
    color: {TEXT_SEC};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#PageTitle {{
    font-size: 28px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#PageSubtitle {{
    font-size: 13px;
    color: {TEXT_SEC};
}}
QLabel#CardTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#CardSub {{
    font-size: 12px;
    color: {TEXT_SEC};
}}
QLabel#SecTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {TEXT_SEC};
}}

/* ---------- 按钮 ---------- */
QPushButton {{
    border-radius: {RADIUS_MD}px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 500;
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid #D5D5DB;
}}
QPushButton:hover {{
    background: #F7F7FA;
    border-color: #C4C4CC;
}}
QPushButton:pressed {{
    background: #ECECF1;
}}
QPushButton:disabled {{
    color: {TEXT_TER};
    background: #F4F4F6;
    border-color: #EAEAEF;
}}
QPushButton#PrimaryButton {{
    background: {ACCENT};
    color: #FFFFFF;
    border: none;
    font-weight: 600;
    padding: 7px 16px;
}}
QPushButton#PrimaryButton:hover {{
    background: {ACCENT_HOVER};
}}
QPushButton#PrimaryButton:pressed {{
    background: {ACCENT_PRESSED};
}}
QPushButton#PrimaryButton:disabled {{
    background: #B5D8FF;
    color: #F4F9FF;
}}
QPushButton#PlainButton {{
    background: transparent;
    border: none;
    color: {ACCENT};
    font-weight: 500;
}}
QPushButton#PlainButton:hover {{
    background: {ACCENT_SOFT};
}}

/* ---------- 输入框 ---------- */
QLineEdit, QComboBox, QSpinBox {{
    background: {SURFACE};
    border: 1px solid #D2D2D7;
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 13px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {ACCENT};
    background: #FFFFFF;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 15px;
    border: none;
    background: transparent;
}}
QCheckBox {{
    spacing: 6px;
    font-size: 12px;
    color: #1D1D1F;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #C4C4CC;
    background: #FFFFFF;
}}
QCheckBox::indicator:checked {{
    background: #007AFF;
    border: 1px solid #007AFF;
}}
QComboBox QAbstractItemView {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {ACCENT_SOFT_TEXT};
}}

/* ---------- 表格 ---------- */
QTableView {{
    background: {SURFACE};
    border: none;
    gridline-color: transparent;
    selection-background-color: transparent;
    selection-color: {TEXT};
    alternate-background-color: {SURFACE_ALT};
}}
QTableView::item {{
    padding: 0px 10px;
    border: none;
}}
QHeaderView::section {{
    background: {SURFACE_ALT};
    color: {TEXT_SEC};
    font-size: 12px;
    font-weight: 600;
    padding: 9px 10px;
    border: none;
    border-bottom: 1px solid {BORDER};
}}

/* ---------- 滚动条（macOS 细条） ---------- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #C8C8CE;
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: #AEAEB4;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #C8C8CE;
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0px;
    width: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* ---------- 滚动区与分割器 ---------- */
QScrollArea {{
    background: transparent;
    border: none;
}}
QSplitter::handle {{
    background: transparent;
}}
QToolTip {{
    background: #FFFFFF;
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 6px 10px;
    border-radius: 6px;
}}
"""
