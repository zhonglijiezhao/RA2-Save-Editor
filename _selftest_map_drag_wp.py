# -*- coding: utf-8 -*-
"""自检：地图页左键拖动**路径点**到目标格（2026-12-29，与拖动单位/建筑同一套手感）。

覆盖（GUI 网格视图 + 小样本 `sample_单位_大兵+灰熊.SAV`，路径点 98@(80,80) / 99@(80,79)）：
  1. 像素命中：按编号牌中心抓起对应号（相邻两点按位置区分）；标记外不命中；
  2. 单击不拖：不移动、仍选中该格；
  3. 拖动：press → motion(>6px) → ghost 图元 + fleur 光标 → release 落到空闲格；
     存档里该号坐标变了、其它路径点不动、明文长度不变、界面输入框/信息栏/状态栏跟着更新；
  4. 拦截：拖到已有其它路径点的格 → 明文逐字节不变 + 状态栏提示；
  5. 越界：坐标检查 `_mv_check_wp_drop` 拦截；鼠标拖出画布 → 放回原位不改；
  6. 「路径点」显示关着时不响应拖动（看不见的标记不该被误拖）；
  7. 保存重开：新坐标保持；再改回原值 ⇒ 明文逐字节复原（可逆）。

跑：D:/py/python.exe _selftest_map_drag_wp.py
"""
from __future__ import print_function

import importlib.util
import io
import os
import sys
import tempfile
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

from editor_core import SaveDoc  # noqa: E402

PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg), flush=True)


spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
from ui.msg import messagebox  # noqa: E402

m.messagebox = messagebox
messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(AssertionError('弹了错误框: %r' % (a,)))
messagebox.showwarning = lambda *a, **k: None
messagebox.showinfo = lambda *a, **k: None
messagebox.askyesno = lambda *a, **k: False

SAMPLE = os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV')
app = m.App()
app.geometry('1400x900')
app.update()
app._set_doc(SaveDoc(SAMPLE))
app.nb.select(6)
app.update()
# 强制走轻量网格视图（无地图），避免测试里重烘真图
st = app.mv_state
# ★让后台预加载的旧结果作废（gen/ticket 递增后 worker 丢弃结果、present_wait 停止轮询），
#   避免测试中 app.update() 撞上「后台已预加载」把网格视图切成真图导致坐标系跳变。
app._mv_bg_gen = getattr(app, '_mv_bg_gen', 0) + 1
app._mv_bg = None
app._mv_present_ticket = getattr(app, '_mv_present_ticket', 0) + 1
st['mp'] = None
st['ok'] = False
st['scale'] = 16
app.mv_wp.set(True)
app._mv_grid_safe()
app.update()

WP0 = dict(app.doc.waypoints_save())
ck(98 in WP0 and 99 in WP0, '小样本路径点：%s' % sorted(WP0.items()))
ck(tuple(WP0[98]) == (80, 80) and tuple(WP0[99]) == (80, 79), '98@(80,80) / 99@(80,79) 符合预期')


def cell_to_ev(gx, gy, dx=0.0, dy=0.0):
    """存档格中心（或加像素偏移）→ 事件坐标（与 _mv_event_cell 换算一致）。"""
    x, y = app._mv_cell(gx, gy)
    s = st['scale']
    sx = s * app._mv_xscale()
    px = (x + 0.5) * sx + dx
    py = (y + 0.5) * s + dy
    return (int(px - app.mv_canvas.canvasx(0)), int(py - app.mv_canvas.canvasy(0)))


def press(gx, gy, dx=0.0, dy=0.0):
    ex, ey = cell_to_ev(gx, gy, dx, dy)
    app._mv_left_press(SimpleNamespace(x=ex, y=ey))
    return (ex, ey)


def motion(gx, gy, dx=0.0, dy=0.0):
    ex, ey = cell_to_ev(gx, gy, dx, dy)
    app._mv_left_motion(SimpleNamespace(x=ex, y=ey))
    return (ex, ey)


def release(gx, gy, dx=0.0, dy=0.0):
    ex, ey = cell_to_ev(gx, gy, dx, dy)
    app._mv_left_release(SimpleNamespace(x=ex, y=ey))
    return (ex, ey)


