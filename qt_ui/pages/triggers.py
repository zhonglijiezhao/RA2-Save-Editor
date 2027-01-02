# -*- coding: utf-8 -*-
"""触发器页：分段筛选 + 搜索 + 列表 + 右侧 Inspector（滑动开关、事件/行为分组）。"""
from PySide6.QtCore import Qt, QModelIndex
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QTableView, QComboBox, QSplitter, QScrollArea,
                              QHeaderView, QFrame, QMessageBox, QPushButton)

from .. import theme as T
from ..widgets import (Card, SegmentedControl, SearchField, TableModel, FuncFilterProxy,
                       HIGDelegate, HIGTableView, Switch, clear_layout)
from ..icons import icon as make_icon


class TriggersPage(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._seg_idx = 0
        self._state_filter = '全部状态'
        self._ev_filter = None   # 选中的事件类型编号，None = 全部
        self._ac_filter = None   # 选中的行为类型编号，None = 全部
        self._current_sid = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(16)

        # 页头
        hdr = QVBoxLayout()
        hdr.setSpacing(3)
        e = QLabel('逻辑与脚本')
        e.setObjectName('Eyebrow')
        t = QLabel('触发器')
        t.setObjectName('PageTitle')
        self.sub = QLabel('')
        self.sub.setObjectName('PageSubtitle')
        hdr.addWidget(e)
        hdr.addWidget(t)
        hdr.addWidget(self.sub)
        root.addLayout(hdr)

        # 筛选栏
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.seg = SegmentedControl(['触发', '标签'])
        self.seg.currentChanged.connect(self._on_seg)
        self.state_combo = QComboBox()
        self.state_combo.setFixedHeight(32)
        self.state_combo.addItems(['全部状态', '仅启用', '仅禁用'])
        self.state_combo.currentTextChanged.connect(self._on_state_filter)
        # 事件类型 / 行为类型 两个下拉列表（按触发包含的事件类型筛选）
        self.ev_combo = QComboBox()
        self.ev_combo.setFixedHeight(32)
        self.ev_combo.setMaximumWidth(200)
        self.ev_combo.setToolTip('按「事件类型」筛选触发：只显示含有该事件的触发器')
        self.ev_combo.addItem('事件类型：全部', None)
        self.ev_combo.currentIndexChanged.connect(self._on_ev_filter)
        self.ac_combo = QComboBox()
        self.ac_combo.setFixedHeight(32)
        self.ac_combo.setMaximumWidth(210)
        self.ac_combo.setToolTip('按「行为类型」筛选触发：只显示含有该行为的触发器')
        self.ac_combo.addItem('行为类型：全部', None)
        self.ac_combo.currentIndexChanged.connect(self._on_ac_filter)
        self.search = SearchField('搜索名称、ID、事件或参数…', width=190)
        self.search.textChanged.connect(self._on_search)
        bar.addWidget(self.seg)
        bar.addWidget(self.state_combo)
        bar.addWidget(self.ev_combo)
        bar.addWidget(self.ac_combo)
        bar.addStretch(1)
        bar.addWidget(self.search)
        b_copy = QPushButton('复制')
        b_copy.clicked.connect(self._copy_selected)
        b_del = QPushButton('删除')
        b_del.clicked.connect(self._delete_selected)
        b_new = QPushButton('新建触发')
        b_new.setObjectName('PrimaryButton')
        b_new.clicked.connect(lambda: self._open_editor(None))
        bar.addWidget(b_copy)
        bar.addWidget(b_del)
        bar.addWidget(b_new)
        root.addLayout(bar)

        # 主体：左表格 + 右 Inspector
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        split.setChildrenCollapsible(False)

        lcard = Card(None, margins=(6, 6, 6, 6))
        self.model = TableModel([
            {'key': 'state', 'title': '状态', 'align': 'center'},
            {'key': 'name', 'title': '名称', 'bold': True},
            {'key': 'sid', 'title': 'ID', 'color': '#6E6E73'},
            {'key': 'ev_n', 'title': '事件', 'align': 'center', 'color': '#3A3A3C'},
            {'key': 'ac_n', 'title': '行为', 'align': 'center', 'color': '#3A3A3C'},
        ])
        self.proxy = FuncFilterProxy(self._accept)
        self.proxy.setSourceModel(self.model)
        self.tv = HIGTableView()
        self.tv.setModel(self.proxy)
        self.tv.setItemDelegate(HIGDelegate(self.tv))
        self.tv.verticalHeader().setVisible(False)
        self.tv.verticalHeader().setDefaultSectionSize(42)
        self.tv.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.tv.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tv.setColumnWidth(0, 92)
        self.tv.setColumnWidth(2, 92)
        self.tv.setColumnWidth(3, 54)
        self.tv.setColumnWidth(4, 54)
        self.tv.horizontalHeader().setFixedHeight(36)
        self.tv.setSelectionBehavior(QTableView.SelectRows)
        self.tv.setSelectionMode(QTableView.SingleSelection)
        self.tv.setShowGrid(False)
        self.tv.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tv.selectionModel().selectionChanged.connect(self._on_select)
        lcard.root.addWidget(self.tv)
        split.addWidget(lcard)

        # Inspector 外壳
        insp_outer = QFrame()
        insp_outer.setObjectName('Card')
        insp_outer.setFixedWidth(348)
        insp_outer.setStyleSheet(f"""
            QFrame#Card {{
                background: {T.SURFACE};
                border: 1px solid {T.BORDER};
                border-radius: 12px;
            }}
        """)
        iol = QVBoxLayout(insp_outer)
        iol.setContentsMargins(0, 0, 0, 0)
        self.insp_scroll = QScrollArea()
        self.insp_scroll.setObjectName('TrigInspScroll')
        self.insp_scroll.setWidgetResizable(True)
        self.insp_scroll.setStyleSheet('QScrollArea#TrigInspScroll { background: transparent; border: none; }')
        self.insp_holder = QWidget()
        self.insp_lay = QVBoxLayout(self.insp_holder)
        self.insp_lay.setContentsMargins(20, 18, 20, 18)
        self.insp_lay.setSpacing(12)
        self.insp_scroll.setWidget(self.insp_holder)
        iol.addWidget(self.insp_scroll)
        split.addWidget(insp_outer)

        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        root.addWidget(split, 1)

    # ------------------------------------------------------------------
    def refresh(self):
        s = self.host.session
        if s.doc is None:
            return
        # 「AI」记录实际是特遣部队/作战小队/动作脚本共用 ID 容器（§AI三大件），不属于触发器，
        # 2027-01-02 起不再混入触发器页；玩家地图定义的三件套在「作战小队」页查看，全量在「AI 与小队」页。
        rows = [r for r in s.trig_rows() if r['kind'] != 'AI']
        n_tr = sum(1 for r in rows if r['kind'] == '触发')
        n_tg = sum(1 for r in rows if r['kind'] == '标签')
        self.seg.set_items(['触发 {}'.format(n_tr), '标签 {}'.format(n_tg)])
        keep_sid = self._current_sid
        self.model.set_rows(rows)
        self.sub.setText('共 {} 条记录 · {} 个触发器，{} 个标签（特遣/小队/脚本见左侧「作战小队」页） · 右侧开关改启用'.format(
            len(rows), n_tr, n_tg))
        self._reload_type_combos()
        self.state_combo.setEnabled(self._seg_idx == 0)
        self.ev_combo.setEnabled(self._seg_idx == 0)
        self.ac_combo.setEnabled(self._seg_idx == 0)
        self.proxy.refresh()
        if keep_sid and not self.focus_sid(keep_sid, switch_seg=False):
            self._current_sid = None
            self._select_first_good()
        else:
            if not keep_sid:
                self._select_first_good()

    def focus_sid(self, sid, switch_seg=True):
        row_src = next((i for i, r in enumerate(self.model.rows) if r['sid'] == sid), None)
        if row_src is None:
            return False
        kind = self.model.rows[row_src]['kind']
        if kind not in ('触发', '标签'):
            return False
        seg_for_kind = {'触发': 0, '标签': 1}.get(kind, 0)
        if switch_seg and self._seg_idx != seg_for_kind:
            self._seg_idx = seg_for_kind
            self.seg.set_current(seg_for_kind, emit=False)
            self.state_combo.setEnabled(self._seg_idx == 0)
        if self.search.text():
            self.search.setText('')
        if self.state_combo.currentText() != '全部状态':
            self.state_combo.setCurrentText('全部状态')
        self._state_filter = '全部状态'
        self.ev_combo.blockSignals(True)
        self.ev_combo.setCurrentIndex(0)
        self.ev_combo.blockSignals(False)
        self.ac_combo.blockSignals(True)
        self.ac_combo.setCurrentIndex(0)
        self.ac_combo.blockSignals(False)
        self._ev_filter = None
        self._ac_filter = None
        self.proxy.refresh()
        pidx = self.proxy.mapFromSource(self.model.index(row_src, 0))
        if not pidx.isValid():
            return False
        self._current_sid = sid
        self.tv.selectRow(pidx.row())
        self.tv.scrollTo(pidx)
        # 同步重绘右栏 Inspector
        r = self.model.row_dict(row_src)
        if r is not None:
            self._render_inspector(r)
        return True

    def _accept(self, r):
        kinds = ('触发', '标签')
        if r.get('kind') != kinds[self._seg_idx]:
            return False
        if self._seg_idx == 0 and self._state_filter != '全部状态':
            if self._state_filter == '仅启用' and r.get('state_key') != 'on':
                return False
            if self._state_filter == '仅禁用' and r.get('state_key') not in ('off', 'disabled'):
                return False
        if self._seg_idx == 0:
            if self._ev_filter is not None and self._ev_filter not in r.get('_ev_types', ()):
                return False
            if self._ac_filter is not None and self._ac_filter not in r.get('_ac_types', ()):
                return False
        return True

    def _on_seg(self, idx):
        self._seg_idx = idx
        self.state_combo.setEnabled(idx == 0)
        self.ev_combo.setEnabled(idx == 0)
        self.ac_combo.setEnabled(idx == 0)
        self.proxy.refresh()
        self._select_first_good()

    def _on_state_filter(self, text):
        self._state_filter = text
        self.proxy.refresh()

    def _reload_type_combos(self):
        """刷新事件类型/行为类型下拉选项，尽量保留玩家当前已选中的类型。"""
        s = self.host.session
        for combo, opts, prefix in (
                (self.ev_combo, s.ev_type_options(), '事件类型'),
                (self.ac_combo, s.ac_type_options(), '行为类型')):
            cur = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem('{}：全部'.format(prefix), None)
            pick_i = 0
            for i, (tid, name, cnt) in enumerate(opts, start=1):
                combo.addItem('{}（{}）'.format(name, cnt), int(tid))
                tip = '类型编号 {} · 被 {} 条触发引用'.format(tid, cnt)
                combo.setItemData(i, tip, Qt.ToolTipRole)
                if cur is not None and int(cur) == int(tid):
                    pick_i = i
            combo.setCurrentIndex(pick_i)
            combo.blockSignals(False)
            want = int(opts[pick_i - 1][0]) if pick_i > 0 else None
            if combo is self.ev_combo:
                self._ev_filter = want
            else:
                self._ac_filter = want

    def _on_ev_filter(self, *_):
        d = self.ev_combo.currentData()
        self._ev_filter = int(d) if d is not None else None
        self.proxy.refresh()

    def _on_ac_filter(self, *_):
        d = self.ac_combo.currentData()
        self._ac_filter = int(d) if d is not None else None
        self.proxy.refresh()

    def _on_search(self, text):
        self.proxy.set_text(text)

    def _select_first_good(self):
        cnt = self.proxy.rowCount()
        if cnt == 0:
            self._render_empty('当前筛选条件下没有记录')
            return
        # 优先挑一条处于「启用」且带事件和行为的触发，演示效果最好
        pick = 0
        if self._seg_idx == 0:
            for prefer_on in (True, False):
                for i in range(min(cnt, 120)):
                    src = self.proxy.mapToSource(self.proxy.index(i, 0))
                    rd = self.model.row_dict(src.row())
                    if rd and rd.get('ev_n') and rd.get('ac_n') and int(rd['ev_n']) > 0 and int(rd['ac_n']) > 0:
                        if (not prefer_on) or rd.get('state_key') == 'on':
                            pick = i
                            break
                if pick:
                    break
        self.tv.selectRow(pick)
        idx = self.proxy.index(pick, 0)
        self.tv.scrollTo(idx)

    def _clear_insp(self):
        clear_layout(self.insp_lay)

    def _render_empty(self, msg):
        self._clear_insp()
        self.insp_lay.addStretch(1)
        t = QLabel(msg)
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px;')
        self.insp_lay.addWidget(t)
        self.insp_lay.addStretch(1)

    def _on_select(self, *_):
        idxs = self.tv.selectionModel().selectedRows()
        if not idxs:
            return
        src = self.proxy.mapToSource(idxs[0])
        r = self.model.row_dict(src.row())
        if not r:
            return
        self._current_sid = r['sid']
        self._render_inspector(r)

    def _render_inspector(self, r):
        self._clear_insp()
        s = self.host.session
        det = s.trig_detail(r['sid']) or {}
        st = det.get('rt', {})

        eb = QLabel('{} · {}'.format(r['kind'], r['sid']))
        eb.setObjectName('Eyebrow')
        title = QLabel(r['name'])
        title.setWordWrap(True)
        title.setStyleSheet(f'font-size: 20px; font-weight: 700; color: {T.TEXT};')
        self.insp_lay.addWidget(eb)
        self.insp_lay.addWidget(title)

        # 开关内嵌卡
        sw_box = QFrame()
        sw_box.setObjectName('SwBox')
        sw_box.setStyleSheet(f'QFrame#SwBox {{ background: #F5F5F8; border-radius: 10px; border: none; }}')
        sbl = QHBoxLayout(sw_box)
        sbl.setContentsMargins(14, 12, 14, 12)
        sbl.setSpacing(8)
        tv = QVBoxLayout()
        tv.setSpacing(3)
        lbl1 = QLabel('启用此触发')
        lbl1.setStyleSheet(f'font-weight: 600; font-size: 13px; color: {T.TEXT};')
        if r['kind'] != '触发':
            reason = '仅「触发」类型支持启用开关'
        elif not r.get('_can_toggle'):
            reason = '缺少运行期 TagNode，不可直接切换'
        else:
            reason = '立即写入内存 · 另存副本后生效'
        lbl2 = QLabel(reason)
        lbl2.setWordWrap(True)
        lbl2.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 11px;')
        tv.addWidget(lbl1)
        tv.addWidget(lbl2)
        sbl.addLayout(tv, 1)

        sw = Switch(checked=(r['state_key'] == 'on'))
        sw.setEnabled(bool(r.get('_can_toggle')))
        can_toggle = sw.isEnabled()
        sw.setChecked(r['state_key'] == 'on', animate=False)
        sw.setEnabled(can_toggle)
        if can_toggle:
            sw.toggled.connect(lambda on, sid=r['sid'], w=sw, l=lbl2: self._on_switch(sid, on, w, l))
        sbl.addWidget(sw, 0, Qt.AlignVCenter)
        self.insp_lay.addWidget(sw_box)

        b_edit = QPushButton('编辑事件与行为…')
        b_edit.setObjectName('PrimaryButton')
        b_edit.clicked.connect(lambda _=False, sid=r['sid']: self._open_editor(sid))
        self.insp_lay.addWidget(b_edit)

        # 事件组与行为组
        evs = det.get('events') or []
        acs = det.get('actions') or []
        self.insp_lay.addWidget(self._group_card('事件', evs, is_event=True))
        self.insp_lay.addWidget(self._group_card('行为', acs, is_event=False))
        self.insp_lay.addStretch(1)

    def _group_card(self, title, items, is_event=True):
        box = QFrame()
        box.setObjectName('GroupCard')
        box.setStyleSheet(f'QFrame#GroupCard {{ background: #FFFFFF; border: 1px solid {T.BORDER}; border-radius: 10px; }}')
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        hd = QLabel('{}  ·  {}'.format(title, len(items)))
        hd.setStyleSheet(f'font-size: 12px; font-weight: 700; color: {T.TEXT_SEC}; border: none;')
        lay.addWidget(hd)
        if not items:
            empty = QLabel('无运行期{}记录'.format(title))
            empty.setStyleSheet(f'font-size: 12px; color: {T.TEXT_TER}; border: none;')
            lay.addWidget(empty)
            return box

        for i, it in enumerate(items[:40]):
            row_w = QWidget()
            row_w.setStyleSheet('border: none;')
            rl = QVBoxLayout(row_w)
            rl.setContentsMargins(0, 4, 0, 4)
            rl.setSpacing(2)
            nm = QLabel(str(it.get('name') or ('未命名' + ('事件' if is_event else '行为'))))
            nm.setWordWrap(True)
            nm.setStyleSheet(f'font-size: 13px; font-weight: 600; color: {T.TEXT};')
            arg = it.get('arg_text') or it.get('text') or ''
            rl.addWidget(nm)
            if arg:
                al = QLabel(str(arg))
                al.setWordWrap(True)
                al.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC};')
                rl.addWidget(al)
            lay.addWidget(row_w)
            if i < min(len(items), 40) - 1:
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet(f'background: {T.SEPARATOR}; border: none;')
                lay.addWidget(sep)
        if len(items) > 40:
            more = QLabel('… 其余 {} 条将在完整迁移版中分页展示'.format(len(items) - 40))
            more.setStyleSheet(f'font-size: 11px; color: {T.TEXT_TER}; border: none;')
            lay.addWidget(more)
        return box

    def _on_switch(self, sid, on, widget, lbl):
        ok, msg, skey = self.host.session.toggle_trigger(sid, on)
        if not ok:
            widget.blockSignals(True)
            widget.setChecked(not on)
            widget.blockSignals(False)
            QMessageBox.warning(self, '切换失败', msg)
            return
        # 更新表格对应行
        for sr in range(self.model.rowCount()):
            if self.model.rows[sr].get('sid') == sid:
                self.model.dataChanged.emit(self.model.index(sr, 0),
                                            self.model.index(sr, self.model.columnCount() - 1))
                break
        self.proxy.refresh()
        self.host.set_status('触发 {}：{}'.format(sid, msg))
        self.host.mark_dirty()

    # ------------------------------------------------------------------
    def _open_editor(self, sid):
        from ..dialogs import TriggerEditDialog
        if self.host.session.doc is None:
            return
        dlg = TriggerEditDialog(self.host, sid=sid, parent=self)
        dlg.exec()
        keep = dlg.new_sid or sid
        self.host.session.rebuild_triggers()
        if keep:
            self.focus_sid(keep, switch_seg=True)
        self.host.refresh_pages_quiet()

    def open_current_editor(self):
        r = self.selected_row_or_current()
        if r is None:
            QMessageBox.information(self, '先选一个触发', '当前列表没有可编辑的触发记录。')
            return
        if r.get('kind') != '触发':
            QMessageBox.information(self, '请选择「触发」类型', '当前选中的是「{}」记录，请切到「触发」分段选择一条触发器。'.format(r.get('kind')))
            return
        self._open_editor(r['sid'])

    def selected_row_or_current(self):
        idxs = self.tv.selectionModel().selectedRows()
        if idxs:
            return self.model.row_dict(self.proxy.mapToSource(idxs[0]).row())
        if self._current_sid:
            return next((r for r in self.model.rows if r['sid'] == self._current_sid), None)
        return None

    def _copy_selected(self):
        r = self.selected_row_or_current()
        if not r:
            return
        if r.get('kind') != '触发':
            QMessageBox.information(self, '只能复制品类为触发的记录', '请在「触发」分段选中一条触发器再复制。')
            return
        try:
            res = self.host.session.doc.copy_trigger(r['sid'])
        except Exception as e:
            QMessageBox.critical(self, '复制触发失败', str(e))
            return
        self.host.mark_dirty()
        new_sid = res.get('sid') if isinstance(res, dict) else None
        self.host.session.rebuild_triggers()
        self.focus_sid(new_sid or r['sid'])
        self.host.set_status('已复制触发「{}」（仅内存，未落盘）'.format(r['name']))

    def _delete_selected(self):
        r = self.selected_row_or_current()
        if not r:
            return
        if r.get('kind') != '触发':
            QMessageBox.information(self, '删除对象限定', '请在「触发」分段选中一条触发器再删除（标签/AI 请对应页面处理）。')
            return
        msg = ('确定删除触发「{}」（ID {}）吗？\n\n'
               '会连同其运行期组件与挂接关系一并清理。只改当前内存，另存副本后生效。').format(r['name'], r['sid'])
        if QMessageBox.question(self, '确认删除触发', msg) != QMessageBox.Yes:
            return
        try:
            self.host.session.doc.remove_trigger(r['sid'])
        except Exception as e:
            QMessageBox.critical(self, '删除触发失败', str(e))
            return
        self.host.mark_dirty()
        self._current_sid = None
        self.host.session.rebuild_triggers()
        self.refresh()
        self.host.set_status('已删除触发「{}」（仅内存）'.format(r['name']))
