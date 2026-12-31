# -*- coding: utf-8 -*-
"""自检：地图页双击弹「建筑/单位选项」与左键拖拽防误弹（2026-12-31 玩家反馈修复）。

覆盖玩家原话两类症状：
  ①「双击半天也不弹出来」：系统 <Double-1> 太苛刻 / 半格轮换跳格 / 楼顶容差格查不到 /
     弹窗贴左上角且被主窗口压住；
  ②「单击移动时又弹出来了」：拖拽移动后紧接着点击、快速点不同对象、松手误判等。

用法：D:/py/python.exe _selftest_map_dblclick.py
"""
from __future__ import print_function

import importlib.util
import io
import os
import sys
import time
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg), flush=True)


spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import game_ini  # noqa: E402
from ui.msg import messagebox  # noqa: E402

messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(AssertionError('弹了错误框: %r' % (a,)))
messagebox.showwarning = lambda *a, **k: None
messagebox.showinfo = lambda *a, **k: None

app = m.App()
app.geometry('1400x900+20+20')
app.update()
if os.path.isdir(r'E:\YURI'):
    game_ini.clear_cache()
    app.apply_game_dir(r'E:\YURI', persist=False)
    m.SaveDoc.set_game_dir(r'E:\YURI')

sample = os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV')
app._set_doc(m.SaveDoc(sample))
app.nb.select(6)
app.update()
st = app.mv_state
app._mv_bg_gen = getattr(app, '_mv_bg_gen', 0) + 1
app._mv_bg = None
app._mv_present_ticket = getattr(app, '_mv_present_ticket', 0) + 1
st['mp'] = None
st['ok'] = False
st['scale'] = 16
app._mv_grid_safe()
app.update()


def cell_to_screen(gx, gy):
    dx, dy = app._mv_cell(gx, gy)
    s = st['scale']
    sx = s * app._mv_xscale()
    px = (dx + 0.5) * sx
    py = (dy + 0.5) * s
    return (int(px - app.mv_canvas.canvasx(0)), int(py - app.mv_canvas.canvasy(0)))


# 0. 画布不再绑定系统 <Double-1>
ck(app.mv_canvas.bind('<Double-1>') == '',
   '画布已解绑系统 <Double-1>（bind 查询返回空），全部走 press/release 手动裁决')

# mock open_obj_options 计数
import ui.obj_options_dlg as _ood  # noqa: E402
calls = []
_orig_open = _ood.open_obj_options
_ood.open_obj_options = lambda self, kind, ref: calls.append((kind, ref))


def click(gx, gy, dt=0.0):
    ex, ey = cell_to_screen(gx, gy)
    app._mv_left_press(SimpleNamespace(x=ex, y=ey))
    app._mv_left_release(SimpleNamespace(x=ex, y=ey))
    if dt:
        time.sleep(dt)


def drag(gx0, gy0, gx1, gy1):
    ex0, ey0 = cell_to_screen(gx0, gy0)
    ex1, ey1 = cell_to_screen(gx1, gy1)
    mx, my = (ex0 + ex1) // 2, (ey0 + ey1) // 2
    app._mv_left_press(SimpleNamespace(x=ex0, y=ey0))
    app._mv_left_motion(SimpleNamespace(x=mx, y=my))
    app._mv_left_motion(SimpleNamespace(x=ex1, y=ey1))
    app._mv_left_release(SimpleNamespace(x=ex1, y=ey1))


