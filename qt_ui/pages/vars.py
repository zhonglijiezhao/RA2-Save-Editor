# -*- coding: utf-8 -*-
"""局部变量页：变量表 + 右侧改名/改值/清除/新建检查器。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox, QMessageBox

from .. import theme as T
from ..pagekit import SplitPage, make_button
from ..widgets import SearchField, BadgeLabel


class VarsPage(SplitPage):
    def __init__(self, host):
        super().__init__(host, '触发数据面', '局部变量', 'events', inspector_width=360)
        self.search = SearchField('搜索编号或变量名…', width=250)
        self.search.textChanged.connect(self._on_search)
        self.bar_lay.addWidget(self.search)
        self.bar_lay.addStretch(1)
        b_new = make_button('新建变量…', primary=True, on_click=self._new_var)
        self.bar_lay.addWidget(b_new)

        self.attach_table([
            {'key': 'fa2', 'title': '地编编号', 'align': 'center', 'color': '#6E6E73'},
            {'key': 'name', 'title': '变量名', 'bold': True},
            {'key': 'value', 'title': '当前值', 'align': 'right'},
            {'key': 'source', 'title': '来源', 'align': 'center'},
        ], row_height=40)

    def _on_search(self, text):
        t = (text or '').strip().lower()
        self._accept_pred = None if not t else (
            lambda r: t in str(r['fa2']) or t in r['name'].lower() or t in str(r['raw_name']).lower())
        self.proxy.refresh()

    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        try:
            tbl = d.local_var_table() or []
        except Exception as e:
            tbl = []
            self.host.set_status('读取局部变量失败：' + str(e))
        rows = []
        for v in tbl:
            nm = v.get('name') or ''
            disp = nm if nm else '（未命名）'
            rows.append({
                'fa2': v.get('fa2'), 'name': disp, 'raw_name': nm,
                'value': int(v.get('value') or 0), 'source': v.get('source') or 'save',
                '_index': v.get('index'),
            })
        self.set_rows(rows, '局部变量共 {} 槽（编号与地编一一对应，地编编号从 1 起）'.format(len(rows)))
        self.insp.show_empty('选择左侧一个变量，可改名或改数值', 'events')

    def _render_detail(self, r):
        d = self.host.session.doc
        idx = r['_index']
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self.detail_header(lay, '局部变量 · 槽 #{}'.format(idx), r['raw_name'] or '（未命名变量）',
                           BadgeLabel('地编编号 ' + str(r['fa2'])))

        ebox, elay = self.make_card_box('变量内容')
        lay.addWidget(ebox)

        l1 = QLabel('变量名称（建议 ASCII，中文部分版本游戏显示为乱码）')
        l1.setWordWrap(True)
        l1.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
        ed_name = QLineEdit(r['raw_name'])
        ed_name.setPlaceholderText('例如 b1_done')
        l2 = QLabel('当前运行期数值 (32 位整数)')
        l2.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
        sp_val = QSpinBox()
        sp_val.setRange(-2147483648, 2147483647)
        sp_val.setValue(int(r['value']))
        for x in (l1, ed_name, l2, sp_val):
            elay.addWidget(x)

        st = QLabel('')
        st.setStyleSheet(f'color: {T.GREEN_TEXT}; font-size: 12px; border: none;')
        elay.addWidget(st)

        def apply_edit():
            try:
                d.set_local_var_name(idx, ed_name.text().strip())
                d.set_local_var_value(idx, int(sp_val.value()))
            except Exception as e:
                QMessageBox.critical(self, '修改变量失败', str(e))
                return
            self.host.mark_dirty()
            st.setText('已写入内存（未落盘）。')
            self.refresh_keep(idx)
            self.host.set_status('局部变量 #{} 已更新（仅内存）'.format(r['fa2']))

        elay.addWidget(make_button('保存变量修改', primary=True, on_click=apply_edit))

        b_clear = make_button('清空此变量槽…', on_click=lambda: self._clear_var(idx, r['fa2']))
        b_clear.setStyleSheet(b_clear.styleSheet() + f'QPushButton {{ color: {T.RED}; }}')
        lay.addWidget(b_clear)
        lay.addStretch(1)
        self.insp.set_body(w)

    def _clear_var(self, idx, fa2):
        if QMessageBox.question(self, '确认清空变量', '确定清空局部变量槽（地编编号 {}）的名称与数值吗？\n（仅改当前内存）'.format(fa2)) != QMessageBox.Yes:
            return
        try:
            self.host.session.doc.clear_local_var(idx)
        except Exception as e:
            QMessageBox.critical(self, '清空失败', str(e))
            return
        self.host.mark_dirty()
        self.refresh()
        self.host.set_status('已清空局部变量 {}（仅内存）'.format(fa2))

    def _new_var(self):
        d = self.host.session.doc
        if d is None:
            return
        try:
            tbl = d.local_var_table() or []
            used = {v['index'] for v in tbl if v.get('name') or v.get('value')}
            free_idx = next((i for i in range(100) if i not in used), None)
            if free_idx is None:
                QMessageBox.information(self, '变量已满', '0~99 号局部变量都已有名称或初值，请先选一个现有变量修改。')
                return
            name = 'var_{}'.format(free_idx + 1)
            d.define_local_var(free_idx, name=name, default=0)
        except Exception as e:
            QMessageBox.critical(self, '新建变量失败', str(e))
            return
        self.host.mark_dirty()
        self.refresh()
        # 选中新建的槽
        for sr in range(self.model.rowCount()):
            if self.model.rows[sr].get('_index') == free_idx:
                self.tv.selectRow(self.proxy.mapFromSource(self.model.index(sr, 0)).row())
                break
        self.host.set_status('已新建局部变量 #{}（仅内存）'.format(free_idx + 1))

    def refresh_keep(self, idx):
        self.refresh()
        for sr in range(self.model.rowCount()):
            if self.model.rows[sr].get('_index') == idx:
                pidx = self.proxy.mapFromSource(self.model.index(sr, 0))
                if pidx.isValid():
                    self.tv.selectRow(pidx.row())
                break
