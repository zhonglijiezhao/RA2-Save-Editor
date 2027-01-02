# -*- coding: utf-8 -*-
"""挂接与标签页：挂接总览 / 孤儿标签 / 可挂接建筑 三视图 + 右侧详情与主触发联动。"""
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QMessageBox,
                              QPlainTextEdit)

from .. import theme as T
from ..pagekit import SplitPage, make_button
from ..widgets import SearchField, SegmentedControl, BadgeLabel


class OrphanWorker(QThread):
    """孤儿标签计算较重（大档约 15~18s），放后台线程只读计算，不卡主界面。"""
    done = Signal(int, list)

    def __init__(self, doc, gen, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.gen = gen

    def run(self):
        try:
            r = self.doc.attach_orphan_tags() or []
        except Exception:
            r = []
        self.done.emit(self.gen, r)

COLS = {
    0: [
        {'key': 'c1', 'title': '标签 ID', 'bold': True, 'color': '#6E6E73'},
        {'key': 'c2', 'title': '主触发名称'},
        {'key': 'c3', 'title': '挂载数', 'align': 'center', 'bold': True},
        {'key': 'c4', 'title': '关联建筑', 'align': 'center'},
    ],
    1: [
        {'key': 'c1', 'title': '标签 ID', 'bold': True, 'color': '#6E6E73'},
        {'key': 'c2', 'title': '关联触发名称'},
        {'key': 'c3', 'title': '原因', 'align': 'center'},
        {'key': 'c4', 'title': '持久性', 'align': 'center'},
    ],
    2: [
        {'key': 'c1', 'title': '建筑型号', 'bold': True},
        {'key': 'c2', 'title': '坐标 (X, Y)'},
        {'key': 'c3', 'title': '生命值', 'align': 'right'},
        {'key': 'c4', 'title': '状态', 'align': 'center'},
    ],
}


class AttachPage(SplitPage):
    def __init__(self, host):
        super().__init__(host, 'Tag / CellTag 挂载关系', '挂接与标签', 'attach', inspector_width=370)
        self._tab = 0
        self.seg = SegmentedControl(['挂接总览', '孤儿标签', '可挂接建筑'])
        self.seg.currentChanged.connect(self._on_seg)
        self.search = SearchField('搜索标签、触发或建筑名…', width=240)
        self.search.textChanged.connect(self._on_search)
        self.bar_lay.addWidget(self.seg)
        self.bar_lay.addWidget(self.search)
        self.bar_lay.addStretch(1)
        self._cache = {0: [], 1: [], 2: []}
        self._orphan_loaded = False
        self._gen = 0
        self._orphan_worker = None
        self._loaded_path = None

        self.attach_table(COLS[0], row_height=42)

    def _on_seg(self, idx):
        self._tab = idx
        self.model.columns = COLS[idx]
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS[idx]) - 1)
        if idx == 1 and not self._orphan_loaded:
            self.start_orphan_load()
            return
        self._apply_rows()

    def _on_search(self, text):
        t = (text or '').strip().lower()
        self._accept_pred = None if not t else (
            lambda r: any(t in str(r[k]).lower() for k in ('c1', 'c2', 'c3', 'c4')))
        self.proxy.refresh()

    def _apply_rows(self):
        rows = self._cache.get(self._tab, [])
        self.set_rows(rows, auto_select=bool(rows))
        if not rows:
            self.insp.show_empty('当前分类下没有记录', 'attach')

    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        c0, c1, c2 = [], [], []
        try:
            for x in (d.attach_overview() or []):
                blds = x.get('buildings') or []
                tid = x.get('trigger_id') or ''
                c0.append({
                    'c1': x.get('tagid') or '—',
                    'c2': x.get('trigger_name') or tid or '(无主触发)',
                    'c3': x.get('count', 0),
                    'c4': len(blds),
                    '_kind': 0, '_raw': x, '_tid': tid,
                })
        except Exception as e:
            self.host.set_status('读取挂接总览部分失败：' + str(e))
        cur_path = self.host.session.path
        if self._loaded_path != cur_path:
            self._loaded_path = cur_path
            self._orphan_loaded = False
            self._gen += 1
        try:
            for x in (d.attach_free_buildings() or []):
                c2.append({
                    'c1': x.get('type') or '?',
                    'c2': '({}, {})'.format(x.get('x'), x.get('y')),
                    'c3': x.get('hp', '—'), 'c4': '未挂标签',
                    '_kind': 2, '_raw': x, '_tid': '',
                })
        except Exception as e:
            self.host.set_status('读取可挂接建筑部分失败：' + str(e))

        c1_keep = self._cache.get(1, []) if self._orphan_loaded else []
        self._cache = {0: c0, 1: c1_keep, 2: c2}
        n1_txt = str(len(c1_keep)) if self._orphan_loaded else '…'
        self.seg.set_items(['挂接 {}'.format(len(c0)), '孤儿 ' + n1_txt, '自由建筑 {}'.format(len(c2))])
        self.model.columns = COLS[self._tab]
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS[self._tab]) - 1)
        if self._tab == 1 and not self._orphan_loaded:
            self.start_orphan_load()
        else:
            self._apply_rows()
        self.sub_lay_set(len(c0), len(c1_keep) if self._orphan_loaded else '统计中…', len(c2))

    def sub_lay_set(self, n0, n1, n2):
        self.sub_lbl.setText('挂接记录 {} 条（同触发挂多处建筑按挂接点分行）· 孤儿标签 {} · 自由建筑 {} 栋'.format(n0, n1, n2))

    def start_orphan_load(self):
        if self._orphan_worker is not None and self._orphan_worker.isRunning():
            return
        self.model.set_rows([])
        self.insp.show_empty('正在后台统计孤儿标签（大档约 15 秒），\n期间可正常浏览其它页面…', 'attach')
        self.host.set_status('后台正在统计孤儿标签…')
        self._gen += 1
        w = OrphanWorker(self.host.session.doc, self._gen, self)
        self._orphan_worker = w
        w.done.connect(self._on_orphans_done)
        w.start()

    def _on_orphans_done(self, gen, items):
        if gen != self._gen or self.host.session.doc is not self._orphan_worker.doc:
            return
        c1 = []
        for x in items:
            rsn = str(x.get('reason') or '')
            c1.append({
                'c1': x.get('tagid') or '—',
                'c2': x.get('trigger_name') or x.get('trigger_id') or '(无主)',
                'c3': rsn[:10], 'c4': str(x.get('persist', '—')),
                '_kind': 1, '_raw': x, '_tid': x.get('trigger_id') or '',
            })
        self._cache[1] = c1
        self._orphan_loaded = True
        n0 = len(self._cache[0])
        self.seg.set_items(['挂接 {}'.format(n0), '孤儿 {}'.format(len(c1)), '自由建筑 {}'.format(len(self._cache[2]))])
        self.sub_lay_set(n0, len(c1), len(self._cache[2]))
        self.host.set_status('孤儿标签统计完成：{} 个'.format(len(c1)))
        if self._tab == 1:
            self._apply_rows()

    def _render_detail(self, r):
        kind = r['_kind']
        raw = r['_raw']
        tid = r['_tid']
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        if kind == 0:
            self.detail_header(lay, '挂接记录', '标签 ' + (r['c1']),
                               BadgeLabel('挂载计数 ' + str(raw.get('count')), T.ACCENT_SOFT_TEXT, T.ACCENT_SOFT))
            pairs = [('主触发', raw.get('trigger_name') or '—'),
                     ('主触发 ID', tid or '—'),
                     ('标签 ID', r['c1'])]
            lay.addWidget(self.make_kv_box(pairs))
            blds = raw.get('buildings') or []
            b, bl = self.make_card_box('关联建筑（共 {} 栋）'.format(len(blds)))
            te = QPlainTextEdit()
            te.setReadOnly(True)
            te.setFixedHeight(190)
            te.setStyleSheet('background: #FFFFFF; border: 1px solid #EAEAEF; border-radius: 6px;'
                             ' font-size: 12px; color: #1D1D1F;')
            if blds:
                lines = ['{}  ·  ({}, {})'.format(it.get('type', '?'), it.get('cx'), it.get('cy')) for it in blds]
                te.setPlainText('\n'.join(lines))
            else:
                te.setPlainText('（暂无关联建筑记录）')
            bl.addWidget(te)
            lay.addWidget(b)
        elif kind == 1:
            self.detail_header(lay, '孤儿标签（无 CellTag 挂载点）', '标签 ' + (r['c1']),
                               BadgeLabel(r['c3'] or '原因未知', T.ORANGE_TEXT, T.ORANGE_BG))
            lay.addWidget(self.make_kv_box([
                ('关联触发', raw.get('trigger_name') or '—'),
                ('触发 ID', tid or '—'),
                ('持久性 Persistence', str(raw.get('persist'))),
                ('已触发标记', '是' if raw.get('executed') else '否'),
                ('原因说明', str(raw.get('reason') or '—')),
            ]))
            note = QLabel('说明：孤儿标签多为执行后自动解挂或未挂载到地图对象。\n若该触发需要重新触发，可先清除它的「已触发」标记。')
            note.setWordWrap(True)
            note.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC};')
            lay.addWidget(note)
            b = make_button('清除该触发的「已触发」标记', on_click=lambda: self._clear_tripped(tid))
            lay.addWidget(b)
        else:
            self.detail_header(lay, '可挂接的自由建筑', raw.get('type') or '?',
                               BadgeLabel('坐标 ({}, {})'.format(raw.get('x'), raw.get('y'))))
            lay.addWidget(self.make_kv_box([
                ('建筑型号', raw.get('type') or '?'),
                ('地图坐标', '({}, {})'.format(raw.get('x'), raw.get('y'))),
                ('当前生命值', str(raw.get('hp'))),
                ('是否已挂标签', '否（自由建筑）'),
            ]))

        if tid:
            lay.addWidget(make_button('在「触发器」中打开主触发 →', primary=True,
                                      on_click=lambda: self.host.jump_to_trigger(tid)))
        lay.addStretch(1)
        self.insp.set_body(w)

    def _clear_tripped(self, tid):
        if not tid:
            QMessageBox.information(self, '无关联触发', '该标签没有对应的触发 ID，无法定位触发状态。')
            return
        try:
            self.host.session.doc.clear_trigger_tripped(tid)
        except Exception as e:
            QMessageBox.critical(self, '操作失败', str(e))
            return
        self.host.mark_dirty()
        self.host.set_status('已清除触发 {} 的已触发标记（仅内存）'.format(tid))
        QMessageBox.information(self, '已清除（内存）', '已清除触发 {} 的已触发标记。\n另存副本后生效。'.format(tid))
