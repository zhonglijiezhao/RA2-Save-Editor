# -*- coding: utf-8 -*-
"""Qt 左侧栏「清除无坐标单位」自检（2027-01-02）

验证：
  1. 未打开存档时点击 → 只提示，不崩不改；
  2. 左侧栏按钮存在、不占导航互斥组、不可勾选；在其它页签时点击不抢导航选中态；
  3. 确认框选「否」→ 不改动；选「是」→ 无坐标单位归零、有坐标单位/建筑/触发数不变；
  4. 已干净的档再点 → 不再弹确认框，只提示干净；
  5. 另存副本重读后仍无无坐标单位、数量一致；原档 MD5 不变。缺样本时 SKIP。
运行：D:\\py\\python.exe _selftest_qt_limbo_clean.py
"""
import glob
import hashlib
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, 'core'))

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QFont

def _strict(ret, rec=None):
    """mock QMessageBox 静态方法：同时拦住 PySide6 不支持的 `parent=` 关键字（实机踩过）。"""
    def _f(*a, **k):
        assert 'parent' not in k, 'QMessageBox 静态方法不支持 parent= 关键字：%r' % (k,)
        if rec is not None:
            rec.append(a)
        return ret
    return staticmethod(_f)


QMessageBox.information = _strict(QMessageBox.Ok)
QMessageBox.warning = _strict(QMessageBox.Ok)
QMessageBox.critical = staticmethod(
    lambda *a, **k: (_ for _ in ()).throw(AssertionError('CRIT: %r' % (a,))))

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow
from core.editor_core import SaveDoc
from core import limbo_clean


def pick_sample():
    """优先取已知含大量无坐标单位的真实档；否则动态找一份含 noc 的档。"""
    for p in (r'C:/Users/zhao5/Downloads/SAVE5BC2.SAV',
              r'C:/Users/zhao5/Downloads/SAVE4D92.SAV',
              r'D:/YURI/SAVE5BC2.SAV'):
        if os.path.isfile(p):
            return p
    cands = []
    for d in (r'C:/Users/zhao5/Downloads', 'E:/YURI', 'D:/YURI'):
        if os.path.isdir(d):
            cands.extend(os.path.join(d, f) for f in sorted(os.listdir(d))
                         if f.upper().endswith('.SAV') and f.upper().startswith('SAVE'))
    for p in cands[:12]:
        try:
            dd = SaveDoc(p, write_cache=False)
            if any(r.get('pos_src') == 'none' for r in dd.unit_records()):
                return p
        except Exception:
            continue
    return ''


def main():
    src = pick_sample()
    if not src:
        print('SKIP 没有找到含无坐标单位的测试存档样本')
        return 0
    m0 = hashlib.md5(open(src, 'rb').read()).hexdigest()

    # 1) 未打开存档
    win = MainWindow()
    win.resize(1440, 900)
    shown = []
    orig_info = QMessageBox.information
    QMessageBox.information = _strict(QMessageBox.Ok, shown)
    assert win.clear_limbo_units_action() is False and shown, '未打开存档应只提示并返回 False'
    QMessageBox.information = orig_info

    # 加载样本
    win.session.load(src)
    win.refresh_all()
    app.processEvents()
    d = win.session.doc
    info0 = limbo_clean.scan(d)
    assert info0['count'] > 0, '测试样本里没有无坐标单位：' + src
    keep0 = len(info0['total_units']) if isinstance(info0['total_units'], (list, tuple)) \
        else info0['total_units'] - info0['count']
    b0 = len(d.buildings())
    ev0 = len(d.events())
    ac0 = len(d.actions())

    # 2) 左侧栏按钮静态属性
    bl = getattr(win, 'b_limbo', None)
    assert bl is not None and bl.text() == '清除无坐标单位', '左侧栏没有「清除无坐标单位」按钮'
    assert bl not in win._nav_group.buttons(), '无坐标单位按钮不应混进导航互斥组'
    assert not bl.isCheckable(), '无坐标单位是动作按钮，不应可勾选'

    # 切到别的页签，验证点击不抢导航高亮
    win.switch_page('overview')
    app.processEvents()

    # 3) 取消分支：不改动
    QMessageBox.question = _strict(QMessageBox.No)
    assert win.clear_limbo_units_action() is False
    assert limbo_clean.scan(d)['count'] == info0['count'], '取消后不应改动'
    assert '取消' in win.status_lbl.text()

    # 4) 确认分支（走按钮 click 的真实信号）
    asked = []
    QMessageBox.question = _strict(QMessageBox.Yes, asked)
    infos = []
    QMessageBox.information = _strict(QMessageBox.Ok, infos)
    bl.click()
    app.processEvents()
    assert len(asked) == 1, '应弹一次确认框'
    info1 = limbo_clean.scan(d)
    assert info1['count'] == 0, '确认后无坐标单位未归零：%d' % info1['count']
    assert info1['total_units'] == keep0, (info1['total_units'], keep0)
    assert len(d.buildings()) == b0 and len(d.events()) == ev0 and len(d.actions()) == ac0, \
        '建筑/事件/动作数不应变化'
    assert win.session.dirty and '未保存' in win.pill_lbl.text(), '清理后应标记为有未保存修改'
    assert win._nav_buttons['overview'].isChecked() and not bl.isChecked(), '导航选中态被抢走'
    assert '已清除' in win.status_lbl.text(), win.status_lbl.text()
    assert infos and '无坐标' in infos[-1][1] + infos[-1][2], '完成后应弹结果汇总'

    # 5) 已干净的档再点：不再弹确认框，只提示干净
    asked2 = []
    QMessageBox.question = _strict(QMessageBox.Yes, asked2)
    infos2 = []
    QMessageBox.information = _strict(QMessageBox.Ok, infos2)
    bl.click()
    app.processEvents()
    assert not asked2, '已经干净的档不应再弹确认框'
    assert infos2 and '干净' in infos2[-1][1] + infos2[-1][2], '应提示干净'

    # 6) 另存副本重读生效
    tmp = os.path.join(tempfile.gettempdir(), 'qt_limbo_clean_selftest.SAV')
    if os.path.exists(tmp):
        os.remove(tmp)
    win.session.save_copy(tmp)
    win.close()
    app.processEvents()
    d2 = SaveDoc(tmp, write_cache=False)
    recs2 = d2.unit_records()
    assert not [r for r in recs2 if r.get('pos_src') == 'none'], '重读副本仍有没坐标单位'
    assert len(recs2) == keep0, (len(recs2), keep0)
    assert len(d2.buildings()) == b0 and len(d2.events()) == ev0 and len(d2.actions()) == ac0
    os.remove(tmp)
    assert hashlib.md5(open(src, 'rb').read()).hexdigest() == m0, '原档 MD5 变了'
    print('PASS Qt 左侧栏「清除无坐标单位」（%s：删 %d 个，副本重读生效，原档未动）'
          % (os.path.basename(src), info0['count']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
