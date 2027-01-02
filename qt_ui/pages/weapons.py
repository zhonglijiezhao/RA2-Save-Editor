# -*- coding: utf-8 -*-
"""武器表页：
  · 单位型号视图：左侧型号列表，右侧四个武器槽替换（下拉框单击任意位置弹出完整武器列表）。
  · 武器列表视图：左侧列出本档全部武器（名称 / 伤害 / 射速 / 射程 / 弹头，可搜索、只看 ≠原版）；
    右侧可改伤害/射速/射程、按 rules 还原、改弹头 11 项装甲克制系数（与 tkinter 原版一致，
    额外支持按档内 +0x88 指针定位 mod 弹头），并可一键把武器装到指定型号槽位。全部先写内存。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QComboBox, QMessageBox, QPushButton, QHeaderView,
                              QCheckBox, QLineEdit, QGridLayout)

from editor_core import SaveDoc

from .. import theme as T
from ..pagekit import SplitPage, make_button, select_model_row
from ..widgets import SearchField, BadgeLabel, SegmentedControl
from ..dialogs_ai import PopupCombo

SLOT_LABELS = [
    ('primary', '主武器 Primary'),
    ('secondary', '副武器 Secondary'),
    ('elite_primary', '精英主武器 ElitePrimary'),
    ('elite_secondary', '精英副武器 EliteSecondary'),
]
SLOT_SHORT = {'primary': '主', 'secondary': '副',
              'elite_primary': '精主', 'elite_secondary': '精副'}

ARMOR_CN = {
    'none': '无装甲', 'flak': '防弹衣(Flak)', 'plate': '重甲(Plate)',
    'light': '轻甲', 'medium': '中甲', 'heavy': '重甲',
    'wood': '木质建筑', 'steel': '钢铁建筑', 'concrete': '混凝土建筑',
    'special1': '特殊1(专用)', 'special2': '特殊2(防空等)',
}

COLS_TYPE = [
    {'key': 'type', 'title': '型号', 'bold': True},
    {'key': 'cn', 'title': '武器名称注释', 'color': '#6E6E73'},
    {'key': 'p', 'title': '主武器'},
    {'key': 's', 'title': '副武器'},
]
COLS_WEP = [
    {'key': 'wlabel', 'title': '武器名称', 'bold': True},
    {'key': 'dmg', 'title': '伤害', 'align': 'center'},
    {'key': 'rof', 'title': '射速', 'align': 'center'},
    {'key': 'rng', 'title': '射程(格)', 'align': 'center'},
    {'key': 'wh', 'title': '弹头', 'align': 'center'},
]


def _fmt_rng(w):
    rc = w.get('range_cells')
    if rc is None:
        return str(w.get('range', '?'))
    try:
        f = float(rc)
        if f < 0:
            return '无限/特殊'
        return ('%g' % round(f, 2))
    except Exception:
        return str(rc)


class WeaponsPage(SplitPage):
    def __init__(self, host):
        super().__init__(host, '单位 Type 模板 / 武器库', '武器表', 'weapon', inspector_width=440)
        self._mode = 0   # 0=单位型号, 1=武器列表
        self.seg = SegmentedControl(['单位型号', '武器列表'])
        self.seg.currentChanged.connect(self._on_seg)
        self.search = SearchField('搜索型号名或武器名…', width=230)
        self.search.textChanged.connect(self._on_search)
        self.chk_diff = QCheckBox('只看 ≠原版')
        self.chk_diff.setToolTip('只显示伤害/射速/射程与官方原版不同（或官方没有的新增武器）')
        self.chk_diff.setVisible(False)
        self.chk_diff.toggled.connect(self._on_diff_toggled)
        self.bar_lay.addWidget(self.seg)
        self.bar_lay.addWidget(self.search)
        self.bar_lay.addWidget(self.chk_diff)
        self.bar_lay.addStretch(1)
        self._wep_names = []
        self._wep_info = {}
        self._wep_objs = []
        self._wh_by_w = {}

        self.attach_table(COLS_TYPE, row_height=42)
        # 型号列宽自适应，武器名称长一点也能看清
        hdr = self.tv.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setMinimumSectionSize(80)
        self._raw_list = []
        self._wep_rows = []
        self._preserve_type = None
        self._preserve_wep = None
        self._cur_wep = None
        self._wep_stats_msg = ''
        self._wep_verse_msg = ''
        self._last_unit_type = None
        # 测试/外部可直读的控件句柄
        self.w_dmg_edit = None
        self.w_rof_edit = None
        self.w_rng_edit = None
        self.verse_edits = []

    # ------------------------------------------------------------------
    def _on_seg(self, idx):
        self._mode = idx
        self.chk_diff.setVisible(idx == 1)
        self.chk_diff.setEnabled(idx == 1)
        cols = COLS_WEP if idx == 1 else COLS_TYPE
        self.model.columns = cols
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(cols) - 1)
        hdr = self.tv.horizontalHeader()
        if idx == 1:
            hdr.setSectionResizeMode(0, QHeaderView.Stretch)
            for c, w in ((1, 58), (2, 52), (3, 76), (4, 110)):
                hdr.setSectionResizeMode(c, QHeaderView.Fixed)
                self.tv.setColumnWidth(c, w)
            self._apply_rows(self._wfilter(self.search.text()), keep_wep=self._cur_wep)
            self._update_wep_subtitle()
        else:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.Stretch)
            for c in (2, 3):
                hdr.setSectionResizeMode(c, QHeaderView.Stretch)
            self._apply_rows(self._type_filter(self.search.text()))
            self.sub_lbl.setText('共 {} 个单位型号、{} 种武器 · 修改武器槽会改变该型号全部单位的装备（先写内存）'.format(
                len(self.model.rows), len(self._wep_names)))

    def _update_wep_subtitle(self):
        ndiff = sum(1 for r in self._wep_rows if r.get('_diff'))
        self.sub_lbl.setText(
            '本档共 {} 种武器（{} 种 ≠官方原版，★ 标出）· 点选武器后右侧可改数值与克制表（先写内存）'.format(
                len(self._wep_rows), ndiff))

    def _type_filter(self, text):
        t = (text or '').strip().lower()
        base = [{'type': r['type'], 'cn': r['cn'], 'p': r['p'], 's': r['s'], '_raw': r['_raw']}
                for r in self._type_rows_cache()] if t else self._type_rows_cache()
        if not t:
            return base
        return [r for r in base if t in r['type'].lower() or t in r['cn'].lower() or t in r['p'].lower() or t in r['s'].lower()]

    def _type_rows_cache(self):
        return getattr(self, '_type_rows_all', [])

    def _wfilter(self, text):
        t = (text or '').strip().lower()
        only_diff = self.chk_diff.isChecked()
        out = []
        for r in self._wep_rows:
            if only_diff and not r.get('_diff'):
                continue
            if t and t not in r['wname'].lower() and t not in r.get('wh', '').lower():
                continue
            out.append(r)
        return out

    def _apply_rows(self, rows, keep_wep=None):
        target_name = keep_wep
        if target_name is None and self._mode == 1:
            sel = self.selected_row()
            if sel and '_w' in sel:
                target_name = sel.get('wname')
        self.set_rows(rows, auto_select=False)
        chosen = None
        if target_name:
            for sr, r in enumerate(rows):
                if r.get('wname') == target_name:
                    chosen = sr
                    break
        if chosen is None and rows:
            chosen = 0
        if chosen is not None:
            select_model_row(self.tv, self.model, self.proxy, chosen)
        if not rows:
            self.insp.show_empty('没有匹配的武器记录' if self._mode == 1 else '没有匹配的型号记录', 'weapon')

    def _on_search(self, text):
        self._apply_rows(self._type_filter(text) if self._mode == 0 else self._wfilter(text))

    def _on_diff_toggled(self, _on):
        if self._mode == 1:
            self._apply_rows(self._wfilter(self.search.text()), keep_wep=self._cur_wep)

    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        try:
            self._raw_list = d.unit_weapon_list() or []
        except Exception as e:
            self._raw_list = []
            self.host.set_status('读取武器表失败：' + str(e))
        try:
            self._wep_objs = d.weapon_objects() or []
            self._wep_names = sorted({w['name'] for w in self._wep_objs if w.get('name')})
            self._wep_info = {w['name']: w for w in self._wep_objs if w.get('name')}
        except Exception:
            self._wep_names, self._wep_info, self._wep_objs = [], {}, []

        # 弹头关系：优先按存档内 +0x88 指针直查（覆盖 mod 弹头），查不到的再退回 rules 映射
        try:
            self._wh_by_w = d.warhead_map_by_ptr() or {}
        except Exception:
            self._wh_by_w = {}
        try:
            whm_rules = d.weapon_warhead_map() or {}
        except Exception:
            whm_rules = {}

        self._type_rows_all = []
        for it in self._raw_list:
            sl = it.get('slots') or {}
            self._type_rows_all.append({
                'type': it.get('type') or '?',
                'cn': it.get('cn') or '',
                'p': (sl.get('primary') or {}).get('name') or '—',
                's': (sl.get('secondary') or {}).get('name') or '—',
                '_raw': it,
            })
        self._wep_rows = []
        for w in sorted(self._wep_objs, key=lambda x: (x.get('name') or '').lower()):
            if not w.get('name'):
                continue
            nm = w['name']
            try:
                marks, _has_off = d._weapon_diff(nm, w['damage'], w['rof'], w['range_cells'])
                diff_s = '；'.join(marks or [])
            except Exception:
                diff_s = ''
            wh_info = self._wh_by_w.get(nm)
            wh_name = (wh_info or {}).get('name') or whm_rules.get(nm) or '?'
            self._wep_rows.append({
                'wlabel': ('★ ' if diff_s else '') + nm,
                'wname': nm,
                'dmg': w.get('damage', '?'),
                'rof': w.get('rof', '?'),
                'rng': _fmt_rng(w),
                'wh': wh_name,
                '_w': w,
                '_diff': diff_s,
                '_wh': wh_info,
            })

        keep_type = self._preserve_type
        keep_wep = self._preserve_wep
        self._preserve_type = None
        self._preserve_wep = None
        if self._mode == 0:
            self.model.columns = COLS_TYPE
            self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS_TYPE) - 1)
            self._apply_rows(self._type_filter(self.search.text()))
            self.sub_lbl.setText('共 {} 个单位型号、{} 种武器 · 修改武器槽会改变该型号全部单位的装备（先写内存）'.format(
                len(self.model.rows), len(self._wep_names)))
            if keep_type:
                for sr in range(self.model.rowCount()):
                    if self.model.rows[sr].get('type') == keep_type:
                        select_model_row(self.tv, self.model, self.proxy, sr)
                        break
        else:
            self.model.columns = COLS_WEP
            self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS_WEP) - 1)
            hdr = self.tv.horizontalHeader()
            hdr.setSectionResizeMode(0, QHeaderView.Stretch)
            for c, w in ((1, 58), (2, 52), (3, 76), (4, 110)):
                hdr.setSectionResizeMode(c, QHeaderView.Fixed)
                self.tv.setColumnWidth(c, w)
            self._apply_rows(self._wfilter(self.search.text()), keep_wep=keep_wep)
            self._update_wep_subtitle()

    # ------------------------------------------------------------------
    def _render_detail(self, r):
        if self._mode == 1:
            self._render_weapon(r)
        else:
            self._render_unit(r)

    def _render_unit(self, r):
        self._last_unit_type = r['type']
        it = r['_raw']
        slots = it.get('slots') or {}
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.detail_header(lay, '武器槽配置 · Type 模板', it['type'],
                           BadgeLabel(it.get('cn') or '型号模板', '#6E6E73', '#F0F0F4'))

        tip = QLabel('提示：改的是该型号的 Type 定义，存档里所有同型号单位都会一起换武器。点下面下拉框直接选武器。')
        tip.setWordWrap(True)
        tip.setStyleSheet(f'font-size: 12px; color: {T.ORANGE_TEXT}; background: #FFF6EA;'
                          ' border-radius: 8px; padding: 8px 10px; border: none;')
        lay.addWidget(tip)

        sbox, slay = self.make_card_box('四个武器槽（单击下拉选武器）')
        combos = {}
        for key, label in SLOT_LABELS:
            cur = (slots.get(key) or {}).get('name') or ''
            row_l = QLabel(label)
            row_l.setStyleSheet(f'font-size: 12px; font-weight: 600; color: {T.TEXT_SEC}; border: none;')
            cb = PopupCombo()
            cb.setMinimumHeight(32)
            cb.addItem(cur or '（空 / 未装备）', cur)
            for nm in self._wep_names:
                if nm != cur:
                    cb.addItem(nm, nm)
            cb.setCurrentIndex(0)
            slay.addWidget(row_l)
            slay.addWidget(cb)
            combos[key] = cb
        lay.addWidget(sbox)

        # 武器参数参考卡（四个槽选中的武器参数都列出来，方便对照）
        info_lbl = QLabel('')
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC};')

        def show_info():
            lines = []
            short = {'primary': '主武器', 'secondary': '副武器', 'elite_primary': '精英主', 'elite_secondary': '精英副'}
            for k, _lbl in SLOT_LABELS:
                nm = (combos[k].currentData() or '').strip()
                inf = self._wep_info.get(nm)
                if inf:
                    lines.append('{}：伤害 {} · 射速 {} · 射程 {} 格'.format(
                        short[k], inf.get('damage', '?'), inf.get('rof', '?'), _fmt_rng(inf)))
            info_lbl.setText('\n'.join(lines) if lines else '未选择具体武器')
        for cb in combos.values():
            cb.currentIndexChanged.connect(lambda _i, cb=cb: show_info())
        show_info()
        lay.addWidget(info_lbl)

        def apply_changes():
            changed = []
            try:
                for key, cb in combos.items():
                    new_nm = str(cb.currentData() or '').strip()
                    old_nm = (slots.get(key) or {}).get('name') or ''
                    if not new_nm or new_nm == old_nm:
                        continue
                    if new_nm not in self._wep_info:
                        raise RuntimeError('武器「{}」不在本档武器对象表里'.format(new_nm))
                    self.host.session.doc.set_unit_weapon(it['type'], key, new_nm, also_elite=False)
                    changed.append('{} → {}'.format(key, new_nm))
            except Exception as e:
                QMessageBox.critical(self, '替换武器失败', str(e))
                self._preserve_type = it['type']
                self.refresh()
                return
            if changed:
                self.host.mark_dirty()
                self.host.set_status('已替换 {} 的武器：{}（仅内存，另存副本后生效）'.format(it['type'], ', '.join(changed)))
            self._preserve_type = it['type']
            self.refresh()

        lay.addWidget(make_button('应用武器槽修改', primary=True, on_click=apply_changes))
        lay.addStretch(1)
        self.insp.set_body(w)

    # ------------------------------------------------------------------
    # 武器列表视图：参数编辑（照搬 tkinter 原版）+ 弹头克制表 + 一键装备
    # ------------------------------------------------------------------
    def _wep_users_in_save(self, wname):
        """存档里哪些型号把该武器装在四个槽之一 → 简表 list（如 E1(主/副)）。"""
        out = []
        for it in self._raw_list:
            sl = it.get('slots') or {}
            tags = [SLOT_SHORT[k] for k, _ in SLOT_LABELS
                    if ((sl.get(k) or {}).get('name') or '') == wname]
            if tags:
                out.append('{}({})'.format(it.get('type'), '/'.join(tags)))
        return out

    def _render_weapon(self, r):
        wdata = r['_w']
        wname = r['wname']
        prev_cur = self._cur_wep
        same = (wname == prev_cur)
        self._cur_wep = wname
        self._wep_cur_off = wdata.get('off')
        if not same:
            self._wep_stats_msg = ''
            self._wep_verse_msg = ''

        d = self.host.session.doc
        wh_info = r.get('_wh')
        if wh_info is None:
            try:
                wh_info = d.warhead_of_weapon(wname)
            except Exception:
                wh_info = None
        wh_name = (wh_info or {}).get('name') or r.get('wh') or '?'

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.detail_header(lay, '武器库 · Weapon', wname,
                           BadgeLabel('伤害 {} · 射程 {} 格'.format(r['dmg'], r['rng']), T.ACCENT_SOFT_TEXT, T.ACCENT_SOFT))

        diff_s = r.get('_diff') or ''
        diff_lbl = QLabel(('与官方原版不同：' + diff_s) if diff_s else '与官方原版一致')
        diff_lbl.setWordWrap(True)
        diff_lbl.setStyleSheet(f'font-size: 12px; color: {T.ORANGE_TEXT if diff_s else T.GREEN_TEXT}; border: none;')
        lay.addWidget(diff_lbl)

        # ① 武器数值（可改）——三行排布，窄面板也不会把单位挤出去
        box, blay = self.make_card_box('武器数值 · 改存档里的真实值（先写内存）')
        fgrid = QGridLayout()
        fgrid.setHorizontalSpacing(8)
        fgrid.setVerticalSpacing(6)
        self.w_dmg_edit = QLineEdit(str(wdata.get('damage', '')))
        self.w_rof_edit = QLineEdit(str(wdata.get('rof', '')))
        cur_cells = wdata.get('range_cells', 0)
        self.w_rng_edit = QLineEdit('%g' % cur_cells if isinstance(cur_cells, (int, float)) else str(cur_cells))
        for i, (lab, unit, ed, tip) in enumerate((
                ('伤害', '点（0~100000）', self.w_dmg_edit, 'Damage：每发基础伤害，0~100000'),
                ('射速', '帧（越小越快，1~2000）', self.w_rof_edit, 'ROF：开火间隔帧数，越小射速越快'),
                ('射程', '格（0.125~255，步进 0.125）', self.w_rng_edit, 'Range：单位格，须为 1/8 格（0.125）整数倍'))):
            l = QLabel(lab)
            l.setStyleSheet(f'font-size: 12px; font-weight: 600; color: {T.TEXT_SEC}; border: none;')
            ed.setMinimumHeight(30)
            ed.setFixedWidth(96)
            ed.setToolTip(tip)
            u = QLabel(unit)
            u.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
            u.setToolTip(tip)
            fgrid.addWidget(l, i, 0)
            fgrid.addWidget(ed, i, 1)
            fgrid.addWidget(u, i, 2)
        fgrid.setColumnStretch(2, 1)
        blay.addLayout(fgrid)

        brow = QHBoxLayout()
        brow.setSpacing(8)
        brow.addWidget(make_button('应用数值', primary=True,
                                   on_click=lambda _c=False, nm=wname: self.apply_weapon_stats(nm)))
        brow.addWidget(make_button('按 rules 还原',
                                   on_click=lambda _c=False, nm=wname: self.fill_rules_values(nm)))
        brow.addStretch(1)
        blay.addLayout(brow)

        self.w_stats_msg = QLabel(self._wep_stats_msg)
        self.w_stats_msg.setWordWrap(True)
        self.w_stats_msg.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
        blay.addWidget(self.w_stats_msg)

        users = self._wep_users_in_save(wname)
        n_users = len(users)
        u_txt = ('本档装备它的型号：' + '、'.join(users[:8]) + (' 等 %d 个' % n_users if n_users > 8 else '')) if users \
            else '本档没有型号把它装在主/副/精英槽（可作为抛射体/导弹/副武器内部调用）'
        ulbl = QLabel(u_txt)
        ulbl.setWordWrap(True)
        ulbl.setToolTip('\n'.join(users) if users else '')
        ulbl.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
        blay.addWidget(ulbl)
        lay.addWidget(box)

        # ② 弹头克制表（11 项，两列）
        vtitle = '弹头克制表 · ' + (wh_name if wh_info else '%s（未定位到档内对象）' % wh_name)
        vbox, vlay = self.make_card_box(vtitle)
        vtip = QLabel('伤害 × 系数（100 = 100%）。注意：克制表存在弹头对象上，共用同一弹头的其他武器也会一起变。')
        vtip.setWordWrap(True)
        vtip.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
        vlay.addWidget(vtip)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        verses = (wh_info or {}).get('verses') or []
        self.verse_edits = []
        for i in range(SaveDoc.VERSES_COUNT):
            col = (i // 6) * 3
            row = i % 6
            aname = SaveDoc.ARMOR_ORDER[i]
            al = QLabel('%d %s' % (i + 1, aname))
            al.setToolTip(ARMOR_CN.get(aname, aname))
            al.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
            ve = QLineEdit('%g' % (verses[i] * 100) if i < len(verses) else '')
            ve.setFixedWidth(52)
            ve.setMinimumHeight(26)
            ve.setEnabled(wh_info is not None)
            ve.setToolTip('{}：0~1000（%）'.format(ARMOR_CN.get(aname, aname)))
            pl = QLabel('%')
            pl.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
            grid.addWidget(al, row, col)
            grid.addWidget(ve, row, col + 1)
            grid.addWidget(pl, row, col + 2)
            self.verse_edits.append(ve)
        # 标签列固定宽、编辑框紧跟标签，多余空间只放在两组之间和末尾
        for c in (0, 3):
            grid.setColumnMinimumWidth(c, 74)
            grid.setColumnStretch(c, 0)
        for c in (1, 4):
            grid.setColumnStretch(c, 0)
        grid.setColumnMinimumWidth(2, 10)
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(5, 0)
        vlay.addLayout(grid)

        vbar = QHBoxLayout()
        b_vapply = make_button('应用克制表', primary=False,
                               on_click=lambda _c=False, nm=wname: self.apply_weapon_verses(nm))
        b_vapply.setEnabled(wh_info is not None)
        vbar.addWidget(b_vapply)
        vbar.addStretch(1)
        vlay.addLayout(vbar)
        self.verse_msg_lbl = QLabel(self._wep_verse_msg)
        self.verse_msg_lbl.setWordWrap(True)
        self.verse_msg_lbl.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
        vlay.addWidget(self.verse_msg_lbl)
        lay.addWidget(vbox)

        # ③ 一键装备（保留原有功能）
        ebox, elay = self.make_card_box('把「{}」装备到单位型号'.format(wname))
        tip = QLabel('修改的是该型号的 Type 模板：所有同型号单位（含敌方同型号）都会换装备。')
        tip.setWordWrap(True)
        tip.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
        elay.addWidget(tip)

        cb_type = PopupCombo()
        for it in self._raw_list:
            t = it.get('type') or ''
            cn = it.get('cn') or ''
            cb_type.addItem('{}  {}'.format(t, cn).strip(), t)
        # 默认选上次看的型号
        want = self._last_unit_type or (self._raw_list[0]['type'] if self._raw_list else '')
        wi = cb_type.findData(want)
        if wi >= 0:
            cb_type.setCurrentIndex(wi)
        elay.addWidget(QLabel('目标单位型号：'))
        elay.addWidget(cb_type)

        def pick_target_type():
            cur_t = cb_type.currentText().strip().split()[0] if cb_type.currentText().strip() else ''
            di = cb_type.currentData()
            if di and cb_type.findText(cb_type.currentText()) >= 0:
                # 精确匹配到下拉项时以 currentData 为准
                for i in range(cb_type.count()):
                    if cb_type.itemText(i) == cb_type.currentText():
                        return str(cb_type.itemData(i))
            return cur_t

        def do_equip(slot_key, slot_label):
            tname = pick_target_type()
            if not tname:
                QMessageBox.warning(self, '先选型号', '请选择要换武器的单位型号。', parent=self)
                return
            try:
                self.host.session.doc.set_unit_weapon(tname, slot_key, wname, also_elite=False)
            except Exception as e:
                QMessageBox.critical(self, '换武器失败', str(e), parent=self)
                return
            # 同步刷新型号缓存，方便切回「单位型号」看到结果
            self._raw_list = self.host.session.doc.unit_weapon_list() or []
            self._type_rows_all = []
            for it in self._raw_list:
                sl = it.get('slots') or {}
                self._type_rows_all.append({
                    'type': it.get('type') or '?', 'cn': it.get('cn') or '',
                    'p': (sl.get('primary') or {}).get('name') or '—',
                    's': (sl.get('secondary') or {}).get('name') or '—', '_raw': it,
                })
            self._last_unit_type = tname
            self.host.mark_dirty()
            self.host.set_status('✅ 已将「{}」装到 {} 的{}（仅内存，另存副本后生效）'.format(wname, tname, slot_label))

        for slot_key, slot_label in SLOT_LABELS:
            btn_text = '装为' + slot_label.split()[0]
            # ★clicked 信号会带一个 checked=False 参数，必须用首参 _checked 吃掉，否则会覆盖 sk 默认值
            b = make_button(btn_text,
                            primary=(slot_key == 'primary'),
                            on_click=lambda _checked=False, sk=slot_key, sl=slot_label: do_equip(sk, sl))
            elay.addWidget(b)

        lay.addWidget(ebox)
        lay.addStretch(1)
        self.insp.set_body(w)

    # ---- 写操作（供按钮与自检直接调用） ----
    def _cur_wep_row(self, wname=None):
        name = wname or self._cur_wep
        return next((r for r in self._wep_rows if r['wname'] == name), None)

    def apply_weapon_stats(self, wname=None):
        d = self.host.session.doc
        if d is None or self.w_dmg_edit is None:
            return False
        row = self._cur_wep_row(wname)
        if not row:
            return False
        name = row['wname']
        wdata = d._find_weapon(name)
        dmg_s = self.w_dmg_edit.text().strip()
        rof_s = self.w_rof_edit.text().strip()
        rng_s = self.w_rng_edit.text().strip()
        todo = {}
        try:
            if dmg_s:
                vd = int(float(dmg_s))
                if vd != int(wdata['damage']):
                    if not (0 <= vd <= 100000):
                        raise ValueError('伤害超出 0..100000（收到 %d）' % vd)
                    todo['damage'] = vd
            if rof_s:
                vr = int(float(rof_s))
                if vr != int(wdata['rof']):
                    if not (1 <= vr <= 2000):
                        raise ValueError('射速超出 1..2000 帧（收到 %d）' % vr)
                    todo['rof'] = vr
            if rng_s:
                vc = float(rng_s)
                raw = int(round(vc * 256))
                if raw != int(round(wdata['range_cells'] * 256)):
                    if raw % 32:
                        raise ValueError('射程精度只到 1/8 格（0.125），收到 %s' % rng_s)
                    lo, hi = d.RANGE_MIN_L, d.RANGE_MAX_L
                    if not (lo <= raw <= hi):
                        raise ValueError('射程超出 %g ~ %g 格（收到 %g 格）'
                                         % (lo / 256.0, hi / 256.0, raw / 256.0))
                    todo['range'] = vc
        except Exception as e:
            QMessageBox.critical(self, '改不了', '%s' % e, parent=self)
            return False

        try:
            results = [d.set_weapon_field(name, f, v) for f, v in todo.items()]
        except Exception as e:
            # 已有部分写入时也要刷新界面，保证显示值与内存一致
            self._preserve_wep = name
            self.refresh()
            QMessageBox.critical(self, '改不了', '%s' % e, parent=self)
            return False

        ch = [x for x in results if x['changed']]
        warns = [x.get('warn') for x in results if x.get('warn')]
        labels = {'damage': '伤害', 'rof': '射速', 'range': '射程'}
        if ch:
            self.host.mark_dirty()
            desc = '、'.join('{} {}→{}'.format(
                labels.get(x['field'], x['field']),
                ('%g格' % (x['old'] / 256.0)) if x['field'] == 'range' else x['old'],
                ('%g格' % (x['new'] / 256.0)) if x['field'] == 'range' else x['new'])
                for x in ch)
            self._wep_stats_msg = warns[0] if warns else ('已改 %d 项：%s（仅内存，另存副本后生效）' % (len(ch), desc))
            self.host.set_status('%s：%s（尚未保存）' % (name, desc))
        else:
            self._wep_stats_msg = warns[0] if warns else '数值没变（未写入新值）'
            self.host.set_status('%s 数值未变' % name)
        self._preserve_wep = name
        self.refresh()
        return True

    def fill_rules_values(self, wname=None):
        name = wname or self._cur_wep
        if not name or self.w_dmg_edit is None:
            return False
        r = (SaveDoc._rules_all() or {}).get(name) or {}
        if not r.get('Damage'):
            QMessageBox.information(self, '还原', 'rules 里没有这把武器的定义，没法还原', parent=self)
            return False
        if r.get('Damage'):
            self.w_dmg_edit.setText(r['Damage'])
        if r.get('ROF'):
            self.w_rof_edit.setText(r['ROF'])
        if r.get('Range'):
            self.w_rng_edit.setText(r['Range'])
        self._wep_stats_msg = '已填入 rules 的值 —— 点「应用数值」才写入'
        self.w_stats_msg.setText(self._wep_stats_msg)
        return True

    def apply_weapon_verses(self, wname=None):
        d = self.host.session.doc
        if d is None or not self.verse_edits:
            return False
        row = self._cur_wep_row(wname)
        name = row['wname'] if row else (wname or self._cur_wep)
        if not name:
            return False
        wh_info = d.warhead_of_weapon(name)
        if not wh_info:
            QMessageBox.warning(self, '没有弹头', '在存档里定位不到这把武器的弹头对象', parent=self)
            return False
        # 先全部校验再写，避免改一半报错
        vals = []
        for i, ed in enumerate(self.verse_edits):
            s = ed.text().strip()
            if not s:
                vals.append(None)
                continue
            try:
                pct = float(s)
            except Exception:
                QMessageBox.critical(self, '改不了', '第 %d 项（%s）不是数字：%r'
                                     % (i + 1, SaveDoc.ARMOR_ORDER[i], s), parent=self)
                return False
            if not (0 <= pct <= 1000):
                QMessageBox.critical(self, '改不了', '第 %d 项百分比超出 0..1000（收到 %g）'
                                     % (i + 1, pct), parent=self)
                return False
            vals.append(pct)

        n = 0
        try:
            for i, pct in enumerate(vals):
                if pct is None:
                    continue
                r = d.set_warhead_verse(wh_info['name'], i + 1, pct, wh_off=wh_info['off'])
                if r['changed']:
                    n += 1
        except Exception as e:
            self._preserve_wep = name
            self.refresh()
            QMessageBox.critical(self, '改不了', '%s' % e, parent=self)
            return False

        whname = wh_info['name']
        self._wep_verse_msg = ('已改 %d 项（仅内存，共用「%s」的武器一起生效）' % (n, whname)) if n else '数值没变'
        if n:
            self.host.mark_dirty()
        self.host.set_status('弹头 %s 的克制表改了 %d 项（尚未保存）' % (whname, n))
        self._preserve_wep = name
        self.refresh()
        return True
