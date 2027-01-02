# -*- coding: utf-8 -*-
"""QT 版「建筑/单位选项」窗口布局回归自检（2027-01-02）

回归背景：
  · 旧 `_build_form` 清理旧布局只删 `it.widget()`，`grid`/`brow` 是子布局不被删除，
    里面的旧「AI修复:」标签、输入框、确定按钮残留在窗口上 ⇒ 文字错位重叠、旧确定按钮顶到右边。
  · `setMinimumWidth(580)` 小于实际内容需求宽，加上 `cb_tag` 按最长候选项撑大列宽，
    导致 AI修复 下拉框右缘顶出窗口、关联标签下拉框顶到右边。

运行：D:\\py\\python.exe _selftest_qt_obj_options_layout.py
缺测试样本时跳过不 FAIL（项目铁律）。
"""
import glob
import os
import sys
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'core'))

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit,
                              QPushButton, QVBoxLayout, QWidget)

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss, BG
from core.editor_core import SaveDoc
from qt_ui.dialogs_options import ObjectOptionsDialogQt


def _pump(ms=50):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, 0)
        time.sleep(0.005)


def _pick_sav():
    cands = [os.environ.get('RA2_TEST_SAV') or '']
    cands += sorted(glob.glob(r'E:/YURI/SAV*.SAV')) + sorted(glob.glob(r'E:/YURI/*.sav'))
    cands += sorted(glob.glob(r'D:/233/RA2YR/SOV*.sav')) + sorted(glob.glob(r'D:/233/RA2YR/*.sav'))
    for p in cands:
        if p and os.path.isfile(p):
            return p
    return None


def main():
    sav = _pick_sav()
    if not sav:
        print('SKIP 缺可用测试存档样本')
        return 0

    doc = SaveDoc(sav, write_cache=False)
    bs = doc.buildings()
    urs = doc.unit_records()
    if len(bs) < 2 or not urs:
        print('SKIP 样本内建筑/单位数量不足:', sav)
        return 0

    app.setStyleSheet(global_qss())

    class Host(QWidget):
        def __init__(self):
            super().__init__()
            self.hide()
            self.session = type('S', (), {'doc': doc})()

        def set_status(self, _s):
            pass

        def mark_dirty(self):
            pass

    host = Host()
    dlg = ObjectOptionsDialogQt(host)
    dlg.move(60, 60)

    b_nonpower = next((b for b in bs if (doc.building_power(b['base'])['power'] or 0) == 0), bs[0])
    b_any = bs[0]
    u_any = urs[0]
    seq = [
        ('building', b_nonpower['base'], True),
        ('unit', u_any['off'], False),
        ('building', b_any['base'], True),
        ('unit', u_any['off'], False),
        ('building', b_nonpower['base'], True),
    ]
    for kind, ref, is_bld in seq:
        dlg.open_target(kind, ref)
        _pump()
        vis_labels = [l for l in dlg.findChildren(QLabel) if l.isVisibleTo(dlg)]
        lbl_ai = [l for l in vis_labels if l.text() == 'AI修复:']
        btn_ok = [b for b in dlg.findChildren(QPushButton) if b.isVisibleTo(dlg) and b.text() == '确定']
        assert len(lbl_ai) == (1 if is_bld else 0), (
            'AI修复: 标签残留/缺失: %d（kind=%s）' % (len(lbl_ai), kind))
        assert len(btn_ok) == 1, '确定按钮残留: %d 个' % len(btn_ok)

        # 所有可见表单控件右缘均不得越过窗口客户区右内边
        w_max = dlg.width()
        for w in dlg._body.findChildren(QWidget):
            if isinstance(w, (QLabel, QComboBox, QLineEdit, QPushButton)) and w.isVisibleTo(dlg):
                rx = w.mapTo(dlg, w.rect().topRight()).x()
                assert rx <= w_max - 8, '控件超出窗口右缘: %r right=%d winW=%d' % (w, rx, w_max)

        # 关联标签右缘不顶右边
        tag_right = dlg.cb_tag.mapTo(dlg, dlg.cb_tag.rect().topRight()).x()
        assert w_max - tag_right >= 35, '关联标签框右边距不足: %d' % (w_max - tag_right)
        if is_bld:
            rep_tl = dlg.cb_repair.mapTo(dlg, dlg.cb_repair.rect().topLeft())
            rep_right = dlg.cb_repair.mapTo(dlg, dlg.cb_repair.rect().topRight()).x()
            assert w_max - rep_right >= 35, 'AI修复框右边距不足: %d' % (w_max - rep_right)
            assert rep_right == tag_right, 'AI修复框与关联标签框右缘未对齐: %d vs %d' % (rep_right, tag_right)
            fixed_pos = rep_tl.x()
        else:
            fixed_pos = None

    # 手动拉宽窗口：AI修复 位置不漂移、右缘仍不顶边
    dlg.resize(800, dlg.height())
    _pump()
    rep_right2 = dlg.cb_repair.mapTo(dlg, dlg.cb_repair.rect().topRight()).x()
    rep_tl2 = dlg.cb_repair.mapTo(dlg, dlg.cb_repair.rect().topLeft()).x()
    assert rep_tl2 == fixed_pos, '拉宽窗口后 AI修复 框位置漂移: %d -> %d' % (fixed_pos, rep_tl2)
    assert dlg.width() - rep_right2 >= 35, '拉宽后 AI修复 框右边距不足'

    # 实际写入链路仍正常（仅内存）
    hp_new = max(10, int(dlg._cur_opt['hp']) - 5)
    dlg.ed_hp.setText(str(hp_new))
    dlg._apply_and_close()
    _pump()
    assert not dlg.isVisible(), '点确定后窗口未关闭'
    import obj_options as oo
    assert int(oo.get_building_options(doc, dlg._cur_opt['base'])['hp']) == hp_new

    print('PASS QT 选项窗口布局自检：无残留重影 / 右侧留白≥35px / 两框右缘对齐 / 拉宽不漂移 / 内存写入正常')
    return 0


if __name__ == '__main__':
    sys.exit(main())
