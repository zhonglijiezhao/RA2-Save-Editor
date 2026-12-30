# -*- coding: utf-8 -*-
"""自检：AI 三大件弹窗（特遣部队 / 动作脚本 / 作战小队）底部按钮不被裁、不被压扁。

背景：玩家 2026-12-30 截图反馈「新建特遣部队的窗口略小 取消和确定显示不全」。
根因：`body.pack(fill='both', expand=True)` 先 pack 先切 reqheight，底部按钮栏最后 pack
只剩残余高度被切掉。修法：底部固定栏 side='bottom' 先 pack，body 最后 pack，并加 _fit_modal。

本自检对三个弹窗各验两种状态：
  A. 默认打开尺寸：所有按钮完整落在窗口客户区内、高度 ≥ 24px；
  B. 强制拉小到 340px 客户区高度：底部按钮依然完整可见（只缩中间列表）。
并输出「特遣部队」默认尺寸截图（PrintWindow 整窗）。

跑法：D:/py/python.exe _selftest_dlg_fit.py
"""
import importlib.util
import io
import os
import sys
import tkinter as tk

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('sedgui', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import _win_shot

OK = FAIL = 0


def ck(cond, msg, extra=''):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s   %s' % (msg, extra))


def all_buttons(w):
    out = []

    def walk(x):
        for c in x.winfo_children():
            if isinstance(c, tk.Button) or c.winfo_class() == 'TButton':
                out.append(c)
            walk(c)
    walk(w)
    return out


SAV = None
try:
    from _paths import find_sav
    SAV = find_sav('SAVE5AF1.SAV')
except Exception:
    pass

app = m.App()
app.geometry('1280x860+40+40')
app.update()
if SAV and os.path.exists(SAV):
    from editor_core import SaveDoc
    app._set_doc(SaveDoc(SAV))
    print('样本存档：%s' % SAV)
else:
    print('（未找到 SAVE5AF1.SAV：作战小队弹窗若需存档则跳过）')


def check_dlg(label, title, opener, shot_name=None):
    holder = {'w': None}

    def inspect_step(step):
        wins = [x for x in app.winfo_children()
                if isinstance(x, tk.Toplevel) and x.winfo_exists() and x.title() == title]
        if not wins:
            if step < 10:
                app.after(150, lambda: inspect_step(0))
            else:
                ck(False, '%s：找不到弹窗 %r' % (label, title))
            return
        w = wins[-1]
        holder['w'] = w
        app.update()
        w.update_idletasks()
        if step == 0:
            wh = w.winfo_height()
            btns = all_buttons(w)
            bad = [(b.cget('text'), b.winfo_rooty() + b.winfo_height() - (w.winfo_rooty() + wh),
                    b.winfo_height()) for b in btns
                   if not b.winfo_ismapped() or b.winfo_height() < 24
                   or b.winfo_rooty() + b.winfo_height() > w.winfo_rooty() + wh - 2]
            ck(bool(btns) and not bad,
               '%s 默认高度 %dpx：%d 个按钮全部完整可见（未被底边裁切/压扁）' % (label, wh, len(btns)),
               '异常按钮(文字,超出底边px,高度)=%r' % bad)
            if shot_name:
                try:
                    found = _win_shot.find(title)
                    hwnd = next((h for h, t in found if t == title), found[0][0] if found else None)
                    if hwnd:
                        _win_shot.shot(hwnd, os.path.join(HERE, shot_name))
                        print('  截图已存：%s' % shot_name)
                except Exception as e:
                    print('  （截图失败：%s）' % e)
            # 强制拉小窗口（minsize 下限以内取 340）
            w.geometry('%dx340' % max(w.winfo_width(), 500))
            app.after(200, lambda: inspect_step(1))
            return
        if step == 1:
            wh = w.winfo_height()
            btns = all_buttons(w)
            bad = [(b.cget('text'), b.winfo_height()) for b in btns
                   if not b.winfo_ismapped() or b.winfo_height() < 24
                   or b.winfo_rooty() + b.winfo_height() > w.winfo_rooty() + wh - 2]
            ck(bool(btns) and not bad,
               '%s 强制拉到客户区高 %dpx：底部按钮仍完整可见' % (label, wh), repr(bad))
            w.destroy()

    app.after(250, lambda: inspect_step(0))
    opener()
    app.update()


print('\n[1] 特遣部队弹窗')
check_dlg('特遣部队', '特遣部队', lambda: app._dlg_tf(), '_shot_tf_dlg_fixed.png')
print('\n[2] 动作脚本弹窗')
check_dlg('动作脚本', '动作脚本', lambda: app._dlg_script())
if app.doc is not None:
    print('\n[3] 作战小队弹窗')
    check_dlg('作战小队', '作战小队', lambda: app._dlg_team(new=True))

app.destroy()
print('\n结果：PASS %d / FAIL %d' % (OK, FAIL))
raise SystemExit(1 if FAIL else 0)
