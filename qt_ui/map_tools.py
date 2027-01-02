# -*- coding: utf-8 -*-
"""地图页顶部工具面板（按 HIG 任务分组收纳原版「地图·选位」全部功能，无「挪平地」）。

五组任务页签一行切换，不占三条长工具栏：
  0 单位刷兵：单位 / 所属 / 等级 / 放单位（手持放一次） / 连刷 / 删除该格单位（另附「放选中格」立即放）
  1 建筑：建筑 / 所属 / 放置（手持） / 放选中格 / 删除建筑 / 改所属方
  2 覆盖物：覆盖物 / 密度 / 替换 / 放置（手持） / 删除 / 删弹坑 / 全图清净坑
  3 地形树石：地形对象 / 种树放石（手持） / 种选中格 / 删树/石
  4 路径点与标记：列出标记… / 删该格标记 / + 添加标记 / X Y / 路径点 / 跳到点 / 写到X/Y / + 新建点 / 居中
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                              QSpinBox, QCheckBox, QLineEdit, QStackedWidget)

from . import theme as T
from .widgets import Card, SegmentedControl


class MapToolsPanel(Card):
    def __init__(self, page, parent=None):
        super().__init__(None, parent=parent, margins=(14, 10, 14, 12), shadow=False)
        self.page = page

        top = QHBoxLayout()
        top.setSpacing(12)
        self.seg = SegmentedControl(['单位刷兵', '建筑', '覆盖物', '地形树石', '路径点与标记'])
        self.seg.currentChanged.connect(self._on_seg)
        top.addWidget(self.seg)

        self.chip = QLabel('浏览模式')
        self.chip.setStyleSheet(f'background: #F0F0F4; color: {T.TEXT_SEC}; border-radius: 10px;'
                                ' padding: 4px 10px; font-size: 12px; font-weight: 600;')
        top.addWidget(self.chip)

        self.b_stop = self._btn('结束手持 / 笔刷', lambda: page.set_mode('browse'), primary=False)
        self.b_stop.setVisible(False)
        top.addWidget(self.b_stop)
        top.addStretch(1)
        self.lbl_hint = QLabel('左键放置/拿起 · 右键或中键拖图 · Esc 收回')
        self.lbl_hint.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        top.addWidget(self.lbl_hint)
        self.root.addLayout(top)

        self.stack = QStackedWidget()
        self.root.addWidget(self.stack)

        # ── 0 单位 ──
        w0, l0 = self._row_widget()
        self.cb_u_type = self._combo(w0, editable=True, width=220)
        l0.addWidget(QLabel('单位'))
        l0.addWidget(self.cb_u_type)
        l0.addWidget(QLabel('所属'))
        self.cb_u_house = self._combo(w0, editable=False, width=132)
        l0.addWidget(self.cb_u_house)
        l0.addWidget(QLabel('等级'))
        self.cb_u_vet = self._combo(w0, editable=False, width=76)
        self.cb_u_vet.addItem('新兵', 0)
        self.cb_u_vet.addItem('老兵', 1)
        self.cb_u_vet.addItem('精英', 2)
        l0.addWidget(self.cb_u_vet)
        l0.addWidget(QLabel('数量'))
        self.sp_n = QSpinBox()
        self.sp_n.setRange(1, 10)
        self.sp_n.setValue(1)
        self.sp_n.setFixedWidth(60)
        self.sp_n.setFixedHeight(30)
        self.sp_n.setToolTip('连刷时每次点击刷几个')
        l0.addWidget(self.sp_n)
        self.b_u_once = self._btn('放单位', page.place_units_handheld, True,
                                  '默认连续放置（与地编一致）：左键点哪放哪、按住拖动换格连刷，右键单击或 Esc 收回（严格落点，不挪平地）')
        l0.addWidget(self.b_u_once)
        l0.addWidget(self._btn('删除该格单位', page.delete_units_at_sel, False, '删除当前选中格上的全部单位（仅内存）'))
        l0.addWidget(self._btn('放选中格', page.place_unit_to_sel, False, '立即在当前选中格放当前数量型号的单位'))
        l0.addStretch(1)
        self.stack.addWidget(w0)

        # ── 1 建筑 ──
        w1, l1 = self._row_widget()
        self.cb_b_type = self._combo(w1, editable=True, width=220)
        self.cb_b_house = self._combo(w1, editable=False, width=140)
        l1.addWidget(QLabel('建筑'))
        l1.addWidget(self.cb_b_type)
        l1.addWidget(QLabel('所属'))
        l1.addWidget(self.cb_b_house)
        l1.addWidget(self._btn('放置', page.arm_building, True, '手持放置建筑：在地图上左键点哪里就在哪里建造（可连续点击），右键/Esc 收回'))
        l1.addWidget(self._btn('放选中格', page.place_building_to_sel, False, '立即在当前选中格放置一栋所选建筑'))
        l1.addWidget(self._btn('删除建筑', page.delete_bld_at_sel, False, '删除选中格地基上的建筑（含伴随动画清理）'))
        l1.addWidget(self._btn('改所属方', page.set_bld_owner_at_sel, False, '把选中建筑改为左侧「所属」选中的国家'))
        l1.addStretch(1)
        self.stack.addWidget(w1)

        # ── 2 覆盖物 ──
        w2, l2 = self._row_widget()
        l2.addWidget(QLabel('覆盖物'))
        self.cb_ovl = self._combo(w2, editable=True, width=210)
        l2.addWidget(self.cb_ovl)
        l2.addWidget(QLabel('密度'))
        self.sp_den = QSpinBox()
        self.sp_den.setRange(1, 15)
        self.sp_den.setValue(1)
        self.sp_den.setFixedWidth(64)
        l2.addWidget(self.sp_den)
        self.chk_replace = QCheckBox('替换')
        l2.addWidget(self.chk_replace)
        l2.addWidget(self._btn('放置', page.arm_overlay, True, '手持铺覆盖物：在地图上左键连续铺墙/矿，右键/Esc 退出'))
        l2.addWidget(self._btn('放选中格', page.place_overlay_to_sel, False, '立即在当前选中格放置所选覆盖物'))
        l2.addWidget(self._btn('删除', page.delete_overlay_at_sel, False, '删除当前选中格的覆盖物'))
        l2.addWidget(self._btn('删弹坑', page.delete_smudge_at_sel, False, '删除选中格所属整块弹坑'))
        l2.addWidget(self._btn('全图清净坑', page.clear_all_smudges, False, '清除整张地图上的全部弹坑/污染痕迹（仅内存）'))
        l2.addStretch(1)
        self.stack.addWidget(w2)

        # ── 3 地形对象（树/石） ──
        w3, l3 = self._row_widget()
        l3.addWidget(QLabel('地形对象'))
        self.cb_tree = self._combo(w3, editable=True, width=140)
        l3.addWidget(self.cb_tree)
        l3.addWidget(self._btn('种树/放石', page.arm_tree, True, '手持树种/岩石：在地图上左键连续放置，右键/Esc 收回'))
        l3.addWidget(self._btn('种到选中格', page.place_tree_to_sel, False, '立即在当前选中格放置一棵所选树种/岩石'))
        l3.addWidget(self._btn('删树/石', page.delete_tree_at_sel, False, '删除选中格上的树/石头等地形对象'))
        l3.addStretch(1)
        self.stack.addWidget(w3)

        # ── 4 路径点与标记（对应原版图 1「视图」行全部功能） ──
        w4, l4 = self._row_widget()
        l4.addWidget(self._btn('列出标记…', page.list_markers, False))
        l4.addWidget(self._btn('删该格标记', page.delete_markers_at_sel, False))
        l4.addWidget(self._btn('+ 添加标记', page.add_marker_at_sel, False))
        l4.addWidget(QLabel('X'))
        self.ed_x = QLineEdit()
        self.ed_x.setFixedWidth(50)
        self.ed_x.setFixedHeight(30)
        l4.addWidget(self.ed_x)
        l4.addWidget(QLabel('Y'))
        self.ed_y = QLineEdit()
        self.ed_y.setFixedWidth(50)
        self.ed_y.setFixedHeight(30)
        l4.addWidget(self.ed_y)
        for e in (self.ed_x, self.ed_y):
            e.returnPressed.connect(page.goto_xy)
        l4.addWidget(QLabel('路径点'))
        self.cb_wp = QComboBox()
        self.cb_wp.setEditable(True)
        self.cb_wp.setFixedWidth(76)
        self.cb_wp.setFixedHeight(30)
        l4.addWidget(self.cb_wp)
        l4.addWidget(self._btn('跳到点', page.goto_wp, False))
        b_wp_xy = self._btn('写到X/Y', page.set_wp_xy, False, '把所选路径点号改到 X / Y 坐标（只写存档里的路径点表，不动 .map）')
        l4.addWidget(b_wp_xy)
        l4.addWidget(self._btn('+ 新建点', page.new_wp, False, '在当前 X/Y（或选中格）新建一个路径点；路径点框填了空号就用该号'))
        l4.addWidget(self._btn('居中', page.center_sel, False))
        l4.addStretch(1)
        self.stack.addWidget(w4)

    def _btn(self, text, cb, primary=False, tip=None):
        from PySide6.QtWidgets import QPushButton
        b = QPushButton(text)
        if primary:
            b.setObjectName('PrimaryButton')
        b.setFixedHeight(30)
        if tip:
            b.setToolTip(tip)
        b.clicked.connect(lambda _=False: cb())
        return b

    def _combo(self, parent, editable=False, width=100):
        cb = QComboBox()
        cb.setEditable(editable)
        cb.setFixedWidth(width)
        cb.setFixedHeight(30)
        if width >= 200 and cb.view() is not None:
            cb.view().setMinimumWidth(width + 20)   # 中文名（ID）较长，弹出层加宽防省略号截断
        return cb

    def _row_widget(self):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 4, 0, 0)
        l.setSpacing(7)
        for c in w.findChildren(QLabel):
            c.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        return w, l

    def _on_seg(self, idx):
        self.stack.setCurrentIndex(idx)
        # 切换分组时若挂着不相干的手持，顺手回浏览，避免状态错配
        if self.page.mode not in ('browse',):
            self.page.set_mode('browse')

    def set_status_chip(self, text, active=False):
        self.chip.setText(text)
        self.b_stop.setVisible(active)
        if active:
            self.chip.setStyleSheet(f'background: {T.ACCENT}; color: #FFFFFF; border-radius: 10px;'
                                    ' padding: 4px 10px; font-size: 12px; font-weight: 600;')
        else:
            self.chip.setStyleSheet(f'background: #F0F0F4; color: {T.TEXT_SEC}; border-radius: 10px;'
                                    ' padding: 4px 10px; font-size: 12px; font-weight: 600;')

    def refresh_choices(self):
        d = self.page.host.session.doc
        if d is None:
            return
        # 所属下拉（通用函数填到指定 combo，保留旧选）
        def fill_houses(cb, with_inherit=False):
            cur = cb.currentData() if not with_inherit else cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            if with_inherit:
                cb.addItem('沿用模板', None)
            for h in (d.houses() or []):
                cb.addItem('{} ({})'.format(h.get('cn'), h.get('short')), h['short'])
            if cur is not None:
                i = cb.findData(cur)
                if i >= 0:
                    cb.setCurrentIndex(i)
            cb.blockSignals(False)

        # 单位所属：保留「沿用模板」选项（原版 UNIT_HOUSE_INHERIT）
        cur_uh = self.cb_u_house.currentData()
        self.cb_u_house.blockSignals(True)
        self.cb_u_house.clear()
        self.cb_u_house.addItem('沿用模板', None)
        for h in (d.houses() or []):
            self.cb_u_house.addItem('{} ({})'.format(h.get('cn'), h.get('short')), h['short'])
        if cur_uh:
            i = self.cb_u_house.findData(cur_uh)
            if i >= 0:
                self.cb_u_house.setCurrentIndex(i)
        self.cb_u_house.blockSignals(False)

        fill_houses(self.cb_b_house, with_inherit=False)

        # 单位/建筑下拉显示「中文名（英文ID）」（CSF UIName 查不到时只显 ID），itemData 恒为纯英文 ID
        gt = self._game_types(d)

        def type_label(tid):
            cn = ''
            if gt is not None:
                try:
                    cn = (gt.label_cn(tid) or '').strip()
                except Exception:
                    cn = ''
            if cn and cn.upper() != str(tid).upper():
                return '%s（%s）' % (cn, tid)
            return str(tid)

        # 单位型号
        if self.cb_u_type.count() == 0:
            try:
                names = sorted({p[0] for p in (d.placeable_unit_types() or []) if isinstance(p, (list, tuple)) and p})
            except Exception:
                names = []
            self.cb_u_type.blockSignals(True)
            for nm in names:
                self.cb_u_type.addItem(type_label(nm), nm)
            for pref in ('GGI', 'E1'):
                if pref in names:
                    self.set_unit_type(pref)
                    break
            self.cb_u_type.blockSignals(False)

        # 建筑型号（常用建筑优先排前，便于直接挑）
        if self.cb_b_type.count() == 0:
            bt = d.building_types() or {}
            all_names = sorted(bt.keys()) if isinstance(bt, dict) else []
            common = ['GAPOWR', 'GAREFN', 'GACNST', 'GAPILE', 'GAGARR', 'GADEP', 'GASYRD', 'GAWEAP',
                      'GALITE', 'NASAM', 'GAAAGUN', 'GTGCAN', 'GAPRIS', 'NAAPWR', 'NAREFN', 'NACNST',
                      'NAHAND', 'NAWEP', 'NARADR', 'YAPOWR', 'YAREFN', 'YACNST']
            ordered = [n for n in common if n in all_names] + [n for n in all_names if n not in common]
            self.cb_b_type.blockSignals(True)
            for nm in ordered:
                self.cb_b_type.addItem(type_label(nm), nm)
            self.cb_b_type.setCurrentIndex(
                next((i for i, nm in enumerate(ordered) if nm == 'GAPOWR'), 0 if ordered else -1))
            self.cb_b_type.blockSignals(False)

        # 覆盖物下拉（默认 #0 GASAND (墙)，与截图一致）
        if self.cb_ovl.count() == 0:
            ov = d.overlay_types_save() or {}
            items = []
            for idx in sorted(ov.keys()):
                info = ov[idx] or {}
                nm = info.get('name') or ('O%d' % idx)
                cat = ('墙' if info.get('wall') else
                       ('矿' if info.get('tiberium') else
                        ('石' if info.get('is_rock') else
                         ('箱' if info.get('crate') else '覆盖物'))))
                items.append((idx, '#{} {} ({})'.format(idx, nm, cat)))
            for idx, label in items:
                self.cb_ovl.addItem(label, idx)
            self.cb_ovl.setCurrentIndex(0)
            self.cb_ovl.setItemData(0, 0)

        # 树种/石头型号（默认 TREE01）
        if self.cb_tree.count() == 0:
            tt = d.terrain_type_table() or {}
            tnames = sorted({(v.get('name') or '') for v in tt.values() if v.get('name')})
            self.cb_tree.addItems(tnames)
            idx_t = next((i for i, n in enumerate(tnames) if n.upper() == 'TREE01'), -1)
            self.cb_tree.setCurrentIndex(idx_t if idx_t >= 0 else (0 if tnames else -1))

        # 路径点号下拉（存档里现有的路径点号）
        cur_wp = self.cb_wp.currentText()
        wps = d.waypoints_save() or {}
        self.cb_wp.blockSignals(True)
        self.cb_wp.clear()
        self.cb_wp.addItems([str(n) for n in sorted(wps.keys())])
        if cur_wp:
            self.cb_wp.setCurrentText(cur_wp)
        self.cb_wp.blockSignals(False)

    def _game_types(self, d):
        """按游戏目录缓存 GameTypes（含 ra2md.csf / 自带 CSF），用于 label_cn 中文名。"""
        if getattr(self, '_gt', None) is not None:
            return self._gt
        try:
            import game_ini as gi
            gdir = self.page.host.session.game_dir
            self._gt = gi.get_types(game_dir=gdir, save_dir=(getattr(d, 'path', '') or None))
        except Exception:
            self._gt = False
        return self._gt or None

    @staticmethod
    def _resolve_combo_type(cb):
        """取下拉框对应的纯英文型号 ID：下拉选中走 itemData；手输英文 ID 原样返回。"""
        txt = cb.currentText().strip()
        if '（' in txt and txt.endswith('）'):
            i = cb.currentIndex()
            if 0 <= i < cb.count() and cb.itemText(i) == txt and cb.itemData(i):
                return str(cb.itemData(i))
            return txt[txt.rfind('（') + 1:-1].strip()
        # 若手输文本恰好等于某条 itemData（如直接敲 GAPOWR），也优先取标准大写 ID
        i = cb.findData(txt.upper())
        if i >= 0 and txt == cb.itemData(i):
            return str(cb.itemData(i))
        return txt

    def unit_type(self):
        return self._resolve_combo_type(self.cb_u_type)

    def bld_type(self):
        return self._resolve_combo_type(self.cb_b_type)

    def set_unit_type(self, tid):
        tid = str(tid or '').strip()
        idx = self.cb_u_type.findData(tid)
        if idx < 0:
            idx = self.cb_u_type.findData(tid.upper())
        if idx >= 0:
            self.cb_u_type.setCurrentIndex(idx)
        else:
            self.cb_u_type.setCurrentText(tid)

    def ovl_spec(self):
        """解析当前覆盖物选择 → (idx, data, overwrite, err_msg)。"""
        d = self.page.host.session.doc
        ov = (d.overlay_types_save() or {}) if d else {}
        txt = self.cb_ovl.currentText().strip()
        idx = self.cb_ovl.currentData()
        if idx is None or txt.startswith('#') and idx not in ov:
            # 支持手动输 idx 或英文名
            tok = txt.split()[0].lstrip('#')
            try:
                idx = int(tok)
            except ValueError:
                idx = next((k for k, v in ov.items() if (v.get('name') or '').upper() == tok.upper()), None)
        if idx not in ov:
            return None, None, False, '覆盖物型号「%s」不在本档覆盖物表里' % txt
        info = ov[idx] or {}
        if info.get('wall'):
            data = None  # 墙由引擎自动算连接掩码
        elif info.get('tiberium'):
            data = max(1, min(15, int(self.sp_den.value())))  # 矿用密度
        else:
            data = 0  # 石头/废墟等非矿非墙恒写 0（避免影子错位成青色块）
        return idx, data, bool(self.chk_replace.isChecked()), None