print('\n== 1. 像素命中 ==')
press(80, 80)
lp = getattr(app, '_mv_l_press', None)
ck(lp is not None and lp['kind'] == 'waypoint' and lp['obj']['n'] == 98,
   '按 98 号标记中心命中 98 号路径点：%s' % (lp and lp.get('kind'),))
ck(lp is not None and lp['src'] == (80, 80), '按下起点 = 98 号坐标 (80,80)')
release(80, 80)
app.update()
ck(app.doc.waypoints_save()[98] == (80, 80), '单击（未拖动）不移动路径点')

press(80, 79)
lp = getattr(app, '_mv_l_press', None)
ck(lp is not None and lp['kind'] == 'waypoint' and lp['obj']['n'] == 99,
   '按 99 号标记中心命中 99 号（相邻两点按位置区分）：%s' % (lp and lp['obj'].get('n'),))
release(80, 79)
app.update()

# 点在标记盒外（格中心右移 --- 用标记盒外侧的空像素）→ 不命中路径点
cx98, cy98 = app._mv_wp_screen(80, 80)
bx = app._mv_wp_mark_bbox(cx98, cy98, 98, app._mv_wp_mark_u())[2]
ex_out = int(bx + 3 - app.mv_canvas.canvasx(0))
ey_out = int(cy98 - app.mv_canvas.canvasy(0))
hit_out = app._mv_pick_wp_at(SimpleNamespace(x=ex_out, y=ey_out))
ck(hit_out is None, '标记盒外的像素不命中路径点：%s' % (hit_out,))

print('\n== 2. 拖动 98 号到空闲格 ==')
# 找一个空闲目标格（不在已有路径点上）
tgt = None
W, H = app._mv_cell_space()
for dx in range(1, 40):
    for dy in range(1, 12):
        nx, ny = 80 + dx, 80 + dy
        if nx >= W or ny >= H:
            continue
        ok, why = app._mv_check_wp_drop(98, nx, ny)
        if ok and (nx, ny) not in ((80, 80), (80, 79)):
            tgt = (nx, ny)
            break
    if tgt:
        break
ck(tgt is not None, '找到空闲目标格 %s' % (tgt,))

orig_plain = bytes(app.doc.plain)
orig_len = len(app.doc.plain)
press(80, 80)
ev0 = cell_to_ev(80, 80)
motion(tgt[0], tgt[1])
app.update()
ck(getattr(app, '_mv_l_press', None) and app._mv_l_press['dragging'], 'motion >6px 进入拖拽态')
ck(len(app.mv_canvas.find_withtag('dragghost')) > 5,
   '拖拽 ghost 图元已绘制（%d 个）' % len(app.mv_canvas.find_withtag('dragghost')))
ck(app.mv_canvas.cget('cursor') == 'fleur', '拖拽中光标 fleur')
ck('98 号路径点' in app.status.get(), '状态栏提示拖拽对象：%s' % app.status.get()[:40])

motion(*tgt)
release(*tgt)
app.update()
sv1 = dict(app.doc.waypoints_save())
ck(sv1.get(98) == tgt, '松手后 98 号落到 %s（实际 %s）' % (tgt, sv1.get(98)))
ck(sv1.get(99) == (80, 79), '99 号路径点未被带动')
ck(len(app.doc.plain) == orig_len, '写入零增长（明文长度 %d 不变）' % orig_len)
ck(not app.mv_canvas.find_withtag('dragghost'), '松手后 ghost 清空')
ck(app.mv_canvas.cget('cursor') == '', '松手后光标恢复')
ck('已把 98 号路径点' in app.status.get(), '状态栏报告移动成功：%s' % app.status.get()[:50])
ck('已把 98 号路径点' in app.mv_info.cget('text'), '信息栏报告移动成功')
ck(app.mv_gx.get() == str(tgt[0]) and app.mv_gy.get() == str(tgt[1]),
   'X/Y 输入框同步为新坐标：%s/%s' % (app.mv_gx.get(), app.mv_gy.get()))
