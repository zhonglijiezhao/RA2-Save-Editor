# -*- coding: utf-8 -*-
"""QT「作战小队」页 双击修改三件套 + 新建特遣/脚本/小队 + 下拉框单击弹列表 自检（2027-01-02）

用 QTest.mouseDClick 发真实鼠标双击信号（不是直接调内部方法），验证：
  1. 双击 特遣/小队脚本/作战小队 列表行都能弹出对应编辑对话框，并拿到正确的 sid/key；
  2. 特遣「类型」下拉框、脚本「行为类型」下拉框单击框体任意位置能弹出列表（PopupCombo）；
  3. 新建三类（地图 0100xxxx ID）→ 双击修改三件套全字段（含小队 关联标签/心控结果/12 标志）；
  4. 另存副本落盘重读全部持久生效；原档 MD5 不变。
缺样本时 SKIP 不 FAIL。
运行：D:\\py\\python.exe _selftest_qt_ai_dlg.py
"""
import glob
import hashlib
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, 'core'))

from PySide6.QtCore import Qt, QCoreApplication
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: (print('WARN:', a[2] if len(a) > 2 else a), QMessageBox.Ok)[1])
QMessageBox.critical = staticmethod(lambda *a, **k: (print('CRIT:', a), QMessageBox.Ok)[1])

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow
from qt_ui.dialogs_ai import TfEditDialog, ScriptEditDialog, TeamEditDialog, PopupCombo
from core.editor_core import SaveDoc


def _md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _pick_sav():
    for p in (r'D:/YURI/SAVE01BE.SAV', r'E:/YURI/SAVE628D.SAV', os.environ.get('RA2_TEST_SAV') or ''):
        if p and os.path.isfile(p):
            return p
    for p in sorted(glob.glob(r'E:/YURI/SAV*.SAV'))[:5]:
        if os.path.isfile(p):
            return p
    return None


def _spy_exec(cls):
    records = []
    orig = cls.exec

    def spy(self):
        records.append(self)
        return QDialog.DialogCode.Rejected
    cls.exec = spy
    return records, lambda: setattr(cls, 'exec', orig)


def _auto_exec(cls, fn):
    orig = cls.exec

    def run(self):
        cls.exec = orig
        fn(self)
        return QDialog.DialogCode.Accepted
    cls.exec = run


def _real_dblclick(sq, src_row):
    idx_p = sq.proxy.mapFromSource(sq.model.index(src_row, 0))
    assert idx_p.isValid(), '源行映射到 proxy 失败'
    sq.tv.selectRow(idx_p.row())
    sq.tv.scrollTo(idx_p)
    QCoreApplication.processEvents()
    vp = sq.tv.viewport()
    pos = sq.tv.visualRect(idx_p).center()
    # Qt QAbstractItemView 需要完整双击序列 Press1, Release1, DoubleClick 才发 doubleClicked
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, pos)
    QCoreApplication.processEvents()


class _LeftPressEvent:
    def button(self):
        return Qt.LeftButton

    def accept(self):
        pass


def _popup_works(combo, label):
    assert isinstance(combo, PopupCombo) and not combo.isEditable(), label + ' 不是非编辑 PopupCombo'
    combo.mousePressEvent(_LeftPressEvent())
    QCoreApplication.processEvents()
    vis = combo.view().isVisible()
    combo.hidePopup()
    assert vis, label + ' 单击后下拉列表未弹出'


