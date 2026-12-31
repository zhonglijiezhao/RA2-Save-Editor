# -*- coding: utf-8 -*-
"""2026-12-31 审核修复 GUI 冒烟：行为 125 界面全链路 + 覆盖物小窗换档刷新。

运行：python _selftest_review_1231_ui.py
"""
import importlib.util
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('sedgui', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

OK = FAIL = 0


def chk(c, msg, extra=None):
    global OK, FAIL
    if c:
        OK += 1
        print('  [PASS] %s%s' % (msg, '' if extra is None else '  %r' % (extra,)))
    else:
        FAIL += 1
        print('  [FAIL] %s%s' % (msg, '' if extra is None else '  %r' % (extra,)))


SRC = r'E:/YURI/新建文件夹 (32)/SAVE4582.SAV'
if not os.path.isfile(SRC):
    print('（样本缺失，跳过）')
    sys.exit(0)

msgs = []
for n in ('showinfo', 'showwarning', 'showerror'):
    setattr(m.messagebox, n, (lambda n: (lambda *a, **k: msgs.append((n, str(a[:1])))))(n))

app = m.App()
app.withdraw()
ed = None
dlg = None
try:
    app.doc = m.SaveDoc(SRC)
    app._set_doc(app.doc)
    # 找一条带行为的触发
    sid = None
    for r in app.doc.records:
        if getattr(r, 'kind', '') == '触发' and len(app.doc.trigger_actions(r.sid)) >= 1:
            sid = r.sid
            break
    app.open_trigger_editor(sid)
    ed = [w for w in app.winfo_children() if isinstance(w, m.TriggerEditor)][-1]
    app.update()

    wps = sorted((app.doc.waypoints_save() or {}).keys())
    wp = wps[0] if wps else 1

    print('== 1. 125 在界面上的显示与参数组装 ==')
    ed.cb_ac.current(ed._ac_keys.index(125))
    ed._ac_type_changed()
    chk(ed.lbl_tech.cget('text') == '建筑型号', '选 125 时型号行标签 = 建筑型号')
    chk(bool(ed.row_tech.pack_info()), '125 显示型号框所在行')

    # 缺型号 / 缺路径点拦截
    ed.var_ac_tech.set('')
    ed.var_wp.set(str(wp))
    try:
        ed._ac_payload(125)
        chk(False, '缺型号应抛 ValueError')
    except ValueError:
        chk(True, '缺型号时 _ac_payload(125) 抛 ValueError')
    ed.var_ac_tech.set('CABHUT')
    ed.var_wp.set('')
    try:
        ed._ac_payload(125)
        chk(False, '缺路径点应抛 ValueError')
    except ValueError:
        chk(True, '缺路径点时 _ac_payload(125) 抛 ValueError')

    print('== 2. 界面真点「添加」→ 回写 +104 型号 → 选中回填 → 修改 ==')
    ed.var_ac_tech.set('CABHUT')
    ed.var_wp.set(str(wp))
    before = len(ed._det.get('actions') or [])
    n_err = sum(1 for x in msgs if x[0] == 'showerror')
    ed.add_action()
    n_err2 = sum(1 for x in msgs if x[0] == 'showerror')
    acts = app.doc.trigger_detail(sid)['actions']
    added = [a for a in acts if a['type'] == 125]
    chk(n_err2 == n_err and len(acts) == before + 1 and len(added) >= 1,
        'GUI add_action 成功且无报错弹窗', msgs[-1] if len(msgs) > n_err else '')
    a125 = added[-1] if added else None
    chk(a125 and a125.get('tech_name') == 'CABHUT', 'GUI 添加的 125 型号为 CABHUT',
        a125 and a125.get('tech_name'))

    if a125 is not None:
        # 在列表里找到该行为对应的行并选中
        cur_acts = ed._det['actions']
        row_idx = next(i for i, x in enumerate(cur_acts) if x['key'] == a125['key'])
        ed.tv_ac.selection_set(str(row_idx + 1))
        ed.tv_ac.focus(str(row_idx + 1))
        ed._ac_pick()
        chk(ed.var_ac_tech.get().split()[0] == 'CABHUT', '_ac_pick 型号框回填 CABHUT', ed.var_ac_tech.get())
        chk(ed.var_wp.get() == str(wp), '_ac_pick 路径点回填正确', ed.var_wp.get())
        ed.var_ac_tech.set('GAPILE')
        ed.apply_action()
        chk_msgs = [x for x in msgs if x[0] == 'showerror']
        after_a = next(x for x in app.doc.trigger_detail(sid)['actions'] if x['key'] == a125['key'])
        chk(not chk_msgs and after_a.get('tech_name') == 'GAPILE',
            'GUI apply_action 改型号为 GAPILE 生效', after_a.get('tech_name'))

    print('== 3. 覆盖物内嵌面板（不弹窗）与换档刷新 ==')
    import tkinter as _tk
    app.mv_state['sel'] = None
    panel = app.mv_open_terrain_dlg(cell=(50, 50))
    dlg = panel  # 统一交给 finally 清理（destroy Frame 在 app.destroy 前无副作用）
    chk(isinstance(panel, _tk.Misc) and not isinstance(panel, _tk.Toplevel) and panel.winfo_toplevel().winfo_id() == app.winfo_id(),
        '覆盖物面板内嵌在主窗口内（不是独立 Toplevel）')
    chk(not any(hasattr(panel, a) for a in ('var_x', 'var_y')),
        '「目标格 X/Y」坐标框已删除')
    chk(panel is not None and panel.cell == (50, 50), '面板直接跟随地图选中格 (50,50)', panel.cell if panel else None)
    chk(len(panel.cb_ov_type['values']) > 0 and len(panel.cb_tree_type['values']) > 0,
        '覆盖物类型与树种下拉框均有选项',
        (len(panel.cb_ov_type['values']), len(panel.cb_tree_type['values'])))
    if panel is not None:
        d2 = m.SaveDoc(SRC)   # 模拟换档（新的 SaveDoc 实例）
        app.doc = d2
        app._mv_reset(lazy=True)
        chk(panel._doc() is d2, '换档后面板读取的 doc 为新档')
        chk(panel._choices_doc is d2, '换档复位后下拉类型表已按新档重填')
        panel.set_cell(12, 34)
        chk(panel.cell == (12, 34) and tuple(app.mv_state['sel']) == (12, 34),
            'set_cell 直接更新地图当前选中格')
        dlg = None            # 内嵌面板交给 app.destroy() 一并销毁，别提前拆坏主窗口控件

    print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
finally:
    try:
        if dlg is not None:
            dlg.destroy()
        if ed is not None:
            ed.destroy()
        app.destroy()
    except Exception:
        pass

sys.exit(1 if FAIL else 0)
