# -*- coding: utf-8 -*-
"""Qt 地图工具栏「删除该格单位 / 删除建筑」按钮真实点击自检（2027-01-03 玩家报「点删除无反应，包括建筑」）。

根因回归保障：
  旧逻辑左键点对象只进 move_obj 不更新 sel_cell，删除按钮只查旧 sel_cell ⇒ 确认框都不弹、只在状态栏写小字。
  本自检走真实链路：QTest 鼠标点击画布上的要塞/建筑 → QTest 鼠标点击工具栏删除按钮 → 断言确认框弹出、
  目标（及要塞内乘客）真正删除、Ctrl+Z 一次完整撤回。
"""
import hashlib
import os
import sys
import time

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.join(_HERE, 'core')
for p in (_HERE, _CORE):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
from PySide6.QtGui import QFont, QMouseEvent
from PySide6.QtCore import Qt, QPointF, QEvent
from PySide6.QtTest import QTest

popup_log = []
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: (popup_log.append(('crit', str(a[1]), str(a[2]))), QMessageBox.Ok)[1])
QMessageBox.question = staticmethod(lambda *a, **k: (popup_log.append(('question', str(a[1]), str(a[2]))), QMessageBox.Yes)[1])

app = QApplication([])
app.setFont(QFont('Microsoft YaHei UI', 10))
from qt_ui.theme import global_qss
app.setStyle('Fusion')
app.setStyleSheet(global_qss())
from qt_ui.main_window import MainWindow

PASS = 0
FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  [PASS]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


def pump(ms=60):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.008)


def click_canvas_at_cell(canvas, x, y):
    pos = QPointF(*canvas.world_to_view(*pg.engine.cell_center(x, y)))
    canvas.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, pos, QPointF(0, 0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    canvas.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, pos, QPointF(0, 0), Qt.LeftButton, Qt.NoButton, Qt.NoModifier))


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


src = r'E:\YURI\SAVE07CF.SAV'
if not os.path.isfile(src):
    print('SKIP: 样本不存在')
    sys.exit(0)
sha0 = sha256(src)

win = MainWindow()
win.resize(1500, 900)
win.show()
win.session.load(src)
win._on_load_ok(win.session)
win.switch_page('map')
pg = win.page_map
canvas = pg.canvas

t0 = time.time()
while time.time() - t0 < 90 and pg.engine is None:
    app.processEvents()
    time.sleep(0.1)
pump(200)

# 找到工具栏真实的「删除该格单位」和「删除建筑」按钮
btn_del_u = next((b for b in pg.tools.findChildren(QPushButton) if b.text() == '删除该格单位'), None)
btn_del_b = next((b for b in pg.tools.findChildren(QPushButton) if b.text() == '删除建筑'), None)
check(btn_del_u is not None and btn_del_b is not None, '找到工具栏真实删除按钮实例')

d = win.session.doc
# ---------- A. 点要塞 → 真实点击「删除该格单位」按钮 ----------
bfrt = next(u for u in d.unit_records() if u['type'] == 'BFRT' and u['x'] == 272 and u['y'] == 125)
n_u0 = len(d.unit_records())
click_canvas_at_cell(canvas, bfrt['x'], bfrt['y'])
pump(30)
check(pg.mode == 'browse' and pg._move_target is None and pg.selected_unit is not None
      and pg.sel_cell == (bfrt['x'], bfrt['y']),
      '左键单击要塞只选中不粘鼠标（mode=browse），sel_cell 同步为 (%d,%d)' % pg.sel_cell)

popup_log.clear()
pg.sel_cell_backup = pg.sel_cell
# 模拟鼠标移到工具栏按钮上（画布 hover_cell 清空，复刻玩家移开鼠标点工具栏的情形）
canvas.hover_cell = None
QTest.mouseClick(btn_del_u, Qt.LeftButton)
pump(120)

u_after = d.unit_records()
n_u1 = len(u_after)
check(any(k[0] == 'question' and k[1] == '删除单位' for k in popup_log),
      '点击删除按钮弹出了删除确认框（不再静默无反应）')
# 要塞 + 5 个乘客共 6 台被删
check(n_u1 == n_u0 - 6, '要塞及车内 5 个乘客一并删除，单位数 %d → %d（预期减 6）' % (n_u0, n_u1))
check(pg.mode != 'move_obj' and pg._move_target is None, '删除后自动退出手持状态，无幽灵对象粘鼠标')

win.undo_last()
pump(50)
check(len(d.unit_records()) == n_u0 and not any(b.get('key') == bfrt['key'] for b in []),
      '按 Ctrl+Z 撤回删除，6 个单位完整回来')

# ---------- B. 点建筑 → 真实点击「删除建筑」按钮 ----------
n_b0 = len(d.buildings())
b0 = None
hit_pos = None
# 找一栋鼠标确实能点中其本体的建筑（hit_test_view 命中 bld 且 base 匹配）
for cand_b in (d.buildings() or []):
    if cand_b.get('x') is None:
        continue
    fw, fh = pg.foundation(cand_b.get('type'))
    for dx in range(fw):
        for dy in range(fh):
            cx_, cy_ = pg.engine.cell_center(int(cand_b['x']) + dx, int(cand_b['y']) + dy)
            vp = QPointF(*canvas.world_to_view(cx_, cy_))
            h = pg.hit_test_view(vp)
            if h and h[0] in ('bld', 'building') and h[1].get('base') == cand_b.get('base'):
                b0 = cand_b
                hit_pos = QPointF(*canvas.world_to_view(cx_, cy_))
                break
        if b0 is not None:
            break
    if b0 is not None:
        break
assert b0 is not None and hit_pos is not None, '未找到可点选的建筑位置'
canvas.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, hit_pos, QPointF(0, 0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
canvas.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, hit_pos, QPointF(0, 0), Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
pump(30)
check(pg.selected_bld is not None and pg.selected_bld.get('base') == b0['base'], '模拟单击已选中目标建筑本体')
popup_log.clear()
canvas.hover_cell = None
QTest.mouseClick(btn_del_b, Qt.LeftButton)
pump(120)
n_b1 = len(d.buildings())
check(any(k[0] == 'question' and k[1] == '删除建筑' for k in popup_log),
      '点击「删除建筑」按钮弹出了确认框（不再静默无反应）')
check(n_b1 == n_b0 - 1, '选中建筑已被真正删除（建筑数 %d → %d）' % (n_b0, n_b1))

win.undo_last()
pump(50)
check(len(d.buildings()) == n_b0, '按 Ctrl+Z 撤回删除建筑，建筑恢复原数')

# 连点两次删除按钮（第二次已无手持对象）不崩、不抛异常
pg.cancel_move(silent=True)
pg.selected_unit = None
pg.selected_bld = None
pg.sel_cell = (0, 0)
canvas.hover_cell = None
popup_log.clear()
pg.delete_units_at_sel()
pg.delete_bld_at_sel()
check(not any(k[0] == 'crit' for k in popup_log), '空目标时重复点击删除不报错（优雅提示）')
check(sha256(src) == sha0, '原档 SHA256 首尾不变')

print('\n==== 删除按钮自检结果：PASS %d / FAIL %d ====' % (PASS, FAIL))
app.exit(0)
os._exit(1 if FAIL else 0)
