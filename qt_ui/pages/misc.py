# -*- coding: utf-8 -*-
"""未迁移页面的 HIG 版式蓝图卡（用于评审完整设计方向，非空壳报错页）。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel

from .. import theme as T
from ..widgets import Card, BadgeLabel
from ..icons import icon as make_icon


class PlaceholderPage(QWidget):
    def __init__(self, host, title, icon_name, blueprint_items, rationale=''):
        super().__init__(host)
        self.host = host
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(18)

        eb = QLabel('设计蓝图 · 待全量迁移')
        eb.setObjectName('Eyebrow')
        t = QLabel(title)
        t.setObjectName('PageTitle')
        sub = QLabel('当前原型重点验证「概览 / 触发器 / 单位与建筑」三页的质感与交互，本页展示完整迁移后的版式方案。')
        sub.setObjectName('PageSubtitle')
        sub.setWordWrap(True)
        root.addWidget(eb)
        root.addWidget(t)
        root.addWidget(sub)

        card = Card(None)
        lay = card.root
        top = QHBoxLayout()
        badge = QLabel()
        badge.setFixedSize(44, 44)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f'background: {T.ACCENT_SOFT}; border-radius: 11px; border: none;')
        badge.setPixmap(make_icon(icon_name, T.ACCENT).pixmap(26, 26))
        top.addWidget(badge)
        vt = QVBoxLayout()
        h1 = QLabel('{} — 规划布局'.format(title))
        h1.setStyleSheet(f'font-size: 18px; font-weight: 700; color: {T.TEXT}; border: none;')
        vt.addWidget(h1)
        vt.addWidget(BadgeLabel('HIG NavigationSplitView + Inspector'))
        top.addLayout(vt)
        top.addStretch(1)
        lay.addLayout(top)

        for i, (head, desc) in enumerate(blueprint_items, 1):
            item_w = QWidget()
            il = QVBoxLayout(item_w)
            il.setContentsMargins(0, 8, 0, 8)
            il.setSpacing(3)
            a = QLabel('{}. {}'.format(i, head))
            a.setStyleSheet(f'font-size: 14px; font-weight: 600; color: {T.TEXT}; border: none;')
            b = QLabel(desc)
            b.setWordWrap(True)
            b.setStyleSheet(f'font-size: 13px; color: {T.TEXT_SEC}; border: none;')
            il.addWidget(a)
            il.addWidget(b)
            lay.addWidget(item_w)

        if rationale:
            rb = QLabel(rationale)
            rb.setWordWrap(True)
            rb.setStyleSheet(f'background: #F5F5F8; color: #3A3A3C; font-size: 12px;'
                             ' border-radius: 8px; padding: 10px 12px; border: none;')
            lay.addWidget(rb)
        root.addWidget(card)
        root.addStretch(1)
