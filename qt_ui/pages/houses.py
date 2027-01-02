# -*- coding: utf-8 -*-
"""阵营详情页：左侧国家列表 + 右侧资金/科技/IQ/电力/控制方检查器。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QLineEdit, QSpinBox, QMessageBox)

from .. import theme as T
from ..pagekit import SplitPage, make_button
from ..widgets import BadgeLabel, SearchField, Switch
from ..session import HOUSE_DOT


class HousesPage(SplitPage):
    def __init__(self, host):
        super().__init__(host, '所属方与实力', '阵营详情', 'houses', inspector_width=380)
        self.search = SearchField('搜索国家名…', width=240)
        self.search.textChanged.connect(self._on_search)
        self.bar_lay.addWidget(self.search)
        self.bar_lay.addStretch(1)
        self._rows_raw = []

        self.attach_table([
            {'key': 'cn', 'title': '国家', 'bold': True},
            {'key': 'short', 'title': '标识', 'color': '#6E6E73'},
            {'key': 'money', 'title': '资金', 'align': 'right', 'bold': True},
            {'key': 'tech', 'title': '科技等级', 'align': 'center'},
            {'key': 'mark', 'title': '标记', 'align': 'center'},
        ], row_height=42)
        self.tv.horizontalHeader().setSectionResizeMode(4, __import__('PySide6.QtWidgets', fromlist=['QHeaderView']).QHeaderView.Fixed)
        self.tv.setColumnWidth(4, 90)

    def _on_search(self, text):
        t = (text or '').strip().lower()
        if not t:
            self._accept_pred = None
        else:
            self._accept_pred = lambda r: t in r['cn'].lower() or t in r['short'].lower() or t in r['name'].lower()
        self.proxy.refresh()

    def refresh(self):
        s = self.host.session
        if s.doc is None:
            return
        d = s.doc
        rows = []
        for h in (d.houses() or []):
            short = h['short']
            try:
                prod, drain, _ = d.house_power(short)
                net = int(prod) - int(drain)
                ptxt = str(net)
            except Exception:
                prod, drain, net, ptxt = 0, 0, 0, '—'
            attr = {}
            try:
                attr = d.house_attr(short) or {}
            except Exception:
                pass
            bmap = {}
            if h.get('is_player'):
                bmap['mark'] = ('玩家方', '#0071E3', '#E6F0FF')
            rows.append({
                'cn': h['cn'] or short, 'short': short, 'name': attr.get('name') or short,
                'money': '{:,}'.format(int(h['money'] or 0)), 'money_raw': int(h['money'] or 0),
                'tech': attr.get('tech', 0), 'mark': '', '_short': short, '_badge': bmap,
            })
        self._rows_raw = d.houses() or []
        self.set_rows(rows, '共 {} 个阵营 · 右侧修改立即写入内存，另存副本后生效'.format(len(rows)))
        self.insp.show_empty('选择左侧一个国家查看实力与科技参数', 'houses')

    def _render_detail(self, r):
        short = r['_short']
        d = self.host.session.doc
        h = next((x for x in self.host.session.houses() if x['short'] == short), None)
        if not h:
            return
        try:
            attr = d.house_attr(short) or {}
        except Exception as e:
            attr = {'iq': 0, 'tech': 0, 'player_ctrl': False}
        try:
            prod, drain, _ = d.house_power(short)
            prod, drain = int(prod), int(drain)
        except Exception:
            prod = drain = 0

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        badges = []
        if h.get('is_player'):
            badges.append(BadgeLabel('玩家方'))
        if attr.get('cur_player'):
            badges.append(BadgeLabel('当前控制方', T.GREEN_TEXT, T.GREEN_BG))
        self.detail_header(lay, '所属方 · ' + short, h['cn'] or short, badges or None)

        # 电力卡
        pbox, play = self.make_card_box('电力状况')
        net = prod - drain
        if abs(prod) > 100000 or abs(drain) > 100000:
            ptxt = '由引擎按在线建筑每帧实时重算'
        else:
            ptxt = '发电 {} · 耗电 {} · 净 {}'.format(prod, drain, net)
        pl = QLabel(ptxt)
        pl.setStyleSheet(f'font-size: 15px; font-weight: 700; color: {T.GREEN_TEXT if net >= 0 else T.RED}; border: none;')
        pnote = QLabel('缺电会导致基地防御与生产速度下降（引擎实时按建筑重算）')
        pnote.setWordWrap(True)
        pnote.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
        play.addWidget(pl)
        play.addWidget(pnote)
        lay.addWidget(pbox)

        # 参数编辑卡
        ebox, elay = self.make_card_box('实力与控制参数')

        # 资金
        r_money = QHBoxLayout()
        m_lbl = QLabel('资金 (Credits)')
        m_lbl.setStyleSheet('border: none; font-size: 13px;')
        ed_money = QLineEdit(str(h['money']))
        ed_money.setFixedWidth(140)
        ed_money.setAlignment(Qt.AlignRight)
        r_money.addWidget(m_lbl)
        r_money.addStretch(1)
        r_money.addWidget(ed_money)
        elay.addLayout(r_money)

        # 科技等级 0~10
        r_tech = QHBoxLayout()
        t_lbl = QLabel('科技等级 (TechLevel)')
        t_lbl.setStyleSheet('border: none; font-size: 13px;')
        sp_tech = QSpinBox()
        sp_tech.setRange(0, 10)
        sp_tech.setValue(int(attr.get('tech') or 0))
        sp_tech.setFixedWidth(100)
        r_tech.addWidget(t_lbl)
        r_tech.addStretch(1)
        r_tech.addWidget(sp_tech)
        elay.addLayout(r_tech)

        # IQ 0~5
        r_iq = QHBoxLayout()
        i_lbl = QLabel('智商 IQ (0~5)')
        i_lbl.setStyleSheet('border: none; font-size: 13px;')
        sp_iq = QSpinBox()
        sp_iq.setRange(0, 5)
        sp_iq.setValue(int(attr.get('iq') or 0))
        sp_iq.setFixedWidth(100)
        r_iq.addWidget(i_lbl)
        r_iq.addStretch(1)
        r_iq.addWidget(sp_iq)
        elay.addLayout(r_iq)

        # 玩家控制开关
        r_pc = QHBoxLayout()
        pc_lbl = QLabel('由玩家控制 (PlayerControl)')
        pc_lbl.setStyleSheet('border: none; font-size: 13px;')
        sw_pc = Switch(checked=bool(attr.get('player_ctrl')), parent=w)
        sw_pc.setEnabled(True)
        sw_pc.setChecked(bool(attr.get('player_ctrl')), animate=False)
        r_pc.addWidget(pc_lbl)
        r_pc.addStretch(1)
        r_pc.addWidget(sw_pc)
        elay.addLayout(r_pc)
        lay.addWidget(ebox)

        status_lbl = QLabel('')
        status_lbl.setStyleSheet(f'color: {T.GREEN_TEXT}; font-size: 12px;')
        lay.addWidget(status_lbl)

        def apply_all():
            try:
                mv = int(ed_money.text().replace(',', '').strip())
            except ValueError:
                QMessageBox.warning(self, '格式错误', '资金必须是整数。')
                return
            try:
                if mv != int(h['money'] or 0):
                    self.host.session.set_house_money(short, mv)
                d.set_house_attr(short, iq=int(sp_iq.value()), tech=int(sp_tech.value()),
                                 player_ctrl=bool(sw_pc.isChecked()))
            except Exception as e:
                QMessageBox.critical(self, '保存参数失败', str(e))
                return
            self.host.mark_dirty()
            status_lbl.setText('已写入内存（未落盘），另存副本后生效。')
            self.host.set_status('阵营 {} 参数已更新（仅内存）'.format(h['cn']))
            # 同步刷新左表格数值但不打断当前编辑卡
            for row in self.model.rows:
                if row.get('_short') == short:
                    row['money'] = '{:,}'.format(mv)
                    row['money_raw'] = mv
            self.model.layoutChanged.emit()

        sw_pc.toggled.connect(lambda _on: apply_all())
        lay.addWidget(make_button('应用参数修改', primary=True, on_click=apply_all))
        lay.addStretch(1)
        self.insp.set_body(w)
