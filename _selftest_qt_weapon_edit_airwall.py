# -*- coding: utf-8 -*-
"""Qt 武器列表「参数与克制表修改」+ 左侧栏「清除空气墙」自检（2027-01-02）

验证：
  1. 武器列表右侧可编辑伤害/射速/射程，点「应用数值」写入定长字段，刷新后仍选中同一把武器；
  2. 「按 rules 还原」先填 rules 值（不直接落内存），再点「应用数值」后写入；
  3. 与官方原版不同的武器显示 ★，勾选「只看 ≠原版」能筛出刚改的武器；
  4. 弹头克制表 11 项可写：既测常规弹头，也测不在本机 rules 名字表里的 mod 弹头（按档内 +0x88 指针定位）；
  5. 左侧栏「清除空气墙」按钮存在且不占导航选中态；确认后清掉全部空气墙、取消不改、干净时提示；
  6. 所有修改另存副本重读后持久生效，原档 MD5 始终不变。缺样本时 SKIP。
运行：D:\\py\\python.exe _selftest_qt_weapon_edit_airwall.py
"""
import glob
import hashlib
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, 'core'))

from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QLabel
from PySide6.QtGui import QFont

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError('CRIT: %r' % (a,))))

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow
from qt_ui.pagekit import select_model_row
from core.editor_core import SaveDoc


def pick_sample():
    for p in (r'E:/YURI/SAVE697D.SAV', r'D:/YURI/SAVE697D.SAV', r'E:/YURI/SAVE628D.SAV'):
        if os.path.isfile(p):
            return p
    for p in sorted(glob.glob(r'E:/YURI/SAV*.SAV'))[:10]:
        if os.path.isfile(p):
            return p
    return ''


def select_wep(wp, name):
    for sr, r in enumerate(wp.model.rows):
        if r.get('wname') == name:
            select_model_row(wp.tv, wp.model, wp.proxy, sr)
            app.processEvents()
            return True
    return False


def click_btn(body, text):
    btns = [b for b in body.findChildren(QPushButton) if b.text() == text]
    assert btns, '找不到按钮：' + text
    btns[0].click()
    app.processEvents()


