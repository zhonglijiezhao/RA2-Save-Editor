# -*- coding: utf-8 -*-
"""概览页：大标题 + 指标卡 + 阵营资金卡片 + 地图信息。"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QScrollArea, QLineEdit, QFrame, QMessageBox)

from .. import theme as T
from ..session import HOUSE_DOT
from ..widgets import Card, StatCard, KeyValueRow, BadgeLabel, clear_layout


def _page_header(eyebrow, title, subtitle, host_buttons=()):
    box = QHBoxLayout()
    box.setSpacing(16)
    left = QVBoxLayout()
    left.setSpacing(3)
    e = QLabel(eyebrow)
    e.setObjectName('Eyebrow')
    t = QLabel(title)
    t.setObjectName('PageTitle')
    s = QLabel(subtitle)
    s.setObjectName('PageSubtitle')
    s.setWordWrap(False)
    s.setToolTip(subtitle)
    left.addWidget(e)
    left.addWidget(t)
    left.addWidget(s)
    box.addLayout(left)
    box.addStretch(1)
    for b in host_buttons:
        box.addWidget(b, 0, Qt.AlignBottom)
    return box


class OverviewPage(QWidget):
    moneyEdited = Signal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(28, 20, 28, 20)
        self._root.setSpacing(18)
        self._body_holder = QVBoxLayout()
        self._body_holder.setSpacing(16)
        self._root.addLayout(self._body_holder)

    def refresh(self):
        clear_layout(self._body_holder)

        s = self.host.session
        if s.doc is None:
            return
        info = s.summary()

        # 页头 + 操作按钮
        from PySide6.QtWidgets import QPushButton
        b_reload = QPushButton('重新载入')
        b_reload.clicked.connect(lambda: self.host.load_path(s.path))
        b_save = QPushButton('另存副本…')
        b_save.setObjectName('PrimaryButton')
        b_save.clicked.connect(self.host.save_copy_as)
        hdr = _page_header('RA2 存档编辑器 · 总览', '概览', s.path, [b_reload, b_save])

        # 指标卡
        stats = QHBoxLayout()
        stats.setSpacing(14)
        c1 = StatCard('玩家资金', 'money', '#007AFF', '#E6F0FF')
        c1.value_lbl.setText('¥ {:,}'.format(info['money']))
        c1.sub_lbl.setText('所属方：{} ({})'.format(info['player_cn'], info['player_short']))
        self._money_card = c1

        c2 = StatCard('作战单位', 'objects', '#248A3D', '#E4F7E9')
        c2.value_lbl.setText('{:,}'.format(info['units']))
        c2.sub_lbl.setText('步兵 / 载具等地图单位实例')

        c3 = StatCard('地图建筑', 'houses', '#C93400', '#FFF0E0')
        c3.value_lbl.setText('{:,}'.format(info['blds']))
        c3.sub_lbl.setText('当前存活建筑总数')

        c4 = StatCard('触发与标签', 'triggers', '#7C3AED', '#F3ECFF')
        c4.value_lbl.setText('{:,}'.format(info['trigs']))
        c4.sub_lbl.setText('另有 {} 个标签实例'.format(info['tags']))

        for c in (c1, c2, c3, c4):
            stats.addWidget(c, 1)

        # 主体两栏
        mid = QHBoxLayout()
        mid.setSpacing(16)

        # 左：阵营资金卡片
        hcard = Card('阵营资金', '直接编辑右侧金额后按回车或移开焦点生效 · 先写内存，另存副本后落盘')
        for i, h in enumerate(s.houses()):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 7, 0, 7)
            rl.setSpacing(10)
            dot = QFrame()
            dot.setFixedSize(10, 10)
            color = HOUSE_DOT.get(h['short'], '#8E8E93')
            dot.setStyleSheet(f'background: {color}; border-radius: 5px; border: none;')
            name = QLabel(h['cn'] or h['short'])
            name.setStyleSheet(f'font-weight: 600; font-size: 13px; color: {T.TEXT}; border: none;')
            name.setMinimumWidth(64)
            short = QLabel(h['short'])
            short.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px; border: none;')
            rl.addWidget(dot)
            rl.addWidget(name)
            rl.addWidget(short)
            if h.get('is_player'):
                rl.addWidget(BadgeLabel('玩家'))
            rl.addStretch(1)

            ed = QLineEdit(str(h['money']))
            ed.setFixedWidth(118)
            ed.setFixedHeight(32)
            ed.setAlignment(Qt.AlignRight)
            ed.setProperty('orig', str(h['money']))
            ed.editingFinished.connect(lambda e=ed, hh=h: self._commit_money(e, hh))
            ed.returnPressed.connect(lambda e=ed, hh=h: self._commit_money(e, hh, True))
            rl.addWidget(ed)

            wrap = QWidget()
            wlay = QVBoxLayout(wrap)
            wlay.setContentsMargins(0, 0, 0, 0)
            wlay.setSpacing(0)
            wlay.addWidget(row)
            if i < len(s.houses()) - 1:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet(f'background: {T.SEPARATOR}; border: none;')
                wlay.addWidget(line)
            hcard.root.addWidget(wrap)

        # 右栏：地图信息 + 原型说明
        right = QVBoxLayout()
        right.setSpacing(14)
        mcard = Card('地图与可见区域', '存档内唯一副本，直接决定游戏内蓝线范围')
        try:
            va = s.doc.visible_area() or {}
        except Exception:
            va = {}
        loc = va.get('local') or (0, 0, 0, 0)
        sz = va.get('size') or (0, 0)
        mcard.root.addWidget(KeyValueRow('地图文件', info['map_name'], last=False))
        mcard.root.addWidget(KeyValueRow('完整地图 Size', '{} × {}'.format(sz[0], sz[1]), mono=True, last=False))
        mcard.root.addWidget(KeyValueRow('可见区域起点', '({}, {})'.format(loc[0], loc[1]), mono=True, last=False))
        mcard.root.addWidget(KeyValueRow('可见区域宽高', '{} × {}'.format(loc[2], loc[3]), mono=True, last=False))
        mcard.root.addWidget(KeyValueRow('存档文件大小', '{:.1f} MB'.format(info['size_bytes'] / 1024 / 1024), last=False))
        mcard.root.addWidget(KeyValueRow('游戏目录', s.game_dir or '未探测到', last=True))

        pcard = Card('Qt 全量迁移版 · 数据安全', None, shadow=False)
        pcard.setStyleSheet(f"""
            QFrame#Card {{
                background: #EDF5FF;
                border: 1px solid #D4E6FF;
                border-radius: 12px;
            }}
        """)
        txt = QLabel(
            '本版本界面已全部迁移至 PySide6 (Qt)，所有功能直接调用已验证的 core 高层接口：<br>'
            '· <b>触发器</b>：启用开关、新建/复制/删除、事件与行为增删改；<b>阵营详情</b>：资金/科技/IQ/控制方<br>'
            '· <b>局部变量</b>：改名/改值/新建/清空；<b>武器表</b>：四槽位替换武器；<b>AI 与小队</b>：小队参数编辑<br>'
            '· <b>赠送与刷兵</b>：坐标生成单位 + 建筑归属/电力/拆除；<b>地图视图</b>：缩放平移画布、点选移动单位<br><br>'
            '<b>安全承诺：</b>所有修改仅写当前内存，必须点「另存副本…」生成新文件，绝不覆盖原始存档。'
        )
        txt.setWordWrap(True)
        txt.setTextFormat(Qt.RichText)
        txt.setStyleSheet(f'color: #1E3A5F; font-size: 12px; line-height: 1.5;')
        pcard.root.addWidget(txt)

        right.addWidget(mcard)
        right.addWidget(pcard)
        right.addStretch(1)

        mid.addWidget(hcard, 3)
        mid.addLayout(right, 2)

        # 套进滚动区：将页头、统计卡与两栏主体一起放入，保证小屏不裁切
        scroll_content = QWidget()
        sc_lay = QVBoxLayout(scroll_content)
        sc_lay.setContentsMargins(0, 0, 6, 0)
        sc_lay.setSpacing(16)
        sc_lay.addLayout(hdr)
        sc_lay.addLayout(stats)
        sc_lay.addLayout(mid)
        sc_lay.addStretch(1)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(scroll_content)
        self._body_holder.addWidget(sa, 1)

    def _commit_money(self, edit, h, from_return=False):
        raw = edit.text().replace(',', '').strip()
        if not raw.isdigit():
            edit.setText(edit.property('orig'))
            self.host.set_status('金额格式不正确，已还原为原值')
            return
        val = int(raw)
        if str(val) == str(edit.property('orig')) and not from_return:
            return
        try:
            self.host.session.set_house_money(h['short'], val)
            edit.setText(str(val))
            edit.setProperty('orig', str(val))
            info = self.host.session.summary()
            self._money_card.value_lbl.setText('¥ {:,}'.format(info['money']))
            self.moneyEdited.emit()
            self.host.set_status('已把「{}」资金改为 ¥{:,}（仅内存，未写盘）'.format(h['cn'], val))
        except Exception as ex:
            edit.setText(edit.property('orig'))
            QMessageBox.warning(self, '修改资金失败', str(ex))