try:
    b0 = next(b for b in app.doc.buildings() if b['type'] == 'GACNST')
    bpos = (b0['x'], b0['y'])

    # 1. 正常双击建筑 → 弹 1 次
    calls.clear()
    app._mv_last_click = None
    click(*bpos)
    ck(len(calls) == 0, '只单击一下建筑：不弹窗（calls=%d）' % len(calls))
    click(*bpos)
    ck(calls == [('building', b0['base'])], '同一建筑连点两下：弹 1 次建筑选项（calls=%s）' % calls)

    # 2. 三连击只弹一次
    calls.clear()
    app._mv_last_click = None
    for _ in range(3):
        click(*bpos)
    ck(len(calls) == 1, '三连击只弹 1 次窗（实际 %d 次）' % len(calls))

    # 3. 点大建筑非原点格双击 → 弹该建筑
    calls.clear()
    app._mv_last_click = None
    click(bpos[0] + 2, bpos[1] + 3)
    click(bpos[0] + 2, bpos[1] + 3)
    ck(calls == [('building', b0['base'])], '双击 4×4 建筑非原点格 (+2,+3) 弹出该建筑：%s' % calls)

    # 4. 双击楼顶视觉容差格（地基上方 1~3 格且本格无建筑无单位）→ 弹该建筑
    app._mv_last_click = None
    tol_cell = None
    from types import MethodType  # noqa: E402
    for dx, dy in ((1, 1), (2, 1), (1, 2), (2, 0), (0, 2), (3, 0), (0, 3)):
        cx, cy = bpos[0] - dx, bpos[1] - dy
        # 找一个点下去换算后 _mv_pick_drag_target 仍能容差命中 b0 的格
        # 视觉容差是往 x+1/y+1 方向找楼，所以点 (bpos.x - k, ...) 若本格没东西会试 +k 附近
    # 直接扫描 b0 左上方的格子，找「本格不在地基内但 _mv_pick_drag_target 命中 b0」的格
    for gx in range(bpos[0] - 3, bpos[0] + 1):
        for gy in range(bpos[1] - 4, bpos[1] + 1):
            hit = app._mv_pick_drag_target((gx, gy))
            if hit and hit[0] == 'building' and hit[1]['base'] == b0['base']:
                if not (bpos[0] <= gx < bpos[0] + 4 and bpos[1] <= gy < bpos[1] + 4):
                    tol_cell = (gx, gy)
                    break
        if tol_cell:
            break
    if tol_cell:
        calls.clear()
        click(*tol_cell)
        click(*tol_cell)
        ck(calls == [('building', b0['base'])],
           '双击楼外视觉容差格 %s（旧版只查本格必失败）弹出该建筑' % (tol_cell,))
    else:
        ck(True, '跳过容差格用例（本样本建筑周边无空容差格）')

    # 5. 双击时第二次手抖 motion 10px（进入 dragging 画了 ghost）→ 仍弹窗且不移动建筑
    calls.clear()
    app._mv_last_click = None
    click(*bpos)
    ex, ey = cell_to_screen(*bpos)
    app._mv_left_press(SimpleNamespace(x=ex, y=ey))
    app._mv_left_motion(SimpleNamespace(x=ex + 10, y=ey + 8))
    ck(app._mv_l_press is not None and app._mv_l_press['dragging'],
       '手抖 12.8px 确实触发了拖拽态（验证防误移逻辑有效）')
    snap = bytes(app.doc.plain)
    app._mv_left_release(SimpleNamespace(x=ex + 10, y=ey + 8))
    ck(calls == [('building', b0['base'])] and bytes(app.doc.plain) == snap
       and not app.mv_canvas.find_withtag('dragghost'),
       '双击手抖 12.8px：仍弹窗、建筑未移动、预览图元已清空')

    # 6. 真实拖拽移动建筑到远处后，紧接着马上点击（间隔 0ms）→ 不弹窗
    app._mv_last_click = None
    spot = None
    for r in range(3, 25):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                nx, ny = bpos[0] + dx, bpos[1] + dy
                if (nx, ny) != bpos and app.doc.check_building_drop(b0, nx, ny)[0]:
                    spot = (nx, ny)
                    break
            if spot:
                break
        if spot:
            break
    calls.clear()
    if spot:
        drag(bpos[0], bpos[1], spot[0], spot[1])
        ck(len(calls) == 0 and app._mv_last_click is None,
           '按住拖动移动建筑落盘后：不弹窗且点击历史已清空')
        # 移动后马上在附近连点两次不同格（模拟玩家连续操作）→ 都不该弹
        click(spot[0], spot[1])
        click(spot[0] + 4, spot[1] + 4)
        ck(len(calls) == 0, '拖拽移动后紧接着连点其他位置：不误弹窗（calls=%d）' % len(calls))
        # 恢复 b0 回原位，方便后续用例
        b_now = next(bb for bb in app.doc.buildings() if bb['base'] == b0['base'])
        app.doc.move_building_to(b_now['base'], bpos[0], bpos[1])
        app.mv_state['blds'] = app.doc.buildings()
    else:
        ck(False, '未找到移动测试空地')

    # 7. 快速连续点击两个不同对象（间隔 < 双击阈值）→ 都不弹窗
    calls.clear()
    app._mv_last_click = None
    u_list = [u for u in app.doc.unit_records() if isinstance(u.get('x'), int)]
    u0 = u_list[0]
    click(*bpos)
    click(u0['x'], u0['y'])
    ck(len(calls) == 0, '先点建筑再快速点单位（不同对象）：两次都不弹窗')

    # 8. 同一建筑点一下，超过双击间隔再点一下 → 不弹窗
    calls.clear()
    app._mv_last_click = None
    click(*bpos)
    if app._mv_last_click:
        app._mv_last_click['t'] -= 5.0   # 把上次点击时间往前拨 5 秒，模拟慢击
    click(*bpos)
    ck(len(calls) == 0, '两次点击间隔超过双击阈值：不弹窗')

    # 9. 双击单位 → 弹单位选项（off 与记录一致）
    calls.clear()
    app._mv_last_click = None
    click(u0['x'], u0['y'])
    click(u0['x'], u0['y'])
    ck(len(calls) == 1 and calls[0][0] == 'unit', '双击单位弹出「单位选项」（calls=%s）' % calls)

    # 10. 半格轮换干扰防护：mock _mv_ortho_ready=True 且 mv_click 会把 sel 换到隔壁格，
    #     双击弹出的仍必须是 press 抓到的那个建筑，sel 回到建筑真实位置
    calls.clear()
    app._mv_last_click = None
    orig_mvc = app.mv_click

    def fake_mvc(ev):
        orig_mvc(ev)
        # 模拟「连点同一显示格轮换到相邻半格」的副作用：把 sel 改到旁边一格
        st['sel'] = (st['sel'][0] + 1, st['sel'][1] + 1)

    app.mv_click = fake_mvc
    try:
        click(*bpos)
        click(*bpos)
    finally:
        app.mv_click = orig_mvc
    ck(calls == [('building', b0['base'])] and tuple(st['sel']) == bpos,
       '即使 mv_click 把选中格轮换成隔壁格，双击仍弹对建筑且 sel 修正回 %s' % (bpos,))

    # 11. 通过 Tk event_generate 走真实画布事件绑定链路（非直接调函数）
    calls.clear()
    app._mv_last_click = None
    ex, ey = cell_to_screen(*bpos)
    for _ in range(2):
        app.mv_canvas.event_generate('<Button-1>', x=ex, y=ey)
        app.update()
        app.mv_canvas.event_generate('<ButtonRelease-1>', x=ex, y=ey)
        app.update()
    ck(calls == [('building', b0['base'])],
       'Tk event_generate 真实绑定链路：两次按下+松开弹出 1 次建筑选项（%s）' % calls)

    # 12. 真实 ObjectOptionsDialog：transient 主窗口、初始位置不贴 (0,0)、复用不挪位置且能提到前台
    _ood.open_obj_options = _orig_open
    app._objopt_win = None
    b_other = next(b for b in app.doc.buildings() if b['base'] != b0['base'])
    ex2, ey2 = cell_to_screen(*bpos)
    # 模拟指针在 bpos 附近（测试环境真实指针位置只要在屏幕内即可）
    win = _ood.open_obj_options(app, 'building', b0['base'])
    app.update()
    tr = str(win.wm_transient()) if hasattr(win, 'wm_transient') else ''
    # Tk 8.6 无 wm_transient 查询方法时用 wm info 或 transient 查询
    try:
        tr_info = app.tk.call('wm', 'transient', win._w)
    except Exception:
        tr_info = str(tr)
    ck(str(tr_info) == str(app.winfo_toplevel()),
       '选项窗 transient 正确挂在主窗口 Toplevel 上（实际：%s）' % tr_info)
    wx, wy = int(win.winfo_x()), int(win.winfo_y())
    ww, wh = int(win.winfo_width()), int(win.winfo_height())
    sw, sh = int(win.winfo_screenwidth()), int(win.winfo_screenheight())
    ck(wx > 0 and wy >= 0 and wx + ww <= sw and wy + wh <= sh,
       '选项窗位置在屏幕可见区内（%d,%d %dx%d，屏幕 %dx%d），不再是左上角 (0,0)' % (
           wx, wy, ww, wh, sw, sh))
    app.lift()
    app.update()
    _ood.open_obj_options(app, 'building', b_other['base'])
    app.update()
    ck(int(win.winfo_viewable()) == 1 and b_other['type'] in win.title()
       and (int(win.winfo_x()), int(win.winfo_y())) == (wx, wy),
       '主窗口激活遮挡后再双击另一建筑：原窗切到新对象(%s)、保持位置、重新可见' % win.title())
    win._on_close()
    app.update()

finally:
    _ood.open_obj_options = _orig_open
    app.destroy()

print('\n==== 总计：PASS %d / FAIL %d ====' % (len(PASS), len(FAIL)))
if FAIL:
    for f in FAIL:
        print('  FAIL:', f)
    sys.exit(1)