def main():
    src = pick_sample()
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
    d = win.session.doc
    wp = win.page_weapons

    # 0) 左侧栏按钮静态属性
    baw = getattr(win, 'b_airwall', None)
    assert baw is not None and baw.text() == '清除空气墙'
    assert baw not in win._nav_group.buttons(), '空气墙按钮不应混进导航互斥组'
    assert not baw.isCheckable(), '空气墙是动作按钮，不应可勾选'

    # 进入武器列表视图
    wp.seg.set_current(1)
    app.processEvents()
    assert wp.proxy.rowCount() == len(wp._wep_rows) and wp.proxy.rowCount() > 10

    rules = SaveDoc._rules_all() or {}
    # 挑一把 rules 有定义、射程为正、原版一致的武器做数值测试（避免被原版 Mod 干扰断言）
    cand = None
    for r in wp._wep_rows:
        nm = r['wname']
        kv = rules.get(nm) or {}
        if kv.get('Damage') and kv.get('ROF') and kv.get('Range') and float(r['_w']['range_cells']) > 0:
            if not r['_diff']:
                cand = nm
                break
    if cand is None:
        cand = next(r['wname'] for r in wp._wep_rows if r['_w']['range_cells'] > 0)
    assert select_wep(wp, cand), '选不中测试武器 ' + cand
    assert wp.w_dmg_edit is not None and wp.w_rof_edit is not None and wp.w_rng_edit is not None
    assert len(wp.verse_edits) == 11, '克制表应有 11 项'

    # 1) 改数值（伤害 +37、射速改为合法新值、射程改为 12.5 格）
    w0 = d._find_weapon(cand)
    new_dmg = int(w0['damage']) + 37
    new_rof = int(w0['rof']) + 3 if int(w0['rof']) < 1900 else int(w0['rof']) - 3
    wp.w_dmg_edit.setText(str(new_dmg))
    wp.w_rof_edit.setText(str(new_rof))
    wp.w_rng_edit.setText('12.5')
    click_btn(wp.insp._body, '应用数值')

    w1 = d._find_weapon(cand)
    assert (w1['damage'], w1['rof']) == (new_dmg, new_rof), (w1, (new_dmg, new_rof))
    assert abs(w1['range_cells'] - 12.5) < 1e-6, w1['range_cells']
    assert wp._cur_wep == cand and wp.selected_row()['wname'] == cand, '刷新后没有保持选中同一把武器'
    assert '已改' in wp.w_stats_msg.text(), wp.w_stats_msg.text()
    assert win.session.dirty and '未保存' in win.pill_lbl.text()

    # 列表里 ★ 与只看 ≠原版
    row_now = next(r for r in wp._wep_rows if r['wname'] == cand)
    assert row_now['wlabel'].startswith('★') and row_now['_diff'], row_now['wlabel']
    wp.chk_diff.setChecked(True)
    app.processEvents()
    assert any(r['wname'] == cand for r in wp.model.rows), '只看 ≠原版 没筛出刚改的武器'
    wp.chk_diff.setChecked(False)
    wp.search.setText('')
    app.processEvents()

    # 2) 按 rules 还原：先只填输入框，再点应用才写
    kr = rules.get(cand)
    assert kr and kr.get('Damage'), '测试武器在 rules 里没有定义，换一把重试'
    wp.chk_diff.setChecked(True)
    wp.chk_diff.setChecked(False)
    assert select_wep(wp, cand)
    click_btn(wp.insp._body, '按 rules 还原')
    assert wp.w_dmg_edit.text() == str(kr['Damage']), (wp.w_dmg_edit.text(), kr['Damage'])
    assert d._find_weapon(cand)['damage'] == new_dmg, '按 rules 还原不该直接写内存'
    click_btn(wp.insp._body, '应用数值')
    w2 = d._find_weapon(cand)
    assert w2['damage'] == int(float(kr['Damage'])) and w2['rof'] == int(float(kr['ROF'])), w2
    assert abs(w2['range_cells'] - float(kr['Range'])) < 1e-6, w2['range_cells']

    # 3) 弹头克制表：常规武器 + mod 弹头（不在 warhead_objects 名字表里、但按指针能定位）
    mod_target = None
    wh_in_old = {x['name'] for x in d.warhead_objects()}
    for r in wp._wep_rows:
        nm = r['wname']
        whi = d.warhead_of_weapon(nm)
        if whi and whi['name'] not in wh_in_old:
            mod_target = (nm, whi['name'])
            break
    verse_cases = [cand]
    if mod_target:
        verse_cases.append(mod_target[0])
    expected_wh = {}
    for nm in verse_cases:
        assert select_wep(wp, nm), '选不中 ' + nm
        whi = d.warhead_of_weapon(nm)
        assert whi is not None
        old_v0 = whi['verses'][0]
        new_pct = 233 if abs(old_v0 - 2.33) > 0.01 else 187
        wp.verse_edits[0].setText(str(new_pct))
        wp.verse_edits[5].setText('66.5')
        click_btn(wp.insp._body, '应用克制表')
        whi2 = d.warhead_of_weapon(nm)
        assert abs(whi2['verses'][0] - new_pct / 100.0) < 1e-9, (nm, whi2['verses'][0])
        assert abs(whi2['verses'][5] - 0.665) < 1e-9, (nm, whi2['verses'][5])
        assert wp._cur_wep == nm, '应用克制表后丢失了选中武器'
        expected_wh[nm] = (whi['name'], new_pct / 100.0, 0.665)

    # 参数不合法时应弹错且不崩溃（替换 critical 捕获）
    caught = []
    QMessageBox.critical = staticmethod(lambda *a, **k: caught.append(a[2]))
    wp.w_rng_edit.setText('5.3')   # 不是 1/8 格整数倍
    assert wp.apply_weapon_stats(cand) is False and caught, '非法射程精度未拦截'
    wp.w_rng_edit.setText('5.5')

    # 4) 左侧栏空气墙：先验证「取消不改」
    assert wp._mode == 1
    win.switch_page('overview')   # 换一个页签，验证清完空气墙不抢导航选中态
    app.processEvents()
    n_slot, cells0 = d.air_wall_cells()
    assert n_slot > 0
    if cells0:
        orig_q = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
        ok_cancel = win.clear_air_walls_action()
        QMessageBox.question = orig_q
        assert ok_cancel is False and len(d.air_wall_cells()[1]) == len(cells0), '取消分支不应改动'

        # 再点一次并确认 Yes（用按钮 click() 走真实信号）
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        baw.click()
        app.processEvents()
        assert len(d.air_wall_cells()[1]) == 0, '确认后空气墙未清零'
        assert win._nav_buttons['overview'].isChecked() and not baw.isChecked(), '导航选中态被空气墙按钮抢走'
        # 干净分支再点一次：不弹确认、只提示干净
        asked = []
        def fake_q(*a, **k):
            asked.append(1)
            return QMessageBox.Yes
        QMessageBox.question = staticmethod(fake_q)
        baw.click()
        app.processEvents()
        assert not asked, '已经干净的档不应再弹确认框'

    # 5) 另存副本重读：数值 / 还原 / 克制表 / 空气墙全部持久生效，原档 MD5 不变
    # 把 cand 的伤害再改成唯一标记值，方便重读断言
    win.switch_page('weapon')
    wp.seg.set_current(1)
    assert select_wep(wp, cand)
    final_dmg = int(d._find_weapon(cand)['damage']) + 5
    wp.w_dmg_edit.setText(str(final_dmg))
    wp.w_rng_edit.setText('5.5')
    assert wp.apply_weapon_stats(cand) is True

    tmp = os.path.join(tempfile.gettempdir(), 'qt_wep_airwall_selftest.sav')
    if os.path.exists(tmp):
        os.remove(tmp)
    win.session.save_copy(tmp)
    win.close()
    app.processEvents()

    d2 = SaveDoc(tmp, write_cache=False)
    wf = d2._find_weapon(cand)
    assert wf['damage'] == final_dmg, (wf['damage'], final_dmg)
    assert abs(wf['range_cells'] - 5.5) < 1e-6, wf['range_cells']
    # 注：上面 5.3 被拦时 5.5 未点应用，这里单独验证一次 5.5 已写
    for nm, (whn, v0, v5) in expected_wh.items():
        whi = d2.warhead_of_weapon(nm)
        assert whi and whi['name'] == whn, (nm, whi)
        assert abs(whi['verses'][0] - v0) < 1e-9 and abs(whi['verses'][5] - v5) < 1e-9, (nm, whi['verses'][:6])
    if cells0:
        n2, c2 = d2.air_wall_cells()
        assert n2 > 0 and len(c2) == 0, ('副本里空气墙没清干净', len(c2))
    os.remove(tmp)
    assert hashlib.md5(open(src, 'rb').read()).hexdigest() == m0, '原档 MD5 变了'
    print('PASS Qt 武器列表数值/还原/过滤 + 常规与mod弹头克制表 + 左侧栏清除空气墙（副本重读生效，原档 MD5 未变）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
