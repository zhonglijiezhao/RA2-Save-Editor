# -*- coding: utf-8 -*-
"""地编同款「建筑选项 / 单位选项」Qt 窗口（双击地图上的建筑或单位弹出）。

字段与 core/obj_options.py 完全一致：
  · 建筑：所属方、AI修复、生命值（含满血百分比）、面向、AI变卖、耗能/工作、关联标签
  · 单位：所属方、生命值、面向、关联标签
单例非模态复用：窗口不关也能继续双击地图上的别的对象，内容自动切换，首次弹在鼠标右下方。
"""
import sys
import os

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
                              QComboBox, QLineEdit, QPushButton, QMessageBox, QWidget,
                              QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
                              QSizePolicy)

from . import theme as T

_CORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core')
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)
import obj_options as oo  # noqa: E402


class ObjectOptionsDialogQt(QDialog):
    def __init__(self, host, on_applied=None):
        super().__init__(host, Qt.Window)
        self.host = host
        self.on_applied = on_applied
        self._placed_once = False
        self._cur_opt = None
        self._tag_choices = None
        self._form_houses = []
        self._form_tags = []
        self._body = None
        # ★2027-01-02：不写死 setMinimumWidth(580)（旧值比实际内容最小宽 609 还小，
        #   会把右侧 AI修复 下拉框和「确定」按钮挤出窗口右边缘）。由布局 minimumSize 自动兜底。
        # 顶层只挂一个容器槽位，每次 _build_form 整体替换容器，避免子布局控件残留重叠。
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._outer_lay = outer

    def open_target(self, kind, ref):
        doc = self.host.session.doc
        if doc is None:
            return
        try:
            if self._tag_choices is None:
                self._tag_choices = oo.tag_choices(doc)
            opt = (oo.get_building_options(doc, ref, tag_choices_list=self._tag_choices)
                   if kind == 'building' else
                   oo.get_unit_options(doc, ref, tag_choices_list=self._tag_choices))
        except Exception as e:
            QMessageBox.critical(self.host, '读取选项失败', str(e))
            return
        self._cur_opt = opt
        self.setWindowTitle('%s选项 — %s @(%s,%s)' % (
            '建筑' if kind == 'building' else '单位', opt['type'],
            opt['x'] if opt['x'] is not None else '?', opt['y'] if opt['y'] is not None else '?'))
        self._build_form()
        if not self._placed_once:
            self._placed_once = True
            pos = QCursor.pos()
            scr = self.screen().availableGeometry() if self.screen() else None
            x, y = pos.x() + 24, pos.y() + 24
            if scr is not None:
                if x + self.width() > scr.right():
                    x = max(scr.left(), pos.x() - self.width() - 16)
                if y + self.height() > scr.bottom():
                    y = max(scr.top(), pos.y() - self.height() - 16)
            self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()

    def _build_form(self):
        opt = self._cur_opt
        is_bld = opt['kind'] == 'building'

        # 整体替换旧内容容器：旧写法只删 it.widget()，grid/brow 是子布局（it.widget() 为 None），
        # 导致旧 Label / QComboBox / 按钮全部残留在原位置，出现「AI修复」文字重叠、旧确定按钮顶到右边。
        if self._body is not None:
            self._body.hide()
            self._body.setParent(None)
            self._body.deleteLater()
            self._body = None
        body = QWidget(self)
        self._body = body
        root = QVBoxLayout(body)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnMinimumWidth(0, 82)
        grid.setColumnMinimumWidth(2, 62)
        # 第 4 列作弹性空白缓冲：吸收窗口被拉宽后的多余空间，并保证第 3 列（AI修复框/关联标签右缘）
        # 距右边距始终留出充足空隙（空白列最小 24 + 列间距 14 + 外边距 22 = 60px），不顶到窗口右边。
        grid.setColumnMinimumWidth(4, 24)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(2, 0)
        grid.setColumnStretch(3, 0)
        grid.setColumnStretch(4, 1)

        def lbl(t):
            l = QLabel(t + ':')
            l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            l.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px;')
            return l

        # 所属方（左） + AI修复（右，仅建筑）
        cb_house = QComboBox()
        houses = list(opt['houses'])
        if not any(h[0] == opt['house_key'] for h in houses):
            houses.insert(0, (opt['house_key'], opt['house_label'] or ('0x%08X' % opt['house_key']), ''))
        self._form_houses = houses
        cb_house.addItems([h[1] for h in houses])
        cb_house.setCurrentIndex(next((i for i, h in enumerate(houses) if h[0] == opt['house_key']), 0))
        cb_house.setFixedWidth(250)
        grid.addWidget(lbl('所属方'), 0, 0)
        grid.addWidget(cb_house, 0, 1)
        self.cb_house = cb_house

        self.cb_repair = None
        if is_bld:
            cb_repair = QComboBox()
            cb_repair.addItems(['0', '1'])
            cb_repair.setCurrentText(str(opt['repairable']))
            cb_repair.setFixedWidth(96)
            grid.addWidget(lbl('AI修复'), 0, 2)
            grid.addWidget(cb_repair, 0, 3)
            self.cb_repair = cb_repair

        # 生命值 + 满血百分比
        hp_w = QWidget()
        hl = QHBoxLayout(hp_w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        ed_hp = QLineEdit(str(opt['hp']))
        ed_hp.setFixedWidth(120)
        lbl_hp_max = QLabel('')
        lbl_hp_max.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px;')
        hl.addWidget(ed_hp)
        hl.addWidget(lbl_hp_max)
        hl.addStretch(1)
        self.ed_hp = ed_hp
        self.lbl_hp_max = lbl_hp_max

        def upd_hp(*_):
            try:
                hp = int(ed_hp.text().strip())
            except ValueError:
                lbl_hp_max.setText('/ 无效')
                return
            mx = opt.get('max_hp') or 0
            if mx > 0:
                lbl_hp_max.setText('/%d (%.0f%%)' % (mx, 100.0 * hp / mx))
            else:
                lbl_hp_max.setText('/ 未知满血')
        ed_hp.textChanged.connect(upd_hp)
        upd_hp()
        grid.addWidget(lbl('生命值'), 1, 0)
        grid.addWidget(hp_w, 1, 1, 1, 3)

        # 面向
        cb_facing = QComboBox()
        cb_facing.addItems(list(oo.FACING_CHOICES))
        cb_facing.setCurrentIndex(max(0, min(len(oo.FACING_CHOICES) - 1, int(opt['facing_idx'] or 0))))
        cb_facing.setFixedWidth(150)
        grid.addWidget(lbl('面向'), 2, 0)
        grid.addWidget(cb_facing, 2, 1)
        self.cb_facing = cb_facing

        r = 3
        self.cb_sell = self.cb_power = None
        if is_bld:
            cb_sell = QComboBox()
            cb_sell.addItems(['0', '1'])
            cb_sell.setCurrentText(str(opt['sellable']))
            cb_sell.setFixedWidth(96)
            grid.addWidget(lbl('AI变卖'), r, 0)
            grid.addWidget(cb_sell, r, 1)
            self.cb_sell = cb_sell
            r += 1

            cb_power = QComboBox()
            cb_power.addItems(['0', '1'])
            cb_power.setCurrentText(str(opt['power_on']))
            cb_power.setFixedWidth(96)
            grid.addWidget(lbl('耗能/工作'), r, 0)
            grid.addWidget(cb_power, r, 1)
            self.cb_power = cb_power
            if (opt.get('power') or 0) > 0:
                pnote = QLabel('⚡ 发电建筑，引擎强制通电')
                pnote.setStyleSheet(f'color: {T.ORANGE_TEXT}; font-size: 12px;')
                grid.addWidget(pnote, r, 2, 1, 2)
            r += 1

        # 关联标签（整行）
        cb_tag = QComboBox()
        # 固定宽度 = 第 1~3 列总宽（250 + 14 + 62 + 14 + 96 = 436）：
        # 既不把列宽撑歪（QComboBox 默认 sizeHint 按最长候选项可达 470+，会顶宽第 2 列并挤窄窗口右缘），
        # 又使关联标签框右缘与上方 AI修复 下拉框右缘精确对齐。
        cb_tag.setFixedWidth(436)
        choices = list(self._tag_choices or [])
        if opt['tag_key'] and not any(c['key'] == opt['tag_key'] for c in choices):
            choices = choices[:1] + [{
                'key': opt['tag_key'], 'keep_only': True,
                'label': '⚠ 原关联标签（节点已销毁，键 %08X）' % opt['tag_key'],
            }] + choices[1:]
        self._form_tags = choices
        cb_tag.addItems([c['label'] for c in choices])
        tidx = next((i for i, c in enumerate(choices) if c['key'] == opt['tag_key']), 0)
        cb_tag.setCurrentIndex(tidx)
        lbl_tag_sub = QLabel('')
        lbl_tag_sub.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        self.lbl_tag_sub = lbl_tag_sub

        def upd_tag(*_):
            ti = cb_tag.currentIndex()
            if 0 <= ti < len(choices):
                c = choices[ti]
                if c.get('key'):
                    lbl_tag_sub.setText('挂接计数：%d' % (c.get('count') or 0))
                else:
                    lbl_tag_sub.setText('未挂接触发标签')
        cb_tag.currentIndexChanged.connect(upd_tag)
        upd_tag()

        grid.addWidget(lbl('关联标签'), r, 0)
        grid.addWidget(cb_tag, r, 1, 1, 3, Qt.AlignLeft)
        grid.addWidget(lbl_tag_sub, r + 1, 1, 1, 3)
        self.cb_tag = cb_tag

        root.addLayout(grid)

        brow = QHBoxLayout()
        brow.addStretch(1)
        b_cancel = QPushButton('取消')
        b_cancel.setFixedWidth(100)
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton('确定')
        b_ok.setObjectName('PrimaryButton')
        b_ok.setFixedWidth(100)
        b_ok.clicked.connect(self._apply_and_close)
        brow.addWidget(b_cancel)
        brow.addSpacing(10)
        brow.addWidget(b_ok)
        root.addLayout(brow)
        self._outer_lay.addWidget(body)
        self.adjustSize()

    def _apply_and_close(self):
        opt = self._cur_opt
        doc = self.host.session.doc
        if not opt or doc is None:
            self.reject()
            return
        try:
            hp = int(self.ed_hp.text().strip())
        except ValueError:
            QMessageBox.warning(self, '输入有误', '生命值必须是整数。')
            return
        if hp < 1 or hp > 1000000:
            QMessageBox.warning(self, '输入有误', '生命值应在 1..1000000 之间。')
            return
        hi, ti, fi = self.cb_house.currentIndex(), self.cb_tag.currentIndex(), self.cb_facing.currentIndex()
        if hi < 0 or ti < 0 or fi < 0:
            return
        house_key = self._form_houses[hi][0]
        tag_choice = self._form_tags[ti]
        tag_key = opt['tag_key'] if tag_choice.get('keep_only') else tag_choice['key']
        try:
            if opt['kind'] == 'building':
                r = oo.apply_building_options(
                    doc, opt['base'], house_key=house_key, hp=hp, facing_idx=fi,
                    sellable=int(self.cb_sell.currentText()), power_on=int(self.cb_power.currentText()),
                    repairable=int(self.cb_repair.currentText()), tag_key=tag_key)
            else:
                r = oo.apply_unit_options(
                    doc, opt['off'], house_key=house_key, hp=hp, facing_idx=fi, tag_key=tag_key)
        except Exception as e:
            QMessageBox.critical(self, '修改失败（未写入）', str(e))
            return

        rep = '；'.join(r.get('report') or []) or '数值无变化'
        self.host.set_status('%s %s：%s（仅内存，另存副本后生效）' % (
            opt['type'], ('@(%s,%s)' % (opt['x'], opt['y'])) if opt.get('x') is not None else '', rep))
        if r.get('report'):
            self.host.mark_dirty()
        if r.get('warnings'):
            QMessageBox.warning(self, '已写入，但有提示', '\n'.join(r['warnings']))
        if self.on_applied is not None:
            try:
                self.on_applied(opt)
            except Exception:
                pass
        self.hide()

    def reject(self):
        self.hide()


def _celltag_choice_label(c):
    tname = (c.get('trigger_name') or '').strip()
    tid = c.get('trigger') or ''
    tagid = c.get('tagid') or ''
    cnt = c.get('count')
    cnt_s = ('挂接 %s' % cnt) if cnt is not None else ''
    if tname:
        parts = [tname]
        if tagid:
            parts.append('标签 %s' % tagid)
        if cnt_s:
            parts.append(cnt_s)
        return '  ｜  '.join(parts)
    # 没有解析出触发名的少数节点，给出标签/触发键方便辨认
    tag_part = ('标签 %s' % tagid) if tagid else '标签键 %s' % (
        ('%08X' % int(c.get('tag_key'))) if c.get('tag_key') else '?')
    return '%s  ｜  CellTag %08X%s%s' % (
        tag_part, int(c.get('cell_key') or 0), ('  ｜  ' + cnt_s) if cnt_s else '',
        ('  ｜  触发 %s' % tid) if tid else '')


class PickCellTagDialog(QDialog):
    """「＋ 添加标记」：选择要挂接的触发标签（CellTag 宿主），带触发名显示与关键字过滤。"""

    def __init__(self, x, y, choices, parent=None):
        super().__init__(parent)
        self.choices = list(choices or [])
        self._filtered = []
        self.setWindowTitle('添加单元标记到 (%d, %d)' % (x, y))
        self.setModal(True)
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        t = QLabel('选择要挂接到格子 (%d, %d) 的触发标签（显示触发名称 / 标签 ID，可输入关键字筛选）：' % (x, y))
        t.setWordWrap(True)
        lay.addWidget(t)
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText('输入触发名称、标签 ID（如 01000409）或触发 ID 过滤…')
        self.ed_filter.textChanged.connect(self._refill)
        lay.addWidget(self.ed_filter)
        self.cb = QComboBox()
        lay.addWidget(self.cb)
        self.lbl_cnt = QLabel('')
        self.lbl_cnt.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        lay.addWidget(self.lbl_cnt)
        note = QLabel('一格只能挂一个触发标签；若该格已有标记，请先「删该格标记」。')
        note.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        lay.addWidget(note)
        br = QHBoxLayout()
        br.addStretch(1)
        bc = QPushButton('取消')
        bc.clicked.connect(self.reject)
        bo = QPushButton('确定')
        bo.setObjectName('PrimaryButton')
        bo.clicked.connect(self.accept)
        br.addWidget(bc)
        br.addWidget(bo)
        lay.addLayout(br)
        self._refill('')

    def _refill(self, kw):
        kw = (kw or '').strip().lower()
        self.cb.blockSignals(True)
        self.cb.clear()
        self._filtered = []
        for c in self.choices:
            hay = '%s %s %s %s' % (c.get('trigger_name') or '', c.get('tagid') or '',
                                   c.get('trigger') or '', c.get('cell_key') or 0)
            if kw and kw not in hay.lower():
                continue
            self._filtered.append(c)
            self.cb.addItem(_celltag_choice_label(c))
        self.cb.blockSignals(False)
        self.lbl_cnt.setText('可选触发标签 %d / %d 条' % (len(self._filtered), len(self.choices)))

    def chosen_cell_key(self):
        i = self.cb.currentIndex()
        return self._filtered[i]['cell_key'] if 0 <= i < len(self._filtered) else None


class MarkersListDialog(QDialog):
    """「列出标记…」：全图单元标记总表，双击跳格居中，多选批量删。"""

    def __init__(self, host, on_jump, on_changed, parent=None):
        super().__init__(parent or host)
        self.host = host
        self.on_jump = on_jump
        self.on_changed = on_changed
        self.setWindowTitle('全图单元标记（CellTag 挂接点）')
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        self.info = QLabel('')
        self.info.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['坐标 (X, Y)', '触发名称', '标签 ID', 'CellTag 键', '挂接数'])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col, w in ((0, 110), (2, 100), (3, 110), (4, 70)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.doubleClicked.connect(self._on_double)
        lay.addWidget(self.table, 1)

        br = QHBoxLayout()
        bc = QPushButton('关闭')
        bc.clicked.connect(self.accept)
        bd = QPushButton('删除选中格标记')
        bd.setStyleSheet(f'color: {T.RED};')
        bd.clicked.connect(self._delete_selected)
        br.addWidget(bd)
        br.addStretch(1)
        br.addWidget(bc)
        lay.addLayout(br)
        self.reload()

    def reload(self):
        doc = self.host.session.doc
        self._rows = []
        if doc is not None:
            try:
                # ★统一用 cell_markers()（精确遍历 CellClass +80 AttachedTag，自带归属键链）：
                #   旧写法 celltag_choices + celltag_marker_cells 会漏掉「+88 非 -1（格子有覆盖物/矿）」
                #   的几百个真实标记，还会把挂在建筑/单位上的引用误算成格子坐标。
                for m in (doc.cell_markers() or []):
                    self._rows.append({
                        'x': int(m['x']), 'y': int(m['y']),
                        'name': m.get('trigger_name') or m.get('trigger') or '（未关联到触发）',
                        'tagid': m.get('tagid') or '',
                        'cell_key': m.get('cell_key') or 0,
                        'count': m.get('count') or 0,
                        'link_off': int(m['link_off']),
                    })
                self._rows.sort(key=lambda r: (r['y'], r['x']))
            except Exception as e:
                self.info.setText('读取标记失败：' + str(e))
        self.table.setRowCount(0)
        for i, r in enumerate(self._rows):
            self.table.insertRow(i)
            self.table.setItem(i, 0, QTableWidgetItem('(%d, %d)' % (r['x'], r['y'])))
            self.table.setItem(i, 1, QTableWidgetItem(r['name']))
            self.table.setItem(i, 2, QTableWidgetItem(r['tagid']))
            self.table.setItem(i, 3, QTableWidgetItem('%08X' % r['cell_key']))
            self.table.setItem(i, 4, QTableWidgetItem(str(r['count'])))
        self.info.setText('共 %d 个单元标记挂接格 · 双击某行跳转到该格居中 · 可多选后点左下「删除选中格标记」' % len(self._rows))

    def _on_double(self, index):
        if 0 <= index.row() < len(self._rows):
            r = self._rows[index.row()]
            self.on_jump(r['x'], r['y'])

    def _delete_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            QMessageBox.information(self, '未选中', '请先在表格里选中要删除标记的格子（支持多选）。')
            return
        targets = [self._rows[r] for r in rows]
        if QMessageBox.question(self, '删除标记确认', '确定删除这 %d 个格子上的单元标记吗？（只改内存）' % len(targets)) != QMessageBox.Yes:
            return
        doc = self.host.session.doc
        ok = 0
        last_err = ''
        # ★先一次性按 link_off 建索引再批量解挂：clear_cell_marker 内部会清 _cellmarks 缓存，
        #   若像旧代码那样在循环里反复 cell_markers_at()，删几百个格子就会全表重扫几百次。
        by_link = {int(m['link_off']): m for m in (doc.cell_markers() or [])}
        todo = [by_link[t['link_off']] for t in targets if t.get('link_off') in by_link]
        for i, m in enumerate(todo):
            try:
                doc.clear_cell_marker(m, rescan=(i == len(todo) - 1))
                ok += 1
            except Exception as e:
                last_err = str(e)
        self.on_changed()
        self.reload()
        QMessageBox.information(self, '完成', '已清理 %d 个格子上的标记。%s' % (ok, ('\n提示：' + last_err) if last_err else ''))
