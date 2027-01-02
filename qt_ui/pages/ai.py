# -*- coding: utf-8 -*-
"""AI 小队页面：
  · AiPage(host, map_only=False)：原「AI 与小队」页（作战小队 / 特遣部队 / 动作脚本，含 AI 运行期生成的对象）
  · AiPage(host, map_only=True)：「作战小队」页——只显示地图定义（玩家/作者在地编里写的，`defined=True`）
    的特遣部队、小队脚本、作战小队，不显示 AI 运行期生成的小队（§254）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox,
                              QMessageBox, QPlainTextEdit, QDialog)

from .. import theme as T
from ..pagekit import SplitPage, make_button
from ..widgets import SearchField, SegmentedControl, BadgeLabel

# kind: 'team'=作战小队, 'tf'=特遣部队, 'script'=脚本
COLS = {
    'team': [
        {'key': 'c1', 'title': '小队名称', 'bold': True},
        {'key': 'c2', 'title': '最大数', 'align': 'center'},
        {'key': 'c3', 'title': '优先级', 'align': 'center'},
        {'key': 'c4', 'title': '星级', 'align': 'center'},
    ],
    'tf': [
        {'key': 'c1', 'title': '特遣名称', 'bold': True},
        {'key': 'c2', 'title': '组成种类', 'align': 'center'},
        {'key': 'c3', 'title': '总兵力', 'align': 'center'},
        {'key': 'c4', 'title': '定义状态', 'align': 'center'},
    ],
    'script': [
        {'key': 'c1', 'title': '脚本名称', 'bold': True},
        {'key': 'c2', 'title': '步骤数', 'align': 'center'},
        {'key': 'c3', 'title': '首步动作', 'align': 'left'},
        {'key': 'c4', 'title': 'ID', 'align': 'center', 'color': '#6E6E73'},
    ],
}

KIND_LABEL = {'team': '作战小队', 'tf': '特遣部队', 'script': '动作脚本'}


def _is_map_defined(doc, item):
    """是否地图定义（地编可见），排除 AI 运行期实例化生成的那批（§254）。"""
    if 'defined' in item:
        return bool(item.get('defined'))
    try:
        return bool(doc.is_map_sid(item.get('sid')))
    except Exception:
        return str(item.get('sid') or '').startswith('0100')


class AiPage(SplitPage):
    def __init__(self, host, map_only=False):
        self._map_only = bool(map_only)
        if self._map_only:
            # 顺序按玩家口述：特遣部队 → 小队脚本 → 作战小队
            self._order = ['tf', 'script', 'team']
            eyebrow, title = 'TaskForce / ScriptType / TeamType（地图定义）', '作战小队'
        else:
            self._order = ['team', 'tf', 'script']
            eyebrow, title = 'TaskForce / TeamType / ScriptType', 'AI 与小队'
        super().__init__(host, eyebrow, title, 'ai', inspector_width=385)
        if self._map_only:
            # 改页头 28pt 大标题（page_header 里 index=1 是 PageTitle）
            for i in range(self.header_lay.count()):
                w = self.header_lay.itemAt(i).widget()
                if w is not None and w.objectName() == 'PageTitle':
                    w.setText(title)
                    break

        self._tab = 0
        self._kind = self._order[0]
        seg_labels = [('小队脚本' if k == 'script' else KIND_LABEL[k]) if self._map_only
                      else KIND_LABEL[k] for k in self._order]
        self._seg_labels = seg_labels
        self.seg = SegmentedControl(seg_labels)
        self.seg.currentChanged.connect(self._on_seg)
        self.search = SearchField('搜索名称或 ID…', width=210)
        self.search.textChanged.connect(self._on_search)
        self.bar_lay.addWidget(self.seg)
        self.bar_lay.addWidget(self.search)
        self.bar_lay.addStretch(1)
        b_ntf = make_button('＋ 新建特遣', on_click=lambda: self._new_object('tf'))
        b_nsc = make_button('＋ 新建脚本', on_click=lambda: self._new_object('script'))
        b_ntm = make_button('＋ 新建小队', primary=True, on_click=lambda: self._new_object('team'))
        self.bar_lay.addWidget(b_ntf)
        self.bar_lay.addWidget(b_nsc)
        self.bar_lay.addWidget(b_ntm)
        self._cache = {'team': [], 'tf': [], 'script': []}

        self.attach_table(COLS[self._kind], row_height=42)
        self.tv.doubleClicked.connect(self._on_double_row)
        # 名称列（第 0 列）拉伸显示完整中文名，避免被默认窄固定宽截成「动员兵15...」
        from PySide6.QtWidgets import QHeaderView
        hdr = self.tv.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.Fixed)

    def _on_seg(self, idx):
        self._tab = idx
        self._kind = self._order[idx]
        self.model.columns = COLS[self._kind]
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS[self._kind]) - 1)
        self.set_rows(self._cache[self._kind], auto_select=bool(self._cache[self._kind]))
        if not self._cache[self._kind]:
            self.insp.show_empty('当前分类暂无对象', 'ai')

    def _on_search(self, text):
        t = (text or '').strip().lower()
        self._accept_pred = None if not t else (
            lambda r: any(t in str(r[k]).lower() for k in ('c1', 'c4', 'name_raw')))
        self.proxy.refresh()

    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        map_only = self._map_only
        teams, tfs, scripts = [], [], []
        try:
            for t in (d.team_types() or []):
                if map_only and not _is_map_defined(d, t):
                    continue
                teams.append({
                    'c1': t.get('name') or '(未命名)', 'name_raw': t.get('name') or '',
                    'c2': t.get('max', 0), 'c3': t.get('priority', 0), 'c4': t.get('veteran', 0),
                    '_key': t.get('key'), '_sid': t.get('sid'),
                    '_tf_key': t.get('tf_key'), '_script_key': t.get('script_key'),
                    '_country_key': t.get('country_key'),
                })
        except Exception as e:
            self.host.set_status('读取小队列表部分失败：' + str(e))
        try:
            for t in (d.taskforces() or []):
                if map_only and not _is_map_defined(d, t):
                    continue
                us = t.get('units') or []
                tfs.append({
                    'c1': t.get('name') or '(未命名)', 'name_raw': t.get('name') or '',
                    'c2': len(us), 'c3': sum(int(u.get('count') or 0) for u in us),
                    'c4': '地图定义' if map_only else ('已定义' if t.get('defined') else 'AI生成'),
                    '_raw': t,
                })
        except Exception as e:
            self.host.set_status('读取特遣列表部分失败：' + str(e))
        try:
            for s in (d.script_types() or []):
                if map_only and not _is_map_defined(d, s):
                    continue
                es = s.get('entries') or []
                scripts.append({
                    'c1': s.get('name') or '(未命名)', 'name_raw': s.get('name') or '',
                    'c2': len(es), 'c3': (es[0].get('name') if es else '—'),
                    'c4': s.get('sid') or '—', '_raw': s,
                })
        except Exception as e:
            self.host.set_status('读取脚本列表部分失败：' + str(e))

        self._cache = {'team': teams, 'tf': tfs, 'script': scripts}
        counts = {'team': len(teams), 'tf': len(tfs), 'script': len(scripts)}
        if map_only:
            self.seg.set_items([
                '{} {}'.format(self._seg_labels[i], counts[k]) for i, k in enumerate(self._order)
            ])
            self.sub_lbl.setText(
                '玩家的特遣部队 {} 个 · 小队脚本 {} 段 · 作战小队 {} 个（仅地图定义，不含 AI 运行期小队）'.format(
                    counts['tf'], counts['script'], counts['team']))
        else:
            self.seg.set_items([
                '{} {}'.format(short, counts[k]) for short, k in zip(('小队', '特遣', '脚本'), self._order)
            ])
            self.sub_lbl.setText('作战小队 {} 个 · 特遣部队 {} 个 · 动作脚本 {} 段'.format(
                counts['team'], counts['tf'], counts['script']))

        self.model.columns = COLS[self._kind]
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(COLS[self._kind]) - 1)
        self.set_rows(self._cache[self._kind], auto_select=bool(self._cache[self._kind]))
        if not self._cache[self._kind]:
            self.insp.show_empty('当前分类暂无对象', 'ai')

    def _render_detail(self, r):
        if self._kind == 'team':
            self._render_team(r)
        elif self._kind == 'tf':
            self._render_tf(r)
        else:
            self._render_script(r)

    def _render_team(self, r):
        d = self.host.session.doc
        key = r['_key']
        try:
            det = d.team_detail(key) or {}
        except Exception as e:
            det = {}
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.detail_header(lay, '作战小队 TeamType · ' + str(r.get('_sid') or ''), r['c1'])

        # 关联三件套：本小队绑定的特遣部队 + 小队脚本（便于核对玩家的整套小队）
        link_lines = []
        try:
            tfk = r.get('_tf_key')
            if tfk:
                tf = next((x for x in (d.taskforces() or []) if x.get('key') == tfk), None)
                if tf is not None:
                    us = tf.get('units') or []
                    brief = '、'.join('{}×{}'.format(u.get('type'), u.get('count')) for u in us[:4])
                    link_lines.append('特遣部队：{}（{}）{}'.format(
                        tf.get('name') or '(未命名)', tf.get('sid') or '', ('\n  ' + brief) if brief else ''))
            sck = r.get('_script_key')
            if sck:
                sc = next((x for x in (d.script_types() or []) if x.get('key') == sck), None)
                if sc is not None:
                    link_lines.append('小队脚本：{}（{}，{} 步）'.format(
                        sc.get('name') or '(未命名)', sc.get('sid') or '', len(sc.get('entries') or [])))
        except Exception:
            pass
        if link_lines:
            lb_card, lbl_lay = self.make_card_box('绑定组成')
            for s in link_lines:
                ql = QLabel(s)
                ql.setWordWrap(True)
                ql.setStyleSheet(f'font-size: 12px; color: {T.TEXT}; border: none;')
                lbl_lay.addWidget(ql)
            lay.addWidget(lb_card)

        flags = det.get('flags') or {}
        on_flags = [k for k, v in flags.items() if v]
        b, bl = self.make_card_box('行为标志')
        if on_flags:
            tags_w = QLabel('   '.join('[' + k + ']' for k in on_flags[:16]))
            tags_w.setWordWrap(True)
            tags_w.setStyleSheet(f'font-size: 12px; color: {T.ACCENT_SOFT_TEXT}; border: none;')
            bl.addWidget(tags_w)
        else:
            n = QLabel('未开启特殊标志')
            n.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
            bl.addWidget(n)
        lay.addWidget(b)

        ebox, elay = self.make_card_box('可编辑小队参数（set_team_field 已知偏移）')
        specs = [
            ('priority', '优先级 Priority', 0, 20, int(det.get('priority', r['c3']) or 0)),
            ('max', '最大同时存在数 Max', 0, 200, int(det.get('max', r['c2']) or 0)),
            ('veteran', '老练星级 Veteran (0~3)', 0, 3, int(det.get('veteran', r['c4']) or 0)),
            ('waypoint', '集结路径点 (-1=无)', -1, 700, int(det.get('waypoint', -1))),
            ('transport_waypoint', '运输起始路径点 (-1=无)', -1, 700, int(det.get('transport_waypoint', -1))),
        ]
        spins = {}
        for fk, label, lo, hi, val in specs:
            hl = QHBoxLayout()
            lb = QLabel(label)
            lb.setStyleSheet('border: none; font-size: 12px;')
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(val)
            sp.setFixedWidth(100)
            hl.addWidget(lb)
            hl.addStretch(1)
            hl.addWidget(sp)
            elay.addLayout(hl)
            spins[fk] = sp
        lay.addWidget(ebox)

        st = QLabel('')
        st.setStyleSheet(f'font-size: 12px; color: {T.GREEN_TEXT};')

        def apply_team():
            try:
                for fk, sp in spins.items():
                    d.set_team_field(key, fk, int(sp.value()))
            except Exception as e:
                QMessageBox.critical(self, '修改小队失败', str(e))
                return
            self.host.mark_dirty()
            self.refresh_keep_key(key)
            self.host.set_status('小队「{}」参数已写入内存（未落盘）'.format(r['c1']))

        lay.addWidget(make_button('应用小队参数修改', primary=True, on_click=apply_team))
        lay.addWidget(st)
        lay.addStretch(1)
        self.insp.set_body(w)

    def refresh_keep_key(self, key):
        self.refresh()
        for sr in range(self.model.rowCount()):
            if self.model.rows[sr].get('_key') == key:
                pidx = self.proxy.mapFromSource(self.model.index(sr, 0))
                if pidx.isValid():
                    self.tv.selectRow(pidx.row())
                break

    # ------------------------------------------------------------------
    # 双击编辑 / 新建 三大件（2027-01-02）
    def _after_ai_write(self):
        d = self.host.session.doc
        if d is not None:
            d._teamtypes = None
        if hasattr(self.host.session, '_obj_cache_stale'):
            self.host.session._obj_cache_stale = True
        self.host.mark_dirty()

    def _select_in_current_tab(self, key=None, sid=None):
        self.refresh()
        for sr in range(self.model.rowCount()):
            r = self.model.rows[sr]
            hit = (key is not None and r.get('_key') == key) or (
                sid is not None and (
                    str(r.get('_sid') or '') == str(sid)
                    or (r.get('_raw') or {}).get('sid') == str(sid)))
            if hit:
                pidx = self.proxy.mapFromSource(self.model.index(sr, 0))
                if pidx.isValid():
                    self.tv.selectRow(pidx.row())
                    self.tv.scrollTo(pidx)
                break

    def _switch_kind_tab(self, kind):
        if kind in self._order:
            i = self._order.index(kind)
            self.seg.set_current(i)

    def _new_object(self, kind):
        from ..dialogs_ai import TfEditDialog, ScriptEditDialog, TeamEditDialog
        d = self.host.session.doc
        if d is None:
            return
        try:
            if kind == 'tf':
                dlg = TfEditDialog(d, sid=None, parent=self)
            elif kind == 'script':
                dlg = ScriptEditDialog(d, sid=None, parent=self)
            else:
                dlg = TeamEditDialog(d, key=None, parent=self)
        except Exception as e:
            QMessageBox.critical(self, '打开新建窗口失败', str(e), parent=self)
            return
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._after_ai_write()
            self._switch_kind_tab(kind)
            if kind == 'team':
                self._select_in_current_tab(key=dlg.result_key)
                nm = getattr(dlg, 'result_key', '')
            else:
                self._select_in_current_tab(sid=dlg.result_sid)
                nm = getattr(dlg, 'result_sid', '')
            label = {'tf': '特遣部队', 'script': '小队脚本', 'team': '作战小队'}[kind]
            self.host.set_status('✅ 已新建{} {}（仅内存，另存副本后生效）'.format(label, nm))

    def _on_double_row(self, idx):
        # ★doubleClicked 信号传来的是 proxy 索引，必须用 mapToSource（不是 mapFromSource）！
        src = self.proxy.mapToSource(idx)
        if not src.isValid():
            return
        r = self.model.row_dict(src.row())
        if not r:
            return
        self._open_edit_row(r)

    def _open_edit_row(self, r):
        from ..dialogs_ai import TfEditDialog, ScriptEditDialog, TeamEditDialog
        d = self.host.session.doc
        if d is None:
            return
        kind = self._kind
        try:
            if kind == 'tf':
                sid = (r.get('_raw') or {}).get('sid')
                dlg = TfEditDialog(d, sid=sid, parent=self)
            elif kind == 'script':
                sid = (r.get('_raw') or {}).get('sid')
                dlg = ScriptEditDialog(d, sid=sid, parent=self)
            else:
                key = r.get('_key')
                dlg = TeamEditDialog(d, key=key, parent=self)
        except Exception as e:
            QMessageBox.critical(self, '打开编辑窗口失败', str(e), parent=self)
            return
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._after_ai_write()
            if kind == 'team':
                self._select_in_current_tab(key=r.get('_key'))
                nm = r.get('c1')
            else:
                self._select_in_current_tab(sid=(r.get('_raw') or {}).get('sid'))
                nm = r.get('c1')
            self.host.set_status('✅ 已修改「{}」（仅内存，另存副本后生效）'.format(nm))

    def _render_tf(self, r):
        raw = r['_raw']
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.detail_header(lay, '特遣部队 TaskForce · ' + str(raw.get('sid') or ''), r['c1'],
                           BadgeLabel('共 ' + str(r['c3']) + ' 个单位'))
        b, bl = self.make_card_box('编成组成')
        for u in (raw.get('units') or []):
            hl = QLabel('{}   × {}'.format(u.get('type'), u.get('count')))
            hl.setStyleSheet(f'font-size: 13px; font-weight: 600; border: none;')
            bl.addWidget(hl)
        if not (raw.get('units')):
            e = QLabel('空特遣')
            e.setStyleSheet(f'font-size: 12px; color: {T.TEXT_SEC}; border: none;')
            bl.addWidget(e)
        lay.addWidget(b)
        lay.addStretch(1)
        self.insp.set_body(w)

    def _render_script(self, r):
        raw = r['_raw']
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.detail_header(lay, '动作脚本 ScriptType · ' + str(raw.get('sid') or ''), r['c1'],
                           BadgeLabel('{} 步'.format(r['c2'])))
        b, bl = self.make_card_box('动作执行序列')
        te = QPlainTextEdit()
        te.setReadOnly(True)
        te.setFixedHeight(320)
        te.setStyleSheet('background: #FFFFFF; border: 1px solid #EAEAEF; border-radius: 6px;'
                         ' font-size: 12px; color: #1D1D1F;')
        lines = ['#{:<2d}  {}   [参数 {}]'.format(i + 1, e.get('name') or e.get('action'), e.get('arg'))
                 for i, e in enumerate(raw.get('entries') or [])]
        te.setPlainText('\n'.join(lines) if lines else '（空脚本）')
        bl.addWidget(te)
        lay.addWidget(b)
        lay.addStretch(1)
        self.insp.set_body(w)