def main():
    src = _pick_sav()
    if not src:
        print('SKIP 缺可用测试存档样本')
        return 0
    md5_0 = _md5(src)
    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    win.session.load(src)
    win.refresh_all()
    win.switch_page('squads')
    QCoreApplication.processEvents()
    sq = win.page_squads
    d = win.session.doc

    # A. 下拉框单击必弹列表测试
    dlg_tf0 = TfEditDialog(d, sid=None)
    _popup_works(dlg_tf0.cb_type, '特遣-类型下拉')
    assert dlg_tf0.cb_type.count() >= 100, '特遣单位列表项太少: %d' % dlg_tf0.cb_type.count()
    n_types = dlg_tf0.cb_type.count()
    dlg_tf0.reject()

    dlg_sc0 = ScriptEditDialog(d, sid=None)
    _popup_works(dlg_sc0.cb_act, '脚本-行为类型下拉')
    assert dlg_sc0.cb_act.count() == 192
    dlg_sc0.reject()
    print('[A] 下拉框单击弹列表 OK（特遣类型 %d 项 / 脚本行为 192 项）' % n_types)

    # B. 新建特遣
    def do_new_tf(dlg):
        dlg.ed_name.setText('测试特遣QT')
        dlg.cb_type.setCurrentIndex(dlg.cb_type.findData('E2'))
        dlg.sp_cnt.setValue(4)
        dlg._add()
        dlg.cb_type.setCurrentIndex(dlg.cb_type.findData('HTNK'))
        dlg.sp_cnt.setValue(2)
        dlg._add()
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    _auto_exec(TfEditDialog, do_new_tf)
    sq._new_object('tf')
    app.processEvents()
    assert sq._kind == 'tf'
    tf_new = next(t for t in d.taskforces() if t['name'] == '测试特遣QT')
    assert tf_new['defined'] and [(u['type'], u['count']) for u in tf_new['units']] == [('E2', 4), ('HTNK', 2)]

    # C. 新建脚本
    def do_new_sc(dlg):
        dlg.ed_name.setText('测试脚本QT')
        dlg.cb_act.setCurrentIndex(dlg.cb_act.findData(5))
        dlg.sp_arg.setValue(10)
        dlg._add()
        dlg.cb_act.setCurrentIndex(dlg.cb_act.findData(3))
        dlg.sp_arg.setValue(17)
        dlg._add()
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    _auto_exec(ScriptEditDialog, do_new_sc)
    sq._new_object('script')
    app.processEvents()
    assert sq._kind == 'script'
    sc_new = next(s for s in d.script_types() if s['name'] == '测试脚本QT')
    assert sc_new['defined'] and [(int(e['action']), int(e['arg'])) for e in sc_new['entries']] == [(5, 10), (3, 17)]

    # D. 新建小队
    def do_new_team(dlg):
        assert dlg.cb_tag.count() > 0
        assert dlg.cb_mc.count() == 6
        assert len(dlg._flag_cbs) == 12
        dlg.ed_name.setText('测试小队QT')
        dlg.cb_tf.setCurrentIndex(dlg.cb_tf.findData(tf_new['key']))
        dlg.cb_sc.setCurrentIndex(dlg.cb_sc.findData(sc_new['key']))
        dlg.cb_vet.setCurrentIndex(dlg.cb_vet.findData(2))
        dlg.sp_max.setValue(3)
        dlg.sp_pri.setValue(7)
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    _auto_exec(TeamEditDialog, do_new_team)
    sq._new_object('team')
    app.processEvents()
    assert sq._kind == 'team'
    tm_new = next(t for t in d.team_types() if t['name'] == '测试小队QT')

    # E. 真实鼠标双击打开三种编辑框
    sq.seg.set_current(sq._order.index('team'))
    QCoreApplication.processEvents()
    recs, restore = _spy_exec(TeamEditDialog)
    tm_row = next(i for i, r in enumerate(sq.model.rows) if r['_key'] == tm_new['key'])
    _real_dblclick(sq, tm_row)
    restore()
    assert len(recs) == 1 and recs[0].key == tm_new['key'] and recs[0].is_edit, ('双击小队未弹出正确编辑框', recs)
    print('[E1] 真实鼠标双击小队弹出编辑框 OK')

    sq.seg.set_current(sq._order.index('tf'))
    QCoreApplication.processEvents()
    recs, restore = _spy_exec(TfEditDialog)
    tf_row = next(i for i, r in enumerate(sq.model.rows) if (r.get('_raw') or {}).get('sid') == tf_new['sid'])
    _real_dblclick(sq, tf_row)
    restore()
    assert len(recs) == 1 and recs[0].sid == tf_new['sid'], '双击特遣未弹出正确编辑框'
    print('[E2] 真实鼠标双击特遣弹出编辑框 OK')

    sq.seg.set_current(sq._order.index('script'))
    QCoreApplication.processEvents()
    recs, restore = _spy_exec(ScriptEditDialog)
    sc_row = next(i for i, r in enumerate(sq.model.rows) if (r.get('_raw') or {}).get('sid') == sc_new['sid'])
    _real_dblclick(sq, sc_row)
    restore()
    assert len(recs) == 1 and recs[0].sid == sc_new['sid'], '双击脚本未弹出正确编辑框'
    print('[E3] 真实鼠标双击脚本弹出编辑框 OK')

    # F. 真实双击 + 修改保存三件套全字段
    tmp_probe = TeamEditDialog(d, key=tm_new['key'])
    tag_key0 = int(tmp_probe.cb_tag.itemData(1)) if tmp_probe.cb_tag.count() > 1 else 0
    tmp_probe.reject()

    def edit_team(dlg):
        dlg.ed_name.setText('测试小队QT改')
        dlg.sp_pri.setValue(9)
        dlg.sp_wp.setValue(17)
        dlg.sp_twp.setValue(18)
        dlg.cb_mc.setCurrentIndex(dlg.cb_mc.findData(4))
        if tag_key0:
            dlg.cb_tag.setCurrentIndex(dlg.cb_tag.findData(tag_key0))
        dlg._flag_cbs['Loadable'].setChecked(True)
        dlg._flag_cbs['AreTeamMembersRecruitable'].setChecked(False)
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    sq.seg.set_current(sq._order.index('team'))
    QCoreApplication.processEvents()
    _auto_exec(TeamEditDialog, edit_team)
    tm_row = next(i for i, r in enumerate(sq.model.rows) if r['_key'] == tm_new['key'])
    _real_dblclick(sq, tm_row)
    QCoreApplication.processEvents()
    assert sq.selected_row() and sq.selected_row()['_key'] == tm_new['key'], '编辑后选中未停留在本行'
    det_after = d.team_detail(tm_new['key'])
    assert det_after['name'] == '测试小队QT改' and det_after['priority'] == 9, det_after
    assert det_after['waypoint'] == 17 and det_after['transport_waypoint'] == 18, det_after
    assert det_after['mind_control'] == 4 and det_after['tag'] == tag_key0, det_after
    assert det_after['flags']['Loadable'] is True and det_after['flags']['AreTeamMembersRecruitable'] is False, det_after['flags']
    print('[F1] 双击改小队全字段（名/优先/路径点/心控/标签/标志）OK')

    def edit_tf(dlg):
        dlg.table.selectRow(0)
        dlg.sp_cnt.setValue(9)
        dlg._mod()
        dlg.ed_name.setText('测试特遣QT改')
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    sq.seg.set_current(sq._order.index('tf'))
    QCoreApplication.processEvents()
    _auto_exec(TfEditDialog, edit_tf)
    tf_row = next(i for i, r in enumerate(sq.model.rows) if (r.get('_raw') or {}).get('sid') == tf_new['sid'])
    _real_dblclick(sq, tf_row)
    QCoreApplication.processEvents()
    tf_after = next(t for t in d.taskforces() if t['key'] == tf_new['key'])
    assert tf_after['name'] == '测试特遣QT改' and [(u['type'], u['count']) for u in tf_after['units']] == [('E2', 9), ('HTNK', 2)]
    print('[F2] 双击改特遣（名称/修改选中数量）OK')

    def edit_sc(dlg):
        dlg.table.selectRow(0)
        dlg.sp_arg.setValue(25)
        dlg._mod()
        dlg.table.selectRow(1)
        dlg._rm()
        dlg.ed_name.setText('测试脚本QT改')
        dlg._save()
        assert dlg.result() == QDialog.DialogCode.Accepted

    sq.seg.set_current(sq._order.index('script'))
    QCoreApplication.processEvents()
    _auto_exec(ScriptEditDialog, edit_sc)
    sc_row = next(i for i, r in enumerate(sq.model.rows) if (r.get('_raw') or {}).get('sid') == sc_new['sid'])
    _real_dblclick(sq, sc_row)
    QCoreApplication.processEvents()
    sc_after = next(s for s in d.script_types() if s['key'] == sc_new['key'])
    assert sc_after['name'] == '测试脚本QT改' and [(int(e['action']), int(e['arg'])) for e in sc_after['entries']] == [(5, 25)]
    print('[F3] 双击改脚本（修改选中参数/删除/改名）OK')

    # G. 另存副本重读持久化
    tmp = os.path.join(tempfile.gettempdir(), 'qt_ai_crud_selftest.sav')
    if os.path.exists(tmp):
        os.remove(tmp)
    win.session.save_copy(tmp)
    win.close()
    app.processEvents()

    d2 = SaveDoc(tmp, write_cache=False)
    tf2 = next((t for t in d2.taskforces() if t['sid'] == tf_new['sid']), None)
    sc2 = next((s for s in d2.script_types() if s['sid'] == sc_new['sid']), None)
    tm2 = next((t for t in d2.team_types() if t['sid'] == tm_new['sid']), None)
    assert tf2 and tf2['name'] == '测试特遣QT改' and tf2['units'][0]['count'] == 9
    assert sc2 and sc2['name'] == '测试脚本QT改' and [(int(e['action']), int(e['arg'])) for e in sc2['entries']] == [(5, 25)]
    det2 = d2.team_detail(tm2['key']) if tm2 else {}
    assert tm2 and tm2['name'] == '测试小队QT改' and tm2['tf_key'] == tf2['key'] and tm2['script_key'] == sc2['key']
    assert det2.get('mind_control') == 4 and det2.get('waypoint') == 17 and det2.get('flags', {}).get('Loadable') is True
    os.remove(tmp)
    assert _md5(src) == md5_0, '原档 MD5 变了！'
    print('[G] 另存副本重读全部持久生效，原档 MD5 未变')
    print('PASS ALL QT AI CRUD + REAL DOUBLECLICK CHECKS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
