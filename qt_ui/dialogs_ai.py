# -*- coding: utf-8 -*-
"""作战小队 / 特遣部队 / 小队脚本（动作脚本）的新建与编辑对话框（Qt 版）。

交互与字段**照抄原版 tkinter**（ui/page_ai.py 的 _dlg_tf / _dlg_script / _dlg_team，§258/§264），
外观换成 Qt 卡片风格；底层写入沿用 core 已验证接口（全部只写内存，另存副本后落盘）：
  · 特遣：ai_objects.set_taskforce_units / set_ai_name；新建 doc.clone_taskforce
  · 脚本：ai_objects.set_script_entries / set_ai_name；新建 doc.clone_script
  · 小队：doc.set_team_field（含 12 个已定案 flag、关联标签、心控结果、运输机起始）；新建 doc.clone_team
"""
import sys
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
                              QGroupBox, QLabel, QLineEdit, QComboBox, QSpinBox, QPushButton,
                              QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView,
                              QAbstractItemView, QCheckBox, QPlainTextEdit, QScrollArea,
                              QWidget)

_CORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core')
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)

import ai_objects as aio  # noqa: E402
import fa2_tables as ft   # noqa: E402

from . import theme as T


# 照抄原版 TEAM_FLAG_UI（地编里带 * 的 12 个；§260/§261/§263 后 3 个偏移也已定案，全部可用）
TEAM_FLAG_UI = (
    ('Loadable', '可装载*'),
    ('Full', '预装载小队*'),
    ('Droppod', '运输机空投*'),
    ('Aggressive', '侵略部队*'),
    ('Autocreate', '自动建造*'),
    ('Reinforce', '增援部队*'),
    ('AvoidThreats', '躲避威胁*'),
    ('LooseRecruit', '忽视分组*'),
    ('Whiner', '忽视阻拦*'),
    ('AreTeamMembersRecruitable', '小队成员可被重组*'),
    ('IsBaseDefense', '用于基地防御*'),
    ('OnlyTargetHouseEnemy', '仅攻击敌方或敌对*'),
)
TEAM_MC_CHOICES = [(v, '%d - %s' % (v, t)) for v, t in aio.TEAM_MC_CHOICES]


