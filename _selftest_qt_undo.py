# -*- coding: utf-8 -*-
"""Qt 界面撤销/重做交互自检（真实 QTest 键盘/鼠标事件）。

覆盖：
  · Ctrl+Z 撤回、Ctrl+Y 重做、顶栏「撤回/重做」按钮点击；
  · 一次按钮点击里多个 doc 写入被按钮分组自动合并为 1 条历史，相邻点击不串组；
  · 焦点在 QLineEdit 打字时按 Ctrl+Z 只撤文字、绝不动存档；
  · 模态对话框打开期间按 Ctrl+Z 不撤背后主窗口存档；
  · 撤回后 session 缓存（_houses/_trig_rows/_obj_rows）同步重建、dirty 胶囊正确恢复；
  · 刷兵 spawn_units(n=2) 一次撤回两个单位全消失；原档 SHA256 首尾不变。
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

from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QLineEdit, QDialog, QVBoxLayout
from PySide6.QtGui import QFont
from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtTest import QTest

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

app = QApplication([])
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyle('Fusion')
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow, pick_default_sample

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


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


src = pick_default_sample()
if not src:
    print('SKIP: 无样本存档')
    sys.exit(0)
sha0 = sha256(src)
print('样本：', src)

win = MainWindow()
win.resize(1380, 880)
win.show()
win.session.load(src)
win._on_load_ok(win.session)
pump(120)

doc = win.session.doc
mgr = win._ensure_undo()
check(mgr is not None and not win.b_undo.isEnabled(), '加载完成后撤销栈清空、撤回按钮禁用')
p0 = bytes(doc.plain)
m0 = doc.get_money()

# 1. Ctrl+Z / Ctrl+Y 全局快捷键（焦点在非文本控件上）
win.b_save_tb.setFocus()
pump(20)
doc.set_money(m0 + 5000)
win.mark_dirty()
check(mgr.can_undo() and win.b_undo.isEnabled(), '写操作后顶栏撤回按钮自动启用')
QTest.keyClick(win, Qt.Key_Z, Qt.ControlModifier)
pump(30)
check(doc.get_money() == m0 and bytes(doc.plain) == p0, '按 Ctrl+Z 后金钱与明文逐字节回到初始')
check(not win.session.dirty and '已加载' in win.pill_lbl.text(), '撤回到原档状态后 dirty 标志与胶囊恢复「已加载」')
QTest.keyClick(win, Qt.Key_Y, Qt.ControlModifier)
pump(30)
check(doc.get_money() == m0 + 5000 and '未保存修改' in win.pill_lbl.text(), '按 Ctrl+Y 重做恢复金钱与未保存标识')
# Ctrl+Shift+Z 也测一次重做
QTest.keyClick(win, Qt.Key_Z, Qt.ControlModifier)  # 先撤掉
pump(20)
QTest.keyClick(win, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
pump(20)
check(doc.get_money() == m0 + 5000, 'Ctrl+Shift+Z 同样可重做')

# 2. 文本框避让：QLineEdit 打字时 Ctrl+Z 只撤文字
ed = QLineEdit(win)
ed.setWindowFlags(Qt.Window)
ed.move(50, 50)
ed.show()
ed.raise_()
ed.activateWindow()
ed.setFocus(Qt.ActiveWindowFocusReason)
pump(60)
check(QApplication.focusWidget() is ed, '焦点已落在测试 QLineEdit 上')
ed.insert('测试文字ABC')
pump(20)
txt_before = ed.text()
QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
pump(30)
check(doc.get_money() == m0 + 5000, '焦点在输入框时按 Ctrl+Z 不会撤回存档金钱')
check(ed.text() != txt_before, '输入框自身的文字被 Ctrl+Z 正常撤回')
ed.close()
ed.deleteLater()
win.b_save_tb.setFocus()
pump(20)

# 3. 按钮自动分组：一次点击里两次写只记 1 条历史，两次相邻点击不串组
btn1 = QPushButton('确定', win)
btn1.setGeometry(60, 60, 120, 36)
btn1.show()
btn1.raise_()


def multi_write():
    d = win.session.doc
    d.set_money(d.get_money() + 100)
    d.set_house_money('Americans', 22222)


btn1.clicked.connect(multi_write)
pump(20)
before_btn1_cnt = mgr.undo_count()
plain_before_btn1 = bytes(doc.plain)
QTest.mouseClick(btn1, Qt.LeftButton)
pump(40)
after_btn1_cnt = mgr.undo_count()
check(after_btn1_cnt == before_btn1_cnt + 1, '一次按钮点击内多次写入合并为 1 条历史（增量 %d）' % (after_btn1_cnt - before_btn1_cnt))
lbl_b1 = mgr.undo_label()
check(lbl_b1 != '确定', '泛用按钮文字「确定」被替换为具体标签：%r' % lbl_b1)

btn2 = QPushButton('改钱按钮', btn1.parentWidget())
btn2.setGeometry(200, 60, 120, 36)
btn2.show()
btn2.raise_()
btn2.clicked.connect(lambda _=False: win.session.doc.set_money(777777))
QTest.mouseClick(btn2, Qt.LeftButton)
pump(40)
check(mgr.undo_count() == after_btn1_cnt + 1 and win.session.doc.get_money() == 777777, '第二次按钮点击独立成组（不串组）')

# 撤回第二次按钮（win 顶栏按钮点击）
QTest.mouseClick(win.b_undo, Qt.LeftButton)
pump(30)
check(win.session.doc.get_money() != 777777, '点击顶栏「撤回」按钮撤销最近一次写操作')
# 再撤第一次按钮：金额 22222 与 +100 一起撤回
QTest.keyClick(win, Qt.Key_Z, Qt.ControlModifier)
pump(30)
check(bytes(doc.plain) == plain_before_btn1, '一次 Ctrl+Z 完整撤回第一次按钮里的全部写入')
btn1.close()
btn2.close()

# 4. 模态对话框打开期间 Ctrl+Z 不撤背后存档
win.b_save_tb.setFocus()
pump(20)
plain_pre_modal = bytes(doc.plain)
cnt_pre_modal = mgr.undo_count()
dlg = QDialog(win)
dlg.setModal(True)
dlg.setWindowTitle('测试模态框')
lay = QVBoxLayout(dlg)
b_in_dlg = QPushButton('框内按钮', dlg)
lay.addWidget(b_in_dlg)
dlg.resize(260, 120)


def _press_z_in_modal():
    win.b_save_tb.setFocus()  # 即使把焦点放到主窗口非文本控件（极端场景）也不该误撤
    QApplication.sendEvent(win, _make_key_z())


def _make_key_z():
    from PySide6.QtGui import QKeyEvent
    return QKeyEvent(QEvent.KeyPress, Qt.Key_Z, Qt.ControlModifier)


QTimer.singleShot(150, _press_z_in_modal)
QTimer.singleShot(320, dlg.accept)
dlg.exec()
pump(20)
check(bytes(doc.plain) == plain_pre_modal and mgr.undo_count() == cnt_pre_modal, '模态对话框存在期间按 Ctrl+Z 不改动背后存档')
check('请先关闭当前对话框' in win.status_lbl.text(), '状态栏给出「请先关闭当前对话框」提示')

# 5. session.set_house_money 合并组 + 撤回后 session 缓存重建
h_a = next(h for h in doc.houses() if h['short'] == 'Americans')
old_am = int(h_a['money'])
win.session.set_house_money('Americans', old_am + 4321)
win.mark_dirty()
check(int(next(h for h in win.session.houses() if h['short'] == 'Americans')['money']) == old_am + 4321,
      'session.set_house_money 后 session.houses() 已同步新值')
# 记录一次 undo 撤回它（标签为修改金钱）
cnt_s = mgr.undo_count()
win.undo_last()
pump(20)
check(int(next(h for h in win.session.houses() if h['short'] == 'Americans')['money']) == old_am,
      '撤回后重建 session 缓存，session.houses() 读回旧金额')
check(mgr.undo_count() == cnt_s - 1, 'session.set_house_money 的两次底层写只合并为 1 条历史')

# 6. 刷兵 n=2 一次撤回两个单位全消失
n_u0 = len(doc.unit_records())
ok_c, err_s, placed = win.session.spawn_units('E1', 'Americans', 0, 128, 128, n=2, auto_nudge=True)
win.mark_dirty()
if ok_c == 2:
    check(len(doc.unit_records()) == n_u0 + 2, '刷兵 n=2 单位数 +2')
    win.undo_last()
    pump(20)
    check(len(doc.unit_records()) == n_u0, '一次撤回后刚刷的 2 个单位全部消失')
else:
    print('  [INFO] 刷兵环境放不下 2 个（%s），跳过该断言' % err_s)

check(sha256(src) == sha0, '原存档 SHA256 首尾完全一致')
print('\n==== Qt undo 自检结果：PASS %d / FAIL %d ====' % (PASS, FAIL))
# 显式退出，避免 offscreen 后台地图渲染线程在解释器退出阶段告警
app.exit(0)
os._exit(1 if FAIL else 0)
