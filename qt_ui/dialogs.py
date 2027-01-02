# -*- coding: utf-8 -*-
"""Qt 触发编辑器对话框：新建触发（多事件+多行为）与现有触发的事件/行为编辑。

严格走 SaveDoc 高层接口：create_trigger_multi / add_event / set_event / remove_event /
add_action / set_action / remove_action / set_trigger_name。
参数删除传对象自键 key（与原版 TriggerEditor 一致）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                              QComboBox, QSpinBox, QTableWidget, QTableWidgetItem,
                              QPushButton, QMessageBox, QGroupBox, QHeaderView,
                              QAbstractItemView)

from . import theme as T
from .widgets import Card


def _ptype_hint(ptype):
    known = {
        0: '无需参数（填 0）',
        1: '数值参数（整数）',
        2: '所属方 / 国家序号：0美 1韩 2法 3德 4英 5利比亚 6伊拉克 7古巴 8苏俄 9尤里 12中立',
        3: '路径点编号（整数）',
        4: '路径点 / 编号参数',
        5: '单位/建筑类型（部分行为需在参数位填型号关联键）',
        9: '路径点 / 编号参数',
        10: '局部变量编号 / 数值',
        11: '局部变量编号',
        12: '关联触发（部分填参数位，部分为自键）',
        14: '触发型参数（按编号或序号输入）',
    }
    return known.get(ptype, '参数类型 {}（整数参数）'.format(ptype))


class ChainEditorBox(Card):
    """一个事件或行为的分组编辑卡（表格 + 类型/参数编辑行 + 增删按钮）。"""

    def __init__(self, title, type_dict, is_event, dlg, parent=None):
        super().__init__(None, parent=parent, margins=(14, 12, 14, 12), shadow=False)
        self.type_dict = type_dict
        self.is_event = is_event
        self.dlg = dlg

        hd = QLabel(title)
        hd.setStyleSheet(f'font-size: 14px; font-weight: 700; color: {T.TEXT};')
        self.root.addWidget(hd)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['#', '类型', '参数值', '参数提示'])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 36)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(2, 86)
        self.table.setColumnWidth(3, 170)
        self.table.setMinimumHeight(140)
        self.table.setMaximumHeight(200)
        self.table.itemSelectionChanged.connect(self._on_pick)
        self.root.addWidget(self.table)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(8)
        self.cb_type = QComboBox()
        self.cb_type.setMinimumWidth(230)
        for k in sorted(type_dict.keys()):
            nm = type_dict[k][0]
            pt = type_dict[k][1]
            self.cb_type.addItem('{} · {}'.format(k, nm), k)
        self.sp_arg = QSpinBox()
        self.sp_arg.setRange(-2147483648, 2147483647)
        self.sp_arg.setFixedWidth(120)
        self.cb_type.currentIndexChanged.connect(self._on_type_sel)
        edit_row.addWidget(self.cb_type, 1)
        edit_row.addWidget(self.sp_arg)
        self.root.addLayout(edit_row)

        self.hint = QLabel('')
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC};')
        self.root.addWidget(self.hint)
        self._on_type_sel(0)

        btns = QHBoxLayout()
        b_add = QPushButton('+ 添加{}'.format('事件' if is_event else '行为'))
        b_add.setObjectName('PrimaryButton')
        b_add.clicked.connect(self.dlg.add_item_evt if is_event else self.dlg.add_item_act)
        b_del = QPushButton('− 删除选中')
        b_del.clicked.connect(self.dlg.del_item_evt if is_event else self.dlg.del_item_act)
        b_mod = QPushButton('应用选中项修改')
        b_mod.clicked.connect(self.apply_selected)
        btns.addWidget(b_add)
        btns.addWidget(b_del)
        btns.addStretch(1)
        btns.addWidget(b_mod)
        self.root.addLayout(btns)

    def _on_type_sel(self, _i):
        k = self.cb_type.currentData()
        pt = self.type_dict.get(k, ('', 0))[1]
        self.hint.setText('参数说明：' + _ptype_hint(pt))
        # 选中类型时若是未编辑状态，填入常用默认参数（保持当前用户输入不覆盖）
        if self.table.selectedItems():
            return

    def _on_pick(self):
        r = self.table.currentRow()
        if r < 0:
            return
        data = self.table.item(r, 0).data(Qt.UserRole)
        if not data:
            return
        t, arg = data
        idx = self.cb_type.findData(t)
        if idx >= 0:
            self.cb_type.setCurrentIndex(idx)
        self.sp_arg.setValue(int(arg))

    def fill(self, items):
        """items = [(type, arg, ref_or_None), ...]"""
        self._items = items
        self.table.setRowCount(0)
        for i, (t, arg, _ref) in enumerate(items):
            self.table.insertRow(i)
            nm = self.type_dict.get(t, ('未知类型', 0))[0]
            it0 = QTableWidgetItem(str(i + 1))
            it0.setData(Qt.UserRole, (t, arg))
            it0.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 0, it0)
            self.table.setItem(i, 1, QTableWidgetItem('{} · {}'.format(t, nm)))
            it2 = QTableWidgetItem(str(arg))
            it2.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 2, it2)
            pt = self.type_dict.get(t, ('', 0))[1]
            self.table.setItem(i, 3, QTableWidgetItem(_ptype_hint(pt).split('（')[0][:24]))
        self.table.clearSelection()

    def apply_selected(self):
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, '未选中', '请先在上方列表点选一行，再应用修改。')
            return
        t = int(self.cb_type.currentData())
        arg = int(self.sp_arg.value())
        self.dlg.update_item(self.is_event, r, t, arg)


class TriggerEditDialog(QDialog):
    def __init__(self, host, sid=None, parent=None):
        super().__init__(parent or host)
        self.host = host
        self.sid = sid
        self.new_sid = None
        self._pending_events = []   # 新建模式 [(t, arg), ...]
        self._pending_actions = []

        self.setWindowTitle('编辑触发' if sid else '新建触发（多事件 + 多行为）')
        self.setModal(True)
        self.resize(980, 820)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # 名称行
        top = Card(None, margins=(14, 10, 14, 10), shadow=False)
        nl = QHBoxLayout()
        nl.addWidget(QLabel('触发名称'))
        rec = self._find_rec_live(sid) if sid else None
        self.ed_name = QLineEdit(rec.name if rec and rec.name else ('新触发_' + sid[-4:] if sid else ''))
        self.ed_name.setPlaceholderText('输入触发名称（不要含空格开头，地编会去掉特殊符号）')
        nl.addWidget(self.ed_name, 1)
        if sid:
            b_rn = QPushButton('保存名称')
            b_rn.clicked.connect(self.rename)
            nl.addWidget(b_rn)
        top.root.addLayout(nl)
        if sid:
            info = QLabel('触发 ID：{}   ·   修改立即写入当前内存，点主窗口「另存副本…」落盘生效'.format(sid))
            info.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
            top.root.addWidget(info)
        root.addWidget(top)

        self.ev_box = ChainEditorBox('事件设置（同一触发内多个事件 = AND 全部满足才执行）',
                                     _get_core().EVENT_TYPES, True, self)
        self.ac_box = ChainEditorBox('行为设置（按列表顺序依次执行）',
                                     _get_core().ACTION_TYPES, False, self)
        root.addWidget(self.ev_box)
        root.addWidget(self.ac_box)

        bot = QHBoxLayout()
        bot.addStretch(1)
        b_cancel = QPushButton('关闭' if sid else '取消')
        b_cancel.clicked.connect(self.reject)
        bot.addWidget(b_cancel)
        if not sid:
            b_ok = QPushButton('创建触发')
            b_ok.setObjectName('PrimaryButton')
            b_ok.clicked.connect(self.create_new)
            bot.addWidget(b_ok)
        root.addLayout(bot)

        self.reload()

    # ------------------------------------------------------------------
    def reload(self):
        d = self.host.session.doc
        if self.sid:
            rec = self._find_rec_live(self.sid)
            if rec is None:
                QMessageBox.information(self, '触发已不存在', '该触发已被删除。')
                self.reject()
                return
            if rec.name:
                self.ed_name.setText(rec.name)
            evs = [e for e in (d.events() or []) if d.owner_sid_of_event(e.get('key')) == self.sid]
            acs = [a for a in (d.actions() or []) if d.owner_sid_of_action(a.get('obj')) == self.sid]
            ev_items = [(int(e['type']), int(e.get('arg') or 0), e) for e in evs]
            ac_items = [(int(a['type']), int(a.get('arg') or 0), a) for a in acs]
        else:
            ev_items = [(t, a, None) for (t, a) in self._pending_events]
            ac_items = [(t, a, None) for (t, a) in self._pending_actions]
        self.ev_box.fill(ev_items)
        self.ac_box.fill(ac_items)

    def _find_rec_live(self, sid):
        for r in (self.host.session.doc.records or []):
            if r.sid == sid:
                return r
        return None

    def rename(self):
        name = self.ed_name.text().strip()
        if not name:
            return
        try:
            self.host.session.doc.set_trigger_name(self.sid, name)
            self.host.mark_dirty()
            self.host.set_status('触发 {} 已改名为「{}」（内存）'.format(self.sid, name))
            return True
        except Exception as e:
            self.last_error = str(e)
            QMessageBox.critical(self, '改名失败', str(e))
            return False

    def _cur_type_arg(self, is_event):
        box = self.ev_box if is_event else self.ac_box
        return int(box.cb_type.currentData()), int(box.sp_arg.value())

    # 新建/编辑通用增删改
    def add_item_evt(self):
        t, arg = self._cur_type_arg(True)
        d = self.host.session.doc
        try:
            if self.sid:
                d.add_event(self.sid, t, arg)
                self.host.mark_dirty()
            else:
                self._pending_events.append((t, arg))
            self.reload()
            self.ev_box.table.selectRow(self.ev_box.table.rowCount() - 1)
        except Exception as e:
            QMessageBox.critical(self, '添加事件失败（存档未改动）', str(e))

    def add_item_act(self):
        t, arg = self._cur_type_arg(False)
        d = self.host.session.doc
        try:
            if self.sid:
                d.add_action(self.sid, t, arg)
                self.host.mark_dirty()
            else:
                self._pending_actions.append((t, arg))
            self.reload()
            self.ac_box.table.selectRow(self.ac_box.table.rowCount() - 1)
        except Exception as e:
            QMessageBox.critical(self, '添加行为失败（存档未改动）', str(e))

    def del_item_evt(self):
        r = self.ev_box.table.currentRow()
        if r < 0:
            QMessageBox.information(self, '未选中', '请先选中要删除的事件。')
            return
        if self.sid and self.ev_box.table.rowCount() <= 1:
            QMessageBox.warning(self, '保留最后一条事件', '触发至少要保留一条事件（否则引擎判定永不成立）。')
            return
        if not self.sid:
            del self._pending_events[r]
            self.reload()
            return
        if QMessageBox.question(self, '删除事件', '确定删除第 {} 条事件吗？（其余事件不动，只改内存）'.format(r + 1)) != QMessageBox.Yes:
            return
        _, _, ev = self.ev_box._items[r]
        try:
            self.host.session.doc.remove_event(self.sid, ev.get('key'))
            self.host.mark_dirty()
            self.reload()
        except Exception as e:
            QMessageBox.critical(self, '删除事件失败（存档未改动）', str(e))

    def del_item_act(self):
        r = self.ac_box.table.currentRow()
        if r < 0:
            QMessageBox.information(self, '未选中', '请先选中要删除的行为。')
            return
        if not self.sid:
            del self._pending_actions[r]
            self.reload()
            return
        _, _, ac = self.ac_box._items[r]
        try:
            self.host.session.doc.remove_action(self.sid, ac.get('key'))
            self.host.mark_dirty()
            self.reload()
        except Exception as e:
            QMessageBox.critical(self, '删除行为失败（存档未改动）', str(e))

    def update_item(self, is_event, row, t, arg):
        d = self.host.session.doc
        if not self.sid:
            if is_event:
                self._pending_events[row] = (t, arg)
            else:
                self._pending_actions[row] = (t, arg)
            self.reload()
            return
        try:
            if is_event:
                ev = self.ev_box._items[row][2]
                d.set_event(ev, etype=t, arg=arg)
            else:
                ac = self.ac_box._items[row][2]
                d.set_action(ac, atype=t, arg=arg)
            self.host.mark_dirty()
            self.reload()
            (self.ev_box if is_event else self.ac_box).table.selectRow(row)
            self.host.set_status('已修改{} {} 参数（仅内存）'.format('事件' if is_event else '行为', t))
        except Exception as e:
            QMessageBox.critical(self, '写入失败（已回滚）', str(e))

    def create_new(self):
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, '缺少名称', '请给新触发起一个名称。')
            return
        if not self._pending_events:
            QMessageBox.warning(self, '缺少事件', '请至少添加一条事件（例如「13 · 流逝时间」或「进入事件」）。')
            return
        evs = list(self._pending_events)
        acs = list(self._pending_actions)
        try:
            res = self.host.session.doc.create_trigger_multi(name, evs, acs)
        except Exception as e:
            QMessageBox.critical(self, '创建失败（已回滚）', str(e))
            return
        self.host.mark_dirty()
        if isinstance(res, dict):
            self.new_sid = res.get('sid') or res.get('trigger_id')
        self.accept()
        QMessageBox.information(self.host, '创建成功', '已创建触发「{}」（{} 个事件、{} 条行为）。\n当前仅写内存，另存副本后生效。'.format(
            name, len(evs), len(acs)))

    def closeEvent(self, ev):
        try:
            self.host.session.rebuild_triggers()
            self.host.refresh_pages_quiet()
        except Exception:
            pass
        super().closeEvent(ev)


def _get_core():
    import os
    import sys
    core_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core')
    if core_dir not in sys.path:
        sys.path.insert(0, core_dir)
    import editor_core
    return editor_core