ck((app.mv_gwp.get() or '').strip() == '98', '「路径点」框同步为 98：%s' % app.mv_gwp.get())
ck(tuple(st.get('sel') or ()) == tgt, '选中格跟随到新位置')

print('\n== 3. 拦截：拖到其它路径点所在格 ==')
before = bytes(app.doc.plain)
press(*tgt)                      # 现在 98 在 tgt
motion(80, 79)                   # 99 所在格
app.update()
ck(any('不可放' in (app.mv_canvas.itemcget(i, 'text') or '')
       for i in app.mv_canvas.find_withtag('dragghost')
       if app.mv_canvas.type(i) == 'text'),
   'ghost 标签提示不可放（目标已有 99 号）')
release(80, 79)
app.update()
ck(bytes(app.doc.plain) == before, '拖到已有路径点格被拒绝：明文逐字节不变')
ck(app.doc.waypoints_save()[98] == tgt, '98 号仍在 %s' % (tgt,))
ck('未移动' in app.status.get(), '状态栏说明未移动原因：%s' % app.status.get()[:50])

print('\n== 4. 越界 ==')
ok_o, why_o = app._mv_check_wp_drop(98, -1, 5)
ck(not ok_o, '坐标 (-1,5) 被 _mv_check_wp_drop 拦截：%s' % why_o)
ok_o2, why_o2 = app._mv_check_wp_drop(98, W, 5)
ck(not ok_o2, '坐标 (%d,5) 超出地图宽被拦截：%s' % (W, why_o2))
# 鼠标拖到画布外（画布内容坐标落在地图外）→ cell=None → 放回原位
before = bytes(app.doc.plain)
press(*tgt)
x_out = -int(app.mv_canvas.canvasx(0)) - 60
y_out = -int(app.mv_canvas.canvasy(0)) - 60
app._mv_left_motion(SimpleNamespace(x=x_out, y=y_out))
app.update()
app._mv_left_release(SimpleNamespace(x=x_out, y=y_out))
app.update()
ck(bytes(app.doc.plain) == before and app.doc.waypoints_save()[98] == tgt,
   '拖出画布松手 → 放回原位，明文不变')
ck('放回原位' in app.status.get(), '状态栏提示放回原位：%s' % app.status.get()[:40])

print('\n== 5. 路径点显示关着时不命中 ==')
app.mv_wp.set(False)
ex, ey = cell_to_ev(*tgt)
hit_off = app._mv_pick_wp_at(SimpleNamespace(x=ex, y=ey))
ck(hit_off is not None, '像素命中函数本身仍可算（%s）' % (hit_off,))
app._mv_left_press(SimpleNamespace(x=ex, y=ey))
lp = getattr(app, '_mv_l_press', None)
ck(lp is None or lp.get('kind') != 'waypoint', '「路径点」关着 ⇒ 左键不把这次按下当路径点拖动')
app._mv_left_release(SimpleNamespace(x=ex, y=ey))
app.mv_wp.set(True)
app._mv_grid_safe()
app.update()

print('\n== 6. 保存重开 + 可逆 ==')
tmp = os.path.join(tempfile.gettempdir(), '_ra2_wp_drag_%d.SAV' % os.getpid())
try:
    app.doc.save(tmp, backup=False)
    d2 = SaveDoc(tmp)
    sv2 = dict(d2.waypoints_save())
    ck(sv2.get(98) == tgt and sv2.get(99) == (80, 79),
       '保存重开后 98 号在新位置 %s、99 号未动（%s / %s）' % (tgt, sv2.get(98), sv2.get(99)))
finally:
    if os.path.exists(tmp):
        os.remove(tmp)
# 可逆：把 98 改回 (80,80)，明文逐字节复原
app.doc.set_waypoint(98, 80, 80)
ck(bytes(app.doc.plain) == orig_plain, '把 98 号改回原坐标 ⇒ 明文逐字节复原（改动只有那 4 字节）')

app.destroy()
print('\n==== 总计：PASS %d / FAIL %d ====' % (len(PASS), len(FAIL)))
if FAIL:
    for f in FAIL:
        print('  FAIL:', f)
    sys.exit(1)
