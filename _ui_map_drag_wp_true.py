# -*- coding: utf-8 -*-
"""GUI 真图（TMP）视图验收：左键按住路径点标记拖到目标格 → 落盘 → 截图 + 保存重开。

跑：D:/py/python.exe _ui_map_drag_wp_true.py
"""
import importlib.util
import io
import os
import sys
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))
sys.path.insert(0, HERE)

spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import game_ini  # noqa: E402
from ui.msg import messagebox  # noqa: E402

messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(AssertionError('弹错误框: %r' % (a,)))
messagebox.showwarning = lambda *a, **k: None
messagebox.showinfo = lambda *a, **k: None
messagebox.askyesno = lambda *a, **k: False

PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg), flush=True)


app = m.App()
app.geometry('1440x900')
app.update()
game_ini.clear_cache()
app.apply_game_dir(r'E:\YURI', persist=False)
m.SaveDoc.set_game_dir(r'E:\YURI')

sample = os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV')
app._set_doc(m.SaveDoc(sample))
app.nb.select(6)
for _ in range(5):
    app.update()

print('真图开关 mv_true =', app.mv_true.get(), 'tm_on =', app._mv_tm_on())
ck(app._mv_tm_on(), '当前处于真图模式（_mv_tm_on() == True）')

sv0 = dict(app.doc.waypoints_save())
ck(98 in sv0 and 99 in sv0, '样本路径点 98@%s / 99@%s' % (sv0.get(98), sv0.get(99)))
SRC = tuple(sv0[98])
OTHER = tuple(sv0[99])


def tm_client_xy(gx, gy):
    px, py = app._mv_wp_screen(gx, gy)
    return (int(px - app.mv_canvas.canvasx(0)), int(py - app.mv_canvas.canvasy(0)))


# 1) 像素命中（先居中到源点附近）
app._mv_tm_center_on(*SRC)
app.update()
ex0, ey0 = tm_client_xy(*SRC)
hit = app._mv_pick_wp_at(SimpleNamespace(x=ex0, y=ey0))
ck(hit is not None and hit[0] == 98 and tuple(hit[1]) == SRC,
   '真图：按 98 号标记中心像素命中 98 号：%s' % (hit,))

# 2) 找目标空地
TGT = None
for dx in range(2, 14):
    for dy in range(2, 8):
        nx, ny = SRC[0] + dx, SRC[1] + dy
        ok, why = app._mv_check_wp_drop(98, nx, ny)
        if ok:
            TGT = (nx, ny)
            break
    if TGT:
        break
ck(TGT is not None, '真图：找到路径点可落的目标格 %s' % (TGT,))

# 3) press → motion（滚到目标）→ ghost → release
app._mv_left_press(SimpleNamespace(x=ex0, y=ey0))
lp = getattr(app, '_mv_l_press', None)
ck(lp is not None and lp['kind'] == 'waypoint' and lp['obj']['n'] == 98,
   '真图：左键按下锁定路径点拖拽 %s' % (lp and lp.get('kind'),))

app._mv_tm_center_on(*TGT)
app.update()
ex1, ey1 = tm_client_xy(*TGT)
app._mv_left_motion(SimpleNamespace(x=ex1, y=ey1))
app.update()
app._mv_tm_center_on(*TGT)
app.update()
ex1, ey1 = tm_client_xy(*TGT)
app._mv_left_motion(SimpleNamespace(x=ex1, y=ey1))
app.update()
n_ghost = len(app.mv_canvas.find_withtag('dragghost'))
ck(n_ghost > 5, '真图：拖拽 ghost 已绘制（图元 %d 个）' % n_ghost)
ck(app.mv_canvas.cget('cursor') == 'fleur', '真图：拖拽中光标 fleur')
try:
    import _win_shot
    shot1 = os.path.join(HERE, '_selftest_out', 'map_wp_drag_ghost.png')
    _win_shot.shot(int(app.wm_frame(), 16), shot1)
    ck(os.path.isfile(shot1) and os.path.getsize(shot1) > 1000,
       '真图路径点拖拽预览截图已保存：%s' % shot1)
except Exception as e:
    print('  (截图1异常: %s)' % e)

app._mv_left_release(SimpleNamespace(x=ex1, y=ey1))
for _ in range(5):
    app.update()
sv1 = dict(app.doc.waypoints_save())
ck(sv1.get(98) == TGT, '真图：松手后 98 号落到 %s（实际 %s）' % (TGT, sv1.get(98)))
ck(sv1.get(99) == OTHER, '真图：99 号路径点未动')
ck(not app.mv_canvas.find_withtag('dragghost'), '真图：松手后 ghost 清空')
ck('已把 98 号路径点' in app.status.get(), '真图：状态栏报告成功：%s' % app.status.get()[:46])

app._mv_tm_center_on(*TGT)
app.update()
try:
    import _win_shot
    shot2 = os.path.join(HERE, '_selftest_out', 'map_wp_drag_after.png')
    _win_shot.shot(int(app.wm_frame(), 16), shot2)
    ck(os.path.isfile(shot2) and os.path.getsize(shot2) > 1000,
       '真图路径点拖完截图已保存：%s' % shot2)
except Exception as e:
    print('  (截图2异常: %s)' % e)

# 4) 拖到 99 所在格被拦
before = bytes(app.doc.plain)
exa, eya = tm_client_xy(*TGT)
app._mv_left_press(SimpleNamespace(x=exa, y=eya))
app._mv_tm_center_on(*OTHER)
app.update()
exb, eyb = tm_client_xy(*OTHER)
app._mv_left_motion(SimpleNamespace(x=exb, y=eyb))
app._mv_left_release(SimpleNamespace(x=exb, y=eyb))
app.update()
ck(bytes(app.doc.plain) == before and app.doc.waypoints_save()[98] == TGT,
   '真图：拖到 99 号所在格被拒绝，明文不变（%s）' % app.status.get()[:40])

# 5) 保存重开
tmp_out = os.path.join(HERE, '_tmp_wp_drag_true_check.SAV')
try:
    app.doc.save(tmp_out, backup=False)
    d2 = m.SaveDoc(tmp_out)
    sv2 = dict(d2.waypoints_save())
    ck(sv2.get(98) == TGT and sv2.get(99) == OTHER,
       '真图拖拽结果保存重开后坐标正确（98@%s / 99@%s）' % (sv2.get(98), sv2.get(99)))
finally:
    if os.path.exists(tmp_out):
        os.remove(tmp_out)

app.destroy()
print('\n==== 真图路径点验收：PASS %d / FAIL %d ====' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
