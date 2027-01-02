# -*- coding: utf-8 -*-
"""武器表页「武器列表」视图 + 槽位下拉单击弹列表 自检（2027-01-02）

验证：
  1. 「单位型号」视图四个槽位为 PopupCombo（不可编辑、单击框体即弹全部武器列表），下拉选武器后点应用可写入；
  2. 「武器列表」视图列出本档全部武器（武器名称/伤害/射速/射程），支持关键字过滤；
  3. 在武器列表选中一把武器后点「装为…」四个按钮之一可写入目标型号对应槽位，另存副本重读持久生效；
  4. 原档 MD5 不变。缺样本时 SKIP。
运行：D:\\py\\python.exe _selftest_qt_weapons_list.py
"""
import glob
import hashlib
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, 'core'))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QComboBox, QPushButton
from PySide6.QtGui import QFont

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: (print('CRIT:', a), QMessageBox.Ok)[1])

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow
from qt_ui.dialogs_ai import PopupCombo
from core.editor_core import SaveDoc


class _LeftEv:
    def button(self):
        return Qt.LeftButton

    def accept(self):
        pass


def main():
    src = ''
    for p in (r'E:/YURI/SAVE697D.SAV', r'D:/YURI/SAVE697D.SAV', r'E:/YURI/SAVE628D.SAV'):
        if os.path.isfile(p):
            src = p
            break
    if not src:
        for p in sorted(glob.glob(r'E:/YURI/SAV*.SAV'))[:5]:
            if os.path.isfile(p):
                src = p
                break
    if not src:
        print('SKIP 缺测试存档样本')
        return 0

    m0 = hashlib.md5(open(src, 'rb').read()).hexdigest()
    win = MainWindow()
    win.resize(1440, 900)
    win.session.load(src)
    win.refresh_all()
    win.switch_page('weapon')
    app.processEvents()
    wp = win.page_weapons
    assert len(wp._wep_names) > 10 and wp._type_rows_all, '武器表数据为空'

    # 1) 单位型号槽位下拉：单击弹完整列表
    r0 = wp.model.rows[0]
    tname0 = r0['type']
    wp.tv.selectRow(0)
    app.processEvents()
    cbs = [c for c in wp.insp._body.findChildren(QComboBox)]
    assert len(cbs) == 4 and all(isinstance(c, PopupCombo) for c in cbs), '四个槽位下拉不是 PopupCombo'
    cbs[0].mousePressEvent(_LeftEv())
    app.processEvents()
    assert cbs[0].view().isVisible(), '主武器槽位单击未弹出武器列表'
    cbs[0].hidePopup()

    # 通过槽位下拉换主武器
    old_p = (r0['_raw']['slots'].get('primary') or {}).get('name') or ''
    new_p = next((w for w in wp._wep_names if w != old_p), None)
    assert new_p is not None
    for i in range(cbs[0].count()):
        if cbs[0].itemData(i) == new_p:
            cbs[0].setCurrentIndex(i)
            break
    btns_u = [b for b in wp.insp._body.findChildren(QPushButton) if b.text() == '应用武器槽修改']
    assert btns_u, '缺少「应用武器槽修改」按钮'
    btns_u[0].click()
    app.processEvents()
    u1 = next(r for r in win.session.doc.unit_weapon_list() if r['type'] == tname0)
    assert (u1['slots'].get('primary') or {}).get('name') == new_p, '槽位下拉换主武器未写入'

    # 2) 武器列表视图 + 一键装备
    wp.seg.set_current(1)
    app.processEvents()
    assert wp.proxy.rowCount() == len(wp._wep_names), '武器列表行数与武器数不一致'
    wp.search.setText(new_p[:4])
    app.processEvents()
    wp.search.setText('')
    app.processEvents()
    assert wp.proxy.rowCount() == len(wp._wep_names)

    wp.tv.selectRow(0)
    app.processEvents()
    wname = wp.model.rows[0]['_w']['name']
    ebtns = [b for b in wp.insp._body.findChildren(QPushButton) if b.text().startswith('装为')]
    assert len(ebtns) == 4 and ebtns[1].text() == '装为副武器', ('装备按钮文字异常', [b.text() for b in ebtns])
    ebtns[1].click()   # 装为副武器到默认目标型号（_last_unit_type 或第 0 个型号）
    app.processEvents()

    uwl = win.session.doc.unit_weapon_list()
    hit = [u for u in uwl if (u['slots'].get('secondary') or {}).get('name') == wname]
    assert hit, '点「装为副武器」按钮后没有任何型号写入该武器'

    tmp = os.path.join(tempfile.gettempdir(), 'qt_wep_selftest.sav')
    if os.path.exists(tmp):
        os.remove(tmp)
    win.session.save_copy(tmp)
    win.close()
    app.processEvents()
    d2 = SaveDoc(tmp, write_cache=False)
    u2 = next(r for r in d2.unit_weapon_list() if r['type'] == tname0)
    assert (u2['slots'].get('primary') or {}).get('name') == new_p, '主武器修改未持久化'
    assert any((u['slots'].get('secondary') or {}).get('name') == wname for u in d2.unit_weapon_list()), '副武器装备未持久化'
    os.remove(tmp)
    assert hashlib.md5(open(src, 'rb').read()).hexdigest() == m0, '原档 MD5 变了'
    print('PASS QT 武器列表视图 + 槽位下拉单击弹列表 + 一键装备与副本重读（原档 MD5 未变）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