class PopupCombo(QComboBox):
    """不可编辑下拉框：单击框体**任意位置**立即弹出完整列表（再点一次收起），绝不退化。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(30)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self.view().isVisible():
                self.hidePopup()
            else:
                self.showPopup()
            e.accept()
            return
        super().mousePressEvent(e)


def _style_dialog(dlg):
    dlg.setStyleSheet(f"""
        QDialog {{ background: {T.BG}; }}
        QLabel {{ color: {T.TEXT}; font-size: 13px; background: transparent; }}
        QLabel#Hint {{ color: {T.TEXT_SEC}; font-size: 12px; }}
        QLabel#Note {{ color: {T.ACCENT_SOFT_TEXT}; font-size: 12px; }}
        QLineEdit, QComboBox, QSpinBox {{
            background: #FFFFFF; border: 1px solid #D2D2D7; border-radius: 6px;
            padding: 4px 8px; font-size: 13px;
        }}
        QGroupBox {{
            background: {T.SURFACE}; border: 1px solid {T.BORDER}; border-radius: 8px;
            margin-top: 10px; padding-top: 10px; font-size: 13px; font-weight: 600;
        }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
        QPlainTextEdit {{
            background: #FFFFFF; border: 1px solid #E3E3E8; border-radius: 6px; font-size: 12px;
        }}
    """)


def _finish_buttons(dlg, ok_text, save_fn):
    row = QHBoxLayout()
    row.addStretch(1)
    b_cancel = QPushButton('取消')
    b_cancel.setFixedWidth(96)
    b_cancel.setMinimumHeight(30)
    b_cancel.clicked.connect(dlg.reject)
    b_ok = QPushButton(ok_text)
    b_ok.setObjectName('PrimaryButton')
    b_ok.setFixedWidth(110)
    b_ok.setMinimumHeight(30)
    b_ok.clicked.connect(save_fn)
    row.addWidget(b_cancel)
    row.addSpacing(10)
    row.addWidget(b_ok)
    return row


def _unique_name(doc, base):
    names = {t.get('name') for t in (doc.team_types() or [])}
    names |= {t.get('name') for t in (doc.taskforces() or [])}
    names |= {s.get('name') for s in (doc.script_types() or [])}
    if base not in names:
        return base
    n = 2
    while '{}_{}'.format(base, n) in names:
        n += 1
    return '{}_{}'.format(base, n)


def _mk_table(headers, widths, stretch_col):
    tv = QTableWidget(0, len(headers))
    tv.setHorizontalHeaderLabels(headers)
    for i, w in enumerate(widths):
        tv.horizontalHeader().setSectionResizeMode(i, QHeaderView.Fixed)
        tv.setColumnWidth(i, w)
    tv.horizontalHeader().setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    tv.verticalHeader().setVisible(False)
    tv.verticalHeader().setDefaultSectionSize(30)
    tv.setSelectionBehavior(QAbstractItemView.SelectRows)
    tv.setSelectionMode(QAbstractItemView.SingleSelection)
    tv.setEditTriggers(QAbstractItemView.NoEditTriggers)
    tv.setShowGrid(False)
    return tv


# ======================================================================
# 1) 特遣部队（仿原版 _dlg_tf：名称 + 编成表格 + 数目 / 类型下拉 / 添加 / 删除）
# ======================================================================
class TfEditDialog(QDialog):
    def __init__(self, doc, sid=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.sid = sid
        self.is_edit = sid is not None
        self.result_sid = sid
        self._units = []   # [(type_id, cnt)]
        init_name = ''
        if self.is_edit:
            tf = next((x for x in (doc.taskforces() or []) if str(x.get('sid')) == str(sid)), None)
            if tf is None:
                raise RuntimeError('找不到特遣部队 {}'.format(sid))
            init_name = tf.get('name') or ''
            self._units = [(str(u.get('type') or ''), int(u.get('count') or 0))
                           for u in (tf.get('units') or []) if u.get('type')]

        self.setWindowTitle('编辑特遣部队 %s' % sid if self.is_edit else '特遣部队（新建）')
        self.setModal(True)
        self.resize(640, 520)
        _style_dialog(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        # 顶部：名称
        top = QHBoxLayout()
        top.addWidget(QLabel('名称'))
        self.ed_name = QLineEdit(self._init_name_disp(init_name, doc) if self.is_edit else _unique_name(doc, '新特遣部队'))
        self.ed_name.setMinimumHeight(30)
        top.addWidget(self.ed_name, 1)
        tip = QLabel('分组 -1（与地编一致）')
        tip.setObjectName('Hint')
        top.addWidget(tip)
        root.addLayout(top)

        # 中部：已添加的编成表格
        self.table = _mk_table(['#', '数目', '类型'], [44, 80, 200], stretch_col=2)
        self.table.itemSelectionChanged.connect(self._on_row_sel)
        root.addWidget(self.table, 1)

        # 下部：数目 + 类型下拉（单击弹单位列表） + 添加 / 修改选中 / 删除
        row = QHBoxLayout()
        row.addWidget(QLabel('数目'))
        self.sp_cnt = QSpinBox()
        self.sp_cnt.setRange(1, 999)
        self.sp_cnt.setValue(1)
        self.sp_cnt.setFixedWidth(80)
        self.sp_cnt.setMinimumHeight(30)
        row.addWidget(self.sp_cnt)
        row.addSpacing(8)
        row.addWidget(QLabel('类型'))
        self.cb_type = PopupCombo()
        self._type_cn = {}
        try:
            gt = None
            import game_ini
            gt = game_ini.get_types(game_dir=None, save_dir=None)
            self._type_cn = gt
        except Exception:
            self._type_cn = None
        for tid in (doc.unit_type_index() or {}).keys():
            cn = ''
            if self._type_cn is not None and hasattr(self._type_cn, 'label_cn'):
                try:
                    cn = (self._type_cn.label_cn(tid) or '').strip()
                except Exception:
                    cn = ''
            label = ('{}（{}）'.format(tid, cn) if cn and cn.upper() != tid.upper() else tid)
            self.cb_type.addItem(label, str(tid))
        self.cb_type.setMinimumWidth(250)
        row.addWidget(self.cb_type)
        b_add = QPushButton('添加')
        b_add.clicked.connect(self._add)
        b_mod = QPushButton('修改选中')
        b_mod.clicked.connect(self._mod)
        b_rm = QPushButton('删除')
        b_rm.clicked.connect(self._rm)
        for b in (b_add, b_mod, b_rm):
            b.setMinimumHeight(30)
            row.addWidget(b)
        root.addLayout(row)

        hint = QLabel('提示：点「类型」下拉框任意位置直接弹出单位列表；同型号点「添加」会合并数量（最多 6 种）。')
        hint.setObjectName('Hint')
        root.addWidget(hint)
        root.addLayout(_finish_buttons(self, '确定', self._save))
        self._refill()

    def _init_name_disp(self, n, doc):
        return n or '特遣部队'

    def _cur_type_id(self):
        d = self.cb_type.currentData()
        return str(d) if d else self.cb_type.currentText().split('（')[0].strip().upper()

    def _refill(self, sel=None):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for i, (t, cnt) in enumerate(self._units):
            r = self.table.rowCount()
            self.table.insertRow(r)
            # 找类型显示文字
            label = t
            ci = self.cb_type.findData(t)
            if ci >= 0:
                label = self.cb_type.itemText(ci)
            vals = (str(i + 1), str(cnt), label)
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 1):
                    it.setTextAlignment(Qt.AlignCenter if c == 0 else Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        if sel is not None and 0 <= sel < len(self._units):
            self.table.selectRow(sel)
        elif self.table.rowCount():
            self.table.selectRow(0)
        self._on_row_sel()

    def _on_row_sel(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._units):
            t, cnt = self._units[r]
            self.sp_cnt.setValue(max(1, cnt))
            ci = self.cb_type.findData(t)
            if ci >= 0:
                self.cb_type.setCurrentIndex(ci)

    def _add(self):
        n = int(self.sp_cnt.value())
        t = self._cur_type_id()
        if not t or n <= 0:
            return
        if len(self._units) >= 6 and not any(u[0] == t for u in self._units):
            QMessageBox.warning(self, '特遣部队', '最多 6 种单位（结构如此）', parent=self)
            return
        for u in self._units:
            if u[0] == t:
                self._units[self._units.index(u)] = (t, u[1] + n)
                break
        else:
            self._units.append((t, n))
        self._refill(len(self._units) - 1)

    def _mod(self):
        r = self.table.currentRow()
        if r < 0 or not (0 <= r < len(self._units)):
            QMessageBox.information(self, '先选一行', '请先在上方列表选中要修改的那一种单位。', parent=self)
            return
        t, n = self._cur_type_id(), int(self.sp_cnt.value())
        if not t or n <= 0:
            return
        self._units[r] = (t, n)
        self._refill(r)

    def _rm(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._units):
            self._units.pop(r)
            self._refill(min(r, len(self._units) - 1))

    def _save(self):
        if not self._units:
            QMessageBox.warning(self, '特遣部队', '至少要有一个单位（在下方选好数目和类型后点「添加」）', parent=self)
            return
        name = self.ed_name.text().strip() or '新特遣部队'
        units = [(str(t), int(n)) for t, n in self._units]
        try:
            if self.is_edit:
                aio.set_taskforce_units(self.doc, str(self.sid), units)
                aio.set_ai_name(self.doc, 'taskforce', str(self.sid), name[:47])
            else:
                r = self.doc.clone_taskforce(units, name=name[:47])
                self.result_sid = r['sid']
                self.doc._invalidate_if_shifted()
        except Exception as e:
            QMessageBox.critical(self, '保存特遣部队失败', str(e), parent=self)
            return
        self.accept()


# ======================================================================
# 2) 小队脚本（仿原版 _dlg_script：步骤表 + 行为描述 + 行为类型下拉 + 参数 + 6 按钮）
# ======================================================================
class ScriptEditDialog(QDialog):
    def __init__(self, doc, sid=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.sid = sid
        self.is_edit = sid is not None
        self.result_sid = sid
        self._entries = []
        init_name = ''
        if self.is_edit:
            sc = next((x for x in (doc.script_types() or []) if str(x.get('sid')) == str(sid)), None)
            if sc is None:
                raise RuntimeError('找不到动作脚本 {}'.format(sid))
            init_name = sc.get('name') or ''
            self._entries = [[int(e['action']), int(e['arg'] or 0)]
                             for e in (sc.get('entries') or [])]
        try:
            import script_actions as sa
            self._sa = sa
        except Exception:
            self._sa = None

        self.setWindowTitle('编辑动作脚本 %s' % sid if self.is_edit else '动作脚本（新建）')
        self.setModal(True)
        self.resize(900, 600)
        _style_dialog(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel('名称'))
        self.ed_name = QLineEdit(init_name or _unique_name(doc, '新脚本'))
        self.ed_name.setMinimumHeight(30)
        top.addWidget(self.ed_name, 1)
        tip = QLabel('（空脚本 = 小队原地待命）')
        tip.setObjectName('Hint')
        top.addWidget(tip)
        root.addLayout(top)

        body = QHBoxLayout()
        self.table = _mk_table(['行', '动作（地编名称）', '参数'], [48, 360, 90], stretch_col=1)
        self.table.itemSelectionChanged.connect(self._on_sel)
        body.addWidget(self.table, 1)

        gb = QGroupBox('行为描述')
        gl = QVBoxLayout(gb)
        self.txt_desc = QPlainTextEdit()
        self.txt_desc.setReadOnly(True)
        gl.addWidget(self.txt_desc)
        gb.setMinimumWidth(250)
        body.addWidget(gb)
        root.addLayout(body, 1)

        cl = QHBoxLayout()
        cl.addWidget(QLabel('行为类型'))
        self.cb_act = PopupCombo()
        for a in sorted(ft.SCRIPT_ACTIONS.keys()):
            self.cb_act.addItem('%d - %s' % (a, ft.script_action_name(a)), int(a))
        # 原版默认选第 5 个（警戒）
        if self.cb_act.count() > 5:
            self.cb_act.setCurrentIndex(5)
        self.cb_act.setMinimumWidth(280)
        cl.addWidget(self.cb_act, 1)
        cl.addSpacing(8)
        cl.addWidget(QLabel('参数/路径点'))
        self.sp_arg = QSpinBox()
        self.sp_arg.setRange(-2147483648, 2147483647)
        self.sp_arg.setValue(0)
        self.sp_arg.setMinimumWidth(120)
        self.sp_arg.setMinimumHeight(30)
        cl.addWidget(self.sp_arg)
        self.lbl_ptype = QLabel('')
        self.lbl_ptype.setObjectName('Hint')
        cl.addWidget(self.lbl_ptype, 1)
        self.cb_act.currentIndexChanged.connect(self._upd_ptype_lbl)
        root.addLayout(cl)
        self._upd_ptype_lbl()

        ops = QHBoxLayout()
        for text, fn in (('添加', self._add), ('修改选中', self._mod), ('复制', self._dup),
                         ('删除', self._rm), ('上移', lambda: self._mv(-1)), ('下移', lambda: self._mv(1))):
            b = QPushButton(text)
            b.setMinimumHeight(30)
            b.clicked.connect(fn)
            ops.addWidget(b)
        ops.addStretch(1)
        root.addLayout(ops)
        root.addLayout(_finish_buttons(self, '确定', self._save))
        self._refill(0)

    def _upd_ptype_lbl(self, *_):
        a = int(self.cb_act.currentData() or 5)
        pt = ft.script_action_ptype(a)
        pname = ft.SCRIPT_PARAM_TYPES.get(pt, '整数')
        self.lbl_ptype.setText('参数类型：{}'.format(pname))

    def _refill(self, sel=None):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for i, (a, g) in enumerate(self._entries):
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, v in enumerate((str(i + 1), ft.script_action_name(a), str(g))):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, int(a))
                if c != 1:
                    it.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        if self.table.rowCount():
            pick = sel if (sel is not None and 0 <= sel < self.table.rowCount()) else 0
            self.table.selectRow(pick)
        self._on_sel()

    def _on_sel(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._entries):
            a, g = self._entries[r]
            self.sp_arg.blockSignals(True)
            self.sp_arg.setValue(int(g) if -2147483648 <= int(g) <= 2147483647 else 0)
            self.sp_arg.blockSignals(False)
            txt = ''
            if self._sa is not None:
                try:
                    txt = self._sa.action_desc(a) or ''
                except Exception:
                    txt = ''
            if not txt:
                pt = ft.script_action_ptype(a)
                txt = '「{}」\n\n参数类型：{}（ptype={}）\n\n（地编没有这条的更多说明）'.format(
                    ft.script_action_name(a), ft.SCRIPT_PARAM_TYPES.get(pt, '整数'), pt)
            self.txt_desc.setPlainText(txt)

    def _cur_a(self):
        return int(self.cb_act.currentData() or 0)

    def _add(self):
        if len(self._entries) >= 50:
            QMessageBox.warning(self, '动作脚本', '最多 50 条（结构如此）', parent=self)
            return
        self._entries.append([self._cur_a(), int(self.sp_arg.value())])
        self._refill(len(self._entries) - 1)

    def _mod(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._entries):
            self._entries[r] = [self._cur_a(), int(self.sp_arg.value())]
            self._refill(r)

    def _dup(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._entries):
            if len(self._entries) >= 50:
                QMessageBox.warning(self, '动作脚本', '最多 50 条（结构如此）', parent=self)
                return
            self._entries.insert(r + 1, list(self._entries[r]))
            self._refill(r + 1)

    def _rm(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._entries):
            self._entries.pop(r)
            self._refill(min(r, len(self._entries) - 1))

    def _mv(self, d):
        r = self.table.currentRow()
        j = r + d
        if 0 <= r < len(self._entries) and 0 <= j < len(self._entries):
            self._entries[r], self._entries[j] = self._entries[j], self._entries[r]
            self._refill(j)

    def _save(self):
        if not self._entries and not self.is_edit:
            QMessageBox.warning(self, '动作脚本', '至少加一条动作（要“原地待命”就别建脚本）', parent=self)
            return
        name = self.ed_name.text().strip() or '新脚本'
        entries = [(int(a), int(g)) for a, g in self._entries]
        try:
            if self.is_edit:
                aio.set_script_entries(self.doc, str(self.sid), entries)
                aio.set_ai_name(self.doc, 'script', str(self.sid), name[:47])
            else:
                r = self.doc.clone_script(entries, name=name[:47])
                self.result_sid = r['sid']
                self.doc._invalidate_if_shifted()
        except Exception as e:
            QMessageBox.critical(self, '保存动作脚本失败', str(e), parent=self)
            return
        self.accept()


# ======================================================================
# 3) 作战小队（照抄原版 _dlg_team / 玩家图 1 全字段：关联标签、心控结果、12 标志等）
# ======================================================================
class TeamEditDialog(QDialog):
    def __init__(self, doc, key=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.key = key
        self.is_edit = key is not None
        self.result_key = key

        self.setWindowTitle('作战小队（编辑）' if self.is_edit else '作战小队（新建）')
        self.setModal(True)
        self.resize(760, 780)
        _style_dialog(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QScrollArea.NoFrame)
        sa.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        body = QWidget()
        sa.setWidget(body)
        outer.addWidget(sa, 1)
        root = QVBoxLayout(body)
        root.setContentsMargins(20, 16, 20, 12)
        root.setSpacing(10)

        # 顶部说明 + 查找引用
        topl = QHBoxLayout()
        tip0 = QLabel('作战小队连接到特遣部队和动作脚本，并可被触发调用。（带 * 的标志是地编里真正生效的那些）')
        tip0.setObjectName('Hint')
        tip0.setWordWrap(True)
        topl.addWidget(tip0, 1)
        self.b_refs = QPushButton('查找引用')
        self.b_refs.setEnabled(self.is_edit)
        self.b_refs.clicked.connect(self._show_refs)
        topl.addWidget(self.b_refs)
        root.addLayout(topl)

        det = {}
        rec = {}
        if self.is_edit:
            rec = next((t for t in (doc.team_types() or []) if t.get('key') == key), None) or {}
            det = doc.team_detail(key) or {}

        form = QFormLayout()
        form.setSpacing(8)
        init_name = (rec.get('name') or det.get('name') or '') if self.is_edit else _unique_name(doc, '新小队1')
        self.ed_name = QLineEdit(init_name or _unique_name(doc, '新小队1'))
        self.ed_name.setMinimumHeight(30)
        form.addRow('名称', self.ed_name)

        self.cb_house = PopupCombo()
        for h in (doc.houses() or []):
            self.cb_house.addItem('{}'.format(h.get('cn') or h.get('short')), int(h['key']))
        init_hk = det.get('house')
        if init_hk is None:
            pl = next((h for h in (doc.houses() or []) if h.get('is_player')), (doc.houses() or [{}])[0])
            init_hk = pl.get('key') if pl else None
        hi = self.cb_house.findData(int(init_hk)) if init_hk else -1
        self.cb_house.setCurrentIndex(hi if hi >= 0 else 0)
        form.addRow('国家', self.cb_house)

        self.cb_tf = PopupCombo()
        tfs = [t for t in (doc.taskforces() or []) if t.get('defined', True)]
        init_tfk = det.get('taskforce', rec.get('tf_key'))
        if init_tfk and not any(t['key'] == init_tfk for t in tfs):
            extra = next((t for t in (doc.taskforces() or []) if t.get('key') == init_tfk), None)
            tfs = ([extra] if extra else []) + tfs
        for t in tfs:
            self.cb_tf.addItem('{}  {}'.format(t.get('sid'), t.get('name') or ''), int(t['key']))
        ti = self.cb_tf.findData(int(init_tfk)) if init_tfk else -1
        self.cb_tf.setCurrentIndex(ti if ti >= 0 else (0 if self.cb_tf.count() else -1))
        form.addRow('特遣部队', self.cb_tf)

        self.cb_sc = PopupCombo()
        self.cb_sc.addItem('（空脚本 · 原地待命）', 0)
        scs = [s for s in (doc.script_types() or []) if s.get('defined', True)]
        init_sck = det.get('script', rec.get('script_key') or 0) or 0
        if init_sck and not any(s['key'] == init_sck for s in scs):
            extra = next((s for s in (doc.script_types() or []) if s.get('key') == init_sck), None)
            if extra:
                self.cb_sc.addItem('{}  {}（非地图定义）'.format(extra.get('sid'), extra.get('name') or ''), int(extra['key']))
        for s in scs:
            self.cb_sc.addItem('{}  {}'.format(s.get('sid'), s.get('name') or ''), int(s['key']))
        si = self.cb_sc.findData(int(init_sck))
        self.cb_sc.setCurrentIndex(si if si >= 0 else 0)
        form.addRow('动作脚本', self.cb_sc)

        # 关联标签（对应图 1 第一项）
        self.cb_tag = PopupCombo()
        self.cb_tag.addItem('None', 0)
        tags = aio.list_tags(doc) or []
        for tg in tags:
            label = '{}  {}'.format(tg.get('id') or '', tg.get('trigger_name') or '').strip()
            self.cb_tag.addItem(label, int(tg['key']))
        init_tgk = det.get('tag') or 0
        gi = self.cb_tag.findData(int(init_tgk))
        self.cb_tag.setCurrentIndex(gi if gi >= 0 else 0)
        form.addRow('关联标签', self.cb_tag)
        root.addLayout(form)

        # 数值四行（照图 1 双列排布）
        def mk_sp(lo, hi_, v):
            sp = QSpinBox()
            sp.setRange(lo, hi_)
            sp.setValue(int(v if v is not None else 0))
            sp.setMinimumWidth(110)
            sp.setMinimumHeight(28)
            return sp

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self.cb_vet = PopupCombo()
        for v in (1, 2, 3):
            self.cb_vet.addItem(str(v), v)
        vet0 = int(det.get('veteran') or 1)
        vi = self.cb_vet.findData(vet0 if vet0 in (1, 2, 3) else 1)
        self.cb_vet.setCurrentIndex(vi if vi >= 0 else 0)
        self.sp_pri = mk_sp(0, 99, det.get('priority', 5))
        self.sp_max = mk_sp(0, 99, det.get('max', 5))
        self.sp_grp = mk_sp(-1, 99, det.get('group', -1))
        self.sp_wp = mk_sp(0, 700, det.get('waypoint', 0))
        self.sp_twp = mk_sp(-1, 700, det.get('transport_waypoint', -1))
        self.cb_mc = PopupCombo()
        for v, txt in TEAM_MC_CHOICES:
            self.cb_mc.addItem(txt, int(v))
        mi = self.cb_mc.findData(int(det.get('mind_control') or 0))
        self.cb_mc.setCurrentIndex(mi if mi >= 0 else 0)

        grid.addWidget(QLabel('星级'), 0, 0)
        grid.addWidget(self.cb_vet, 0, 1)
        grid.addWidget(QLabel('优先级'), 0, 2)
        grid.addWidget(self.sp_pri, 0, 3)
        grid.addWidget(QLabel('最大'), 1, 0)
        grid.addWidget(self.sp_max, 1, 1)
        grid.addWidget(QLabel('分组'), 1, 2)
        grid.addWidget(self.sp_grp, 1, 3)
        grid.addWidget(QLabel('小队出现于（路径点号）'), 2, 0)
        grid.addWidget(self.sp_wp, 2, 1)
        grid.addWidget(QLabel('心控结果'), 2, 2)
        grid.addWidget(self.cb_mc, 2, 3)
        grid.addWidget(QLabel('运输机起始（路径点号）'), 3, 0)
        grid.addWidget(self.sp_twp, 3, 1)
        self.lbl_twp = QLabel('（未设置）')
        self.lbl_twp.setObjectName('Hint')
        grid.addWidget(self.lbl_twp, 3, 2, 1, 2)
        root.addLayout(grid)

        def upd_twp(*_):
            v = int(self.sp_twp.value())
            if v < 0:
                self.lbl_twp.setText('（未设置）')
            else:
                try:
                    c = doc.waypoint_cell(v)
                    self.lbl_twp.setText('格 ({}, {})'.format(c[0], c[1]) if c else '')
                except Exception:
                    self.lbl_twp.setText('')
        self.sp_twp.valueChanged.connect(upd_twp)
        upd_twp()

        n1 = QLabel('★' + aio.TEAM_MC_NOTE)
        n1.setObjectName('Note')
        n1.setWordWrap(True)
        root.addWidget(n1)
        n2 = QLabel('★「运输机起始」= 空投飞机起飞的路径点，只有勾了「运输机空投*」才有意义；-1 = 未设置（地编显示 None），0 是合法路径点')
        n2.setObjectName('Note')
        n2.setWordWrap(True)
        root.addWidget(n2)

        # 小队标志 12 个复选框（4 列 × 3 行，与原版排布一致）
        gb = QGroupBox('小队标志（地编里带 * 的才有用）')
        fg = QGridLayout(gb)
        fg.setHorizontalSpacing(16)
        fg.setVerticalSpacing(8)
        self._flag_cbs = {}
        flags0 = det.get('flags') or {}
        for i, (nm, txt) in enumerate(TEAM_FLAG_UI):
            cb = QCheckBox(txt)
            cb.setChecked(bool(flags0.get(nm)))
            self._flag_cbs[nm] = cb
            fg.addWidget(cb, i % 3, i // 3)
        root.addWidget(gb)

        # 底部固定栏（在滚动区之外，永远不裁）
        foot_w = QWidget()
        fl = QVBoxLayout(foot_w)
        fl.setContentsMargins(20, 8, 20, 14)
        fl.addLayout(_finish_buttons(self, '确定', self._save))
        outer.addWidget(foot_w)

    def _show_refs(self):
        try:
            refs = self.doc.team_refs(self.key) or []
        except Exception as e:
            QMessageBox.information(self, '查找引用', str(e), parent=self)
            return
        lines = []
        for r in refs[:50]:
            lines.append('触发 {} 「{}」· 行为 {} · 路径点 {}'.format(
                r.get('trigger_id') or r.get('sid') or '', r.get('name') or '',
                r.get('action') or '', r.get('waypoint') if r.get('waypoint') is not None else '—'))
        QMessageBox.information(self, '查找引用（{} 条）'.format(len(refs)),
                                '\n'.join(lines) if lines else '没有触发通过援军/小队行为引用这支小队。', parent=self)

    def _save(self):
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, '作战小队', '请填写小队名称', parent=self)
            return
        tfk = int(self.cb_tf.currentData() or 0)
        if not tfk:
            QMessageBox.warning(self, '作战小队', '本档没有地图定义的特遣部队，请先新建一个特遣部队。', parent=self)
            return
        fields = [
            ('name', name[:16] if len(name) > 16 else name),
            ('house', int(self.cb_house.currentData() or 0)),
            ('taskforce', tfk),
            ('script', int(self.cb_sc.currentData() or 0)),
            ('tag', int(self.cb_tag.currentData() or 0)),
            ('veteran', int(self.cb_vet.currentData() or 1)),
            ('priority', int(self.sp_pri.value())),
            ('max', int(self.sp_max.value())),
            ('group', int(self.sp_grp.value())),
            ('waypoint', int(self.sp_wp.value())),
            ('transport_waypoint', int(self.sp_twp.value())),
            ('mind_control', int(self.cb_mc.currentData() or 0)),
        ]
        flag_vals = [(nm, bool(cb.isChecked())) for nm, cb in self._flag_cbs.items()]
        try:
            if self.is_edit:
                key = self.key
                for f, v in fields:
                    self.doc.set_team_field(key, f, v)
                for nm, bv in flag_vals:
                    self.doc.set_team_field(key, nm, bv)
            else:
                r = self.doc.clone_team(tfk, name=name[:16], country_key=fields[1][1] or None,
                                        veteran=fields[5][1], max_teams=fields[7][1],
                                        script_key=fields[3][1], priority=fields[6][1])
                self.result_key = r['key']
                self.doc._invalidate_if_shifted()
                key = r['key']
                for f, v in fields:
                    self.doc.set_team_field(key, f, v)
                for nm, bv in flag_vals:
                    self.doc.set_team_field(key, nm, bv)
                self.doc._teamtypes = None
        except Exception as e:
            QMessageBox.critical(self, '保存作战小队失败', str(e), parent=self)
            return
        self.accept()
