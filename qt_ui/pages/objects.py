# -*- coding: utf-8 -*-
"""单位与建筑页：筛选 + 列表 + 右侧属性检查器（Inspector）。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QTableView, QComboBox, QSplitter, QScrollArea, QHeaderView)

from .. import theme as T
from ..widgets import (Card, SegmentedControl, SearchField, TableModel, FuncFilterProxy,
                       HIGDelegate, HIGTableView, KeyValueRow, BadgeLabel, clear_layout)
from ..icons import icon as make_icon


class ObjectsPage(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._cat_idx = 0
        self._house_filter = '全部阵营'

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(16)

        # 页头
        hdr = QVBoxLayout()
        hdr.setSpacing(3)
        e = QLabel('地图实体')
        e.setObjectName('Eyebrow')
        t = QLabel('单位与建筑')
        t.setObjectName('PageTitle')
        self.sub = QLabel('')
        self.sub.setObjectName('PageSubtitle')
        hdr.addWidget(e)
        hdr.addWidget(t)
        hdr.addWidget(self.sub)
        root.addLayout(hdr)

        # 工具行
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.seg = SegmentedControl(['全部', '作战单位', '建筑'])
        self.seg.currentChanged.connect(self._on_seg)
        self.house_combo = QComboBox()
        self.house_combo.setFixedHeight(32)
        self.house_combo.setMinimumWidth(150)
        self.house_combo.currentTextChanged.connect(self._on_house)
        self.search = SearchField('搜索型号、所属方…', width=250)
        self.search.textChanged.connect(self._on_search)
        bar.addWidget(self.seg)
        bar.addWidget(self.house_combo)
        bar.addStretch(1)
        bar.addWidget(self.search)
        root.addLayout(bar)

        # 分割：表格 + Inspector
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        split.setChildrenCollapsible(False)

        lcard = Card(None, margins=(6, 6, 6, 6))
        self.model = TableModel([
            {'key': 'name_disp', 'title': '型号', 'bold': True},
            {'key': 'cat', 'title': '类别', 'align': 'center'},
            {'key': 'house', 'title': '所属方'},
            {'key': 'pos', 'title': '坐标 (X, Y)'},
            {'key': 'hp', 'title': '生命值', 'align': 'right'},
            {'key': 'vet', 'title': '等级', 'align': 'center'},
        ])
        self.proxy = FuncFilterProxy(self._accept)
        self.proxy.setSourceModel(self.model)
        self.tv = HIGTableView()
        self.tv.setModel(self.proxy)
        self.tv.setItemDelegate(HIGDelegate(self.tv))
        self.tv.verticalHeader().setVisible(False)
        self.tv.horizontalHeader().setStretchLastSection(False)
        self.tv.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tv.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tv.horizontalHeader().setMinimumSectionSize(90)
        self.tv.verticalHeader().setDefaultSectionSize(42)
        self.tv.setSelectionBehavior(QTableView.SelectRows)
        self.tv.setSelectionMode(QTableView.SingleSelection)
        self.tv.setShowGrid(False)
        self.tv.setAlternatingRowColors(False)
        self.tv.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tv.selectionModel().selectionChanged.connect(self._on_select)
        self.tv.doubleClicked.connect(self._on_double)
        lcard.root.addWidget(self.tv)
        split.addWidget(lcard)

        # 右侧 Inspector
        self.insp_card = Card(None, margins=(20, 18, 20, 18))
        self.insp_card.setFixedWidth(310)
        split.addWidget(self.insp_card)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        root.addWidget(split, 1)

        self._loaded_once = False

    def refresh(self):
        s = self.host.session
        if s.doc is None:
            return
        self.model.set_rows(s.obj_rows())
        cur_h = self.house_combo.currentText()
        self.house_combo.blockSignals(True)
        self.house_combo.clear()
        houses = ['全部阵营']
        for h in s.houses():
            label = h['cn'] or h['short']
            if label not in houses:
                houses.append(label)
        self.house_combo.addItems(houses)
        self.house_combo.setCurrentText(cur_h if cur_h in houses else '全部阵营')
        self.house_combo.blockSignals(False)
        self.house_filter = self.house_combo.currentText()
        self.proxy.refresh()

        units = sum(1 for r in s.obj_rows() if r['cat_key'] == 'unit')
        blds = len(s.obj_rows()) - units
        self.sub.setText('共 {} 个实体：{} 个作战单位、{} 个建筑 · 双击任意一行可在「地图视图」中定位选中'.format(
            len(s.obj_rows()), units, blds))
        self._render_empty_insp()

    def _accept(self, r):
        if self._cat_idx == 1 and r.get('cat_key') != 'unit':
            return False
        if self._cat_idx == 2 and r.get('cat_key') != 'bld':
            return False
        if self._house_filter != '全部阵营' and r.get('house') != self._house_filter:
            return False
        return True

    def _on_seg(self, idx):
        self._cat_idx = idx
        self.proxy.refresh()

    def _on_house(self, text):
        self._house_filter = text or '全部阵营'
        self.proxy.refresh()

    def _on_search(self, text):
        self.proxy.set_text(text)

    def _clear_insp(self):
        clear_layout(self.insp_card.root)

    def _render_empty_insp(self):
        self._clear_insp()
        self.insp_card.root.addStretch(1)
        ic = QLabel()
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(make_icon('objects', '#C7C7CC').pixmap(48, 48))
        t = QLabel('未选择实体')
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(f'font-size: 16px; font-weight: 700; color: {T.TEXT_SEC};')
        s = QLabel('在左侧列表中点选查看属性，\n双击跳转到地图上的对应位置。')
        s.setAlignment(Qt.AlignCenter)
        s.setWordWrap(True)
        s.setStyleSheet(f'color: {T.TEXT_TER}; font-size: 12px;')
        for w in (ic, t, s):
            self.insp_card.root.addWidget(w)
        self.insp_card.root.addStretch(1)

    def _on_double(self, idx):
        src = self.proxy.mapToSource(idx)
        r = self.model.row_dict(src.row())
        if r:
            self._jump_to_map(r, attempt=0)

    def _jump_to_map(self, r, attempt=0):
        """切到地图视图并把指定对象所在格居中、选中对象、高亮标注（底图异步未就绪时自动重试）。"""
        import time
        from PySide6.QtCore import QTimer
        gx, gy = r.get('x'), r.get('y')
        if gx is None or gy is None:
            return
        gx, gy = int(gx), int(gy)
        if attempt == 0:
            self.host.switch_page('map')
        mp = getattr(self.host, 'page_map', None) or self.host._pages.get('map')
        if mp is None:
            return
        if mp.engine is None:
            if attempt == 0:
                self.host.set_status('地图底图加载中，加载完成后自动定位…')
            if attempt < 80:
                QTimer.singleShot(250, lambda: self._jump_to_map(r, attempt + 1))
            else:
                self.host.set_status('地图加载超时，未能自动定位 ({}, {})'.format(gx, gy))
            return
        label = r.get('name_disp') or r.get('name') or ''
        # 先放大到 1x 再居中，保证 47px 的小单位（如奶牛）一眼能看见
        mp.canvas.set_zoom_level(max(1.0, mp.canvas.zoom))
        mp.jump_to_cell(gx, gy)
        # 给目标对象一个醒目的绿圈反馈 + 浮动标签
        mp.feedback_marks.append((gx, gy, label, time.time()))
        if getattr(mp, '_anim_timer', None) is not None:
            mp._anim_timer.start()
        mp.canvas.update()
        self.host.set_status('已在地图定位：{} @({}, {})'.format(label, gx, gy))

    def _on_select(self, *_):
        idxs = self.tv.selectionModel().selectedRows()
        if not idxs:
            return
        src = self.proxy.mapToSource(idxs[0])
        r = self.model.row_dict(src.row())
        if not r:
            return
        self._clear_insp()
        kind_lbl = QLabel('属性检查器 · ' + r['cat'])
        kind_lbl.setObjectName('Eyebrow')
        title = QLabel(r.get('name_disp') or r['name'])
        title.setStyleSheet(f'font-size: 22px; font-weight: 700; color: {T.TEXT};')
        sub = BadgeLabel(r['house'], T.ACCENT_SOFT_TEXT, T.ACCENT_SOFT)
        hwrap = QHBoxLayout()
        hwrap.addWidget(sub)
        hwrap.addStretch(1)
        self.insp_card.root.addWidget(kind_lbl)
        self.insp_card.root.addWidget(title)
        self.insp_card.root.addLayout(hwrap)

        kv = QWidget()
        kl = QVBoxLayout(kv)
        kl.setContentsMargins(0, 12, 0, 0)
        kl.setSpacing(0)
        rows = [('型号 ID', r['name']), ('类别', r['cat']), ('所属方', r['house']), ('地图坐标', r['pos']),
                ('生命值', str(r['hp'])), ('老练等级', r['vet']), ('内存偏移', r['off_hex'])]
        for i, (k, v) in enumerate(rows):
            kl.addWidget(KeyValueRow(k, v, last=(i == len(rows) - 1)))
        self.insp_card.root.addWidget(kv)
        self.insp_card.root.addStretch(1)
