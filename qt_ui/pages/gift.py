# -*- coding: utf-8 -*-
"""赠送与刷兵（放置与建筑工作台）：坐标生成单位（三级安全回退）+ 建筑归属/电力/拆除管理。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                              QSpinBox, QPlainTextEdit, QStackedWidget, QMessageBox)

from .. import theme as T
from ..pagekit import page_header, make_button, build_table, InspectorCard
from ..widgets import Card, SegmentedControl, SearchField, KeyValueRow, BadgeLabel, Switch


class GiftPage(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._seg_idx = 0
        self._bld_accept = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)
        hl, self.sub = page_header('放置与地图对象管理', '赠送与刷兵', '按坐标生成新单位（自动沿用存档模板），或管理现有建筑的归属与电力')
        root.addLayout(hl)

        bar = QHBoxLayout()
        self.seg = SegmentedControl(['放置新单位', '建筑管理'])
        self.seg.currentChanged.connect(self._on_seg)
        bar.addWidget(self.seg)
        self.search = SearchField('筛选建筑型号或坐标…', width=260)
        self.search.textChanged.connect(self._on_bld_search)
        self.search.setVisible(False)
        bar.addWidget(self.search)
        bar.addStretch(1)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # 左栏 Stack
        self.lstack = QStackedWidget()

        # Page 0: 放置新单位
        p0 = QWidget()
        p0l = QVBoxLayout(p0)
        p0l.setContentsMargins(0, 0, 0, 0)
        p0l.setSpacing(12)

        form = Card('生成新单位参数', '坐标为格子坐标 (X, Y)；目标格被占用时自动在附近找空格（auto_nudge）')
        fl = form.root
        grid_rows = []

        def field_row(label, w):
            h = QHBoxLayout()
            lb = QLabel(label)
            lb.setStyleSheet(f'font-size: 13px; color: {T.TEXT};')
            lb.setMinimumWidth(100)
            h.addWidget(lb)
            h.addWidget(w, 1)
            return h

        self.cb_type = QComboBox()
        self.cb_type.setEditable(True)
        self.cb_type.setFixedHeight(32)
        self.cb_house = QComboBox()
        self.cb_house.setFixedHeight(32)
        self.cb_vet = QComboBox()
        self.cb_vet.addItem('新兵 (0)', 0)
        self.cb_vet.addItem('老兵 (1)', 1)
        self.cb_vet.addItem('精英 (2)', 2)
        self.cb_vet.setFixedHeight(32)

        xy_w = QWidget()
        xyl = QHBoxLayout(xy_w)
        xyl.setContentsMargins(0, 0, 0, 0)
        xyl.setSpacing(8)
        self.sp_x = QSpinBox()
        self.sp_x.setRange(0, 999)
        self.sp_x.setValue(50)
        self.sp_y = QSpinBox()
        self.sp_y.setRange(0, 999)
        self.sp_y.setValue(50)
        xyl.addWidget(QLabel('X'))
        xyl.addWidget(self.sp_x, 1)
        xyl.addWidget(QLabel('Y'))
        xyl.addWidget(self.sp_y, 1)

        cnt_w = QWidget()
        cl = QHBoxLayout(cnt_w)
        cl.setContentsMargins(0, 0, 0, 0)
        self.sp_n = QSpinBox()
        self.sp_n.setRange(1, 20)
        self.sp_n.setValue(1)
        cl.addWidget(self.sp_n)

        fl.addLayout(field_row('单位型号', self.cb_type))
        fl.addLayout(field_row('所属方', self.cb_house))
        fl.addLayout(field_row('老练等级', self.cb_vet))
        fl.addLayout(field_row('生成坐标', xy_w))
        fl.addLayout(field_row('生成数量', cnt_w))

        b_spawn = make_button('在指定坐标生成单位', primary=True, on_click=self.spawn_units)
        fl.addWidget(b_spawn)
        p0l.addWidget(form)

        log_card = Card('操作记录', '每次放置的方式与结果')
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        f = QFont('Microsoft YaHei UI')
        f.setPixelSize(12)
        self.log.setFont(f)
        self.log.setStyleSheet('background: #FAFAFC; border: 1px solid #EEEEF2; border-radius: 8px;')
        log_card.root.addWidget(self.log)
        p0l.addWidget(log_card, 1)
        self.lstack.addWidget(p0)

        # Page 1: 建筑管理表格
        p1 = QWidget()
        p1l = QVBoxLayout(p1)
        p1l.setContentsMargins(0, 0, 0, 0)
        p1l.setSpacing(0)
        bcard = Card(None, margins=(6, 6, 6, 6))
        self.tv, self.model, self.proxy = build_table([
            {'key': 'type', 'title': '建筑型号', 'bold': True},
            {'key': 'house', 'title': '所属方'},
            {'key': 'pos', 'title': '坐标'},
            {'key': 'hp', 'title': 'HP', 'align': 'right'},
        ])
        bcard.root.addWidget(self.tv)
        p1l.addWidget(bcard)
        self.lstack.addWidget(p1)
        self.tv.selectionModel().selectionChanged.connect(self._on_bld_select)

        body.addWidget(self.lstack, 1)

        # 右栏：放置时显示路径点速查，管理时显示建筑详情（宽 360）
        self.right_box = QVBoxLayout()
        right_wrap = QWidget()
        right_wrap.setFixedWidth(380)
        right_wrap.setLayout(self.right_box)
        self.insp = InspectorCard(self, width=380)
        # 直接把 insp 放进 right_wrap（宽度由 insp 自身决定）
        right_wrap.layout().setContentsMargins(0, 0, 0, 0)
        right_wrap.layout().addWidget(self.insp)
        right_wrap.layout().addStretch(1)
        # 清理占位布局引用
        self.right_box = right_wrap.layout()
        body.addWidget(self.insp)

        self._house_short_map = {}
        self._blds = []

    def _on_seg(self, idx):
        self._seg_idx = idx
        self.lstack.setCurrentIndex(idx)
        self.search.setVisible(idx == 1)
        if idx == 1:
            self.refresh_blds()
            if self._blds and self.tv.selectionModel().hasSelection():
                pass
            else:
                self.insp.show_empty('选择左侧一栋建筑进行归属、电力或拆除管理', 'houses')
        else:
            self.refresh_right_spawn()

    def _on_bld_search(self, text):
        t = (text or '').strip().lower()
        self.proxy._pred = (None if not t else lambda r: t in r['type'].lower() or t in r['house'].lower() or t in r['pos'])
        self.proxy.invalidateFilter()

    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        try:
            pts = d.placeable_unit_types() or []
        except Exception:
            pts = []
        cur_t = self.cb_type.currentText()
        self.cb_type.blockSignals(True)
        self.cb_type.clear()
        names = sorted({p[0] for p in pts if isinstance(p, (list, tuple)) and p})
        if not names:
            names = sorted({u['type'] for u in (d.unit_records() or []) if u.get('type')})
        self.cb_type.addItems(names)
        if cur_t and cur_t in names:
            self.cb_type.setCurrentText(cur_t)
        elif names:
            self.cb_type.setCurrentText(names[0])
        self.cb_type.blockSignals(False)

        cur_h = self.cb_house.currentData() or 'Americans'
        self.cb_house.clear()
        self._house_short_map = {}
        for h in (d.houses() or []):
            self.cb_house.addItem('{} ({})'.format(h['cn'], h['short']), h['short'])
            self._house_short_map[h['short']] = h['cn']
        idx_h = self.cb_house.findData(cur_h)
        self.cb_house.setCurrentIndex(idx_h if idx_h >= 0 else 0)

        # 可见区域中心作默认生成坐标
        try:
            va = (d.visible_area() or {}).get('local')
            if va and va[2] > 0:
                self.sp_x.setValue(int(va[0] + va[2] // 2))
                self.sp_y.setValue(int(va[1] + va[3] // 2))
        except Exception:
            pass

        self.refresh_blds()
        self.refresh_right_spawn()

    def refresh_right_spawn(self):
        d = self.host.session.doc
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        t = QLabel('常用路径点坐标速查')
        t.setStyleSheet(f'font-size: 16px; font-weight: 700; color: {T.TEXT};')
        s = QLabel('点选路径点可自动填入左侧生成坐标')
        s.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC};')
        lay.addWidget(t)
        lay.addWidget(s)

        tv, model, proxy = build_table([
            {'key': 'wp', 'title': '路径点', 'align': 'center', 'color': '#6E6E73'},
            {'key': 'pos', 'title': '坐标 (X, Y)', 'bold': True},
        ], row_height=32)
        rows = []
        try:
            wps = d.waypoints_save() or {}
            if isinstance(wps, dict):
                items = sorted(wps.items(), key=lambda kv: (isinstance(kv[0], int), kv[0]))
                for wno, xy in items:
                    if isinstance(xy, (list, tuple)) and len(xy) >= 2:
                        cx, cy = xy[0], xy[1]
                        rows.append({'wp': str(wno), 'pos': '({}, {})'.format(cx, cy), '_x': cx, '_y': cy})
        except Exception:
            pass
        model.set_rows(rows)
        tv.setFixedHeight(470)
        tv.selectionModel().selectionChanged.connect(lambda: self._pick_wp(model, tv))
        lay.addWidget(tv)

        tip = QLabel('三级放置策略：优先源码直写（零骨架克隆），回退类型参数直写，最后按同型号模板克隆。修改仅写内存，记得点「另存副本…」。')
        tip.setWordWrap(True)
        tip.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC};')
        lay.addWidget(tip)
        lay.addStretch(1)
        self.insp.set_body(w)

    def _pick_wp(self, model, tv):
        idxs = tv.selectionModel().selectedRows()
        if not idxs:
            return
        r = model.row_dict(idxs[0].row())
        if r and isinstance(r.get('_x'), int) and isinstance(r.get('_y'), int):
            self.sp_x.setValue(r['_x'])
            self.sp_y.setValue(r['_y'])
            self.host.set_status('已填入路径点坐标 ({}, {})'.format(r['_x'], r['_y']))

    def _append_log(self, text):
        import time
        self.log.appendPlainText('[%s] %s' % (time.strftime('%H:%M:%S'), text))

    def spawn_units(self):
        d = self.host.session.doc
        if d is None:
            return
        tname = self.cb_type.currentText().strip()
        if not tname:
            QMessageBox.warning(self, '未选型号', '请先选择要放置的单位型号。')
            return
        house = self.cb_house.currentData() or 'Americans'
        vet = int(self.cb_vet.currentData() or 0)
        n = int(self.sp_n.value())
        x0, y0 = int(self.sp_x.value()), int(self.sp_y.value())

        ok_cnt, last_err, _placed = self.host.session.spawn_units(tname, house, vet, x0, y0, n=n, auto_nudge=True)
        errs = [last_err] if last_err else []
        if ok_cnt:
            self._append_log('已放置 {} 个 {} → 目标 ({}, {}) 附近（仅内存）'.format(ok_cnt, tname, x0, y0))
        if ok_cnt:
            self.host.mark_dirty()
            self.host.set_status('已放置 {} 个 {} 单位（仅内存，未落盘）'.format(ok_cnt, tname))
            # 让地图页缓存标记位失效，下次切过去自动重读
            mp_page = self.host._pages.get('map')
            if mp_page is not None:
                mp_page.invalidate_entities()
        if errs:
            QMessageBox.warning(self, '部分放置失败', '成功 {} 个后停止：{}'.format(ok_cnt, errs[0]))
        elif ok_cnt:
            QMessageBox.information(self, '放置完成', '已在 ({}, {}) 附近成功生成 {} 个 {}。\n\n当前只改了内存，点右上「另存副本…」保存成新档后进游戏验证。'.format(
                x0, y0, ok_cnt, tname))

    # ------------------------------------------------------------------
    def refresh_blds(self):
        d = self.host.session.doc
        if d is None:
            return
        hs = {}
        for h in (d.houses() or []):
            hs[h['key']] = h['cn'] or h['short']
        rows = []
        for b in (d.buildings() or []):
            rows.append({
                'type': b.get('type', '?'),
                'house': hs.get(b.get('house'), str(b.get('house'))),
                'pos': '({}, {})'.format(b.get('x'), b.get('y')),
                'hp': b.get('hp', '—'),
                '_b': b,
            })
        self._blds = rows
        self.model.set_rows(rows)
        self.proxy.invalidateFilter()
        if self._seg_idx == 1:
            self.sub.setText('共 {} 栋存活建筑 · 可改所属方、开关工作电力或彻底拆除'.format(len(rows)))

    def _group_index(self, b):
        """复刻原版 idx 口径：buildings()['base'] == _bld_group 记录偏移 + 72。"""
        return self.host.session.bld_group_index(b)

    def _on_bld_select(self, *_):
        idxs = self.tv.selectionModel().selectedRows()
        if not idxs:
            return
        r = self.model.row_dict(self.proxy.mapToSource(idxs[0]).row())
        if not r:
            return
        b = r['_b']
        d = self.host.session.doc
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.insp_title_helper(lay, b, r['house'])
        lay.addWidget(self.make_kv_simple([
            ('型号', b.get('type')), ('坐标', '({}, {})'.format(b.get('x'), b.get('y'))),
            ('生命值', str(b.get('hp'))), ('当前所属方', r['house']),
        ]))

        # 电力开关
        pbox = QVBoxLayout()
        pb = Card(None, margins=(12, 10, 12, 10), shadow=False)
        pl = QHBoxLayout()
        lb = QLabel('启用工作电力 (POWERED_ON)')
        lb.setStyleSheet(f'font-size: 12px; color: {T.TEXT};')
        sw = Switch(checked=True)
        cur_on = True
        try:
            st = d.building_power(b['base']) or {}
            cur_on = bool(st.get('on', True))
        except Exception:
            pass
        sw.setEnabled(True)
        sw.setChecked(cur_on, animate=False)
        pl.addWidget(lb)
        pl.addStretch(1)
        pl.addWidget(sw)
        pbl = pb.root
        pbl.addLayout(pl)
        note = QLabel('关闭后：防御塔不开火、工厂不生产（发电建筑仍发电）。')
        note.setWordWrap(True)
        note.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC};')
        pbl.addWidget(note)
        lay.addWidget(pb)

        def on_power(on):
            try:
                d.set_building_power(bool(on), base=b['base'])
                self.host.mark_dirty()
                self.host.set_status('建筑 {} 电力开关已{}（仅内存）'.format(b['type'], '开启' if on else '关闭'))
            except Exception as e:
                sw.blockSignals(True)
                sw.setChecked(not on, animate=False)
                sw.blockSignals(False)
                QMessageBox.critical(self, '切换电力失败', str(e))
        sw.toggled.connect(on_power)

        # 更换所属方
        hcard = Card('更换所属方', None, margins=(12, 10, 12, 10), shadow=False)
        cb = QComboBox()
        for short, cn in self._house_short_map.items():
            cb.addItem('{} ({})'.format(cn, short), short)
        hcard.root.addWidget(cb)
        b_own = make_button('应用所属方', on_click=lambda: self._set_owner(b, cb.currentData()))
        hcard.root.addWidget(b_own)
        lay.addWidget(hcard)

        lay.addStretch(1)
        b_del = make_button('彻底拆除这栋建筑（含伴随动画）…', on_click=lambda: self._del_bld(b))
        b_del.setStyleSheet(f'color: {T.RED};')
        lay.addWidget(b_del)
        self.insp.set_body(w)

    def insp_title_helper(self, lay, b, house_cn):
        e = QLabel('建筑详情')
        e.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px; font-weight: 700;')
        t = QLabel(b.get('type') or '?')
        t.setStyleSheet(f'font-size: 24px; font-weight: 700; color: {T.TEXT};')
        lay.addWidget(e)
        lay.addWidget(t)

    def make_kv_simple(self, pairs):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        for i, (k, v) in enumerate(pairs):
            l.addWidget(KeyValueRow(k, v, last=(i == len(pairs) - 1)))
        return w

    def _set_owner(self, b, short):
        idx = self._group_index(b)
        if idx is None:
            QMessageBox.critical(self, '定位失败', '无法定位该建筑在建筑组里的序号。')
            return
        try:
            self.host.session.doc.set_building_owner(short, idx=idx)
        except Exception as e:
            QMessageBox.critical(self, '更换所属方失败', str(e))
            return
        self.host.mark_dirty()
        self.refresh_blds()
        self.host.set_status('建筑 {} 所属方已改为 {}（仅内存）'.format(b['type'], short))

    def _del_bld(self, b):
        idx = self._group_index(b)
        if idx is None:
            QMessageBox.critical(self, '定位失败', '无法定位该建筑在建筑组里的序号，已中止（存档未改动）。')
            return
        msg = ('确定彻底删除这栋建筑吗？\n\n类型：{}\n位置：({}, {})\n\n'
               '会连同全部附属动画对象与格子占用一起清理（原版已验证零孤儿模式）。\n只改当前内存，另存副本后生效。').format(
                   b['type'], b.get('x'), b.get('y'))
        if QMessageBox.question(self, '确认删除建筑', msg) != QMessageBox.Yes:
            return
        try:
            self.host.session.doc.remove_building(idx)
        except Exception as e:
            QMessageBox.critical(self, '删除失败（存档未改动）', str(e))
            return
        self.host.mark_dirty()
        mp_page = self.host._pages.get('map')
        if mp_page is not None:
            mp_page.invalidate_entities()
        self.insp.show_empty('建筑已拆除，选择其它建筑继续', 'houses')
        self.refresh_blds()
        self.host.set_status('已删除建筑 {}（仅内存）'.format(b['type']))
