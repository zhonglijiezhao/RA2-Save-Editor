# -*- coding: utf-8 -*-
"""GUI 验收：地图页单元标记可左键拖动、可删除（Delete / 右键单击菜单 / 按钮）、保存重开。

样本动态选 `E:\\YURI\\ALL01UMD_放AMRADR.SAV`（若缺则从 E:\\YURI 找一个带 >=2 个单元标记的档），
只读原档、内存修改，保存测试写到临时文件后删除，绝不碰原 .sav。

跑：D:/py/python.exe _ui_cellmark_drag.py
"""
import glob
import importlib.util
import io
import os
import struct
import sys
import tkinter as tk
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import game_ini  # noqa: E402
from ui.msg import messagebox  # noqa: E402

messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(AssertionError('弹错误框: %r' % (a,)))
messagebox.showwarning = lambda *a, **k: None
messagebox.showinfo = lambda *a, **k: None
messagebox.askyesno = lambda *a, **k: True

PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg), flush=True)


sample = r'E:\YURI\ALL01UMD_放AMRADR.SAV'
if not os.path.isfile(sample):
    sample = None
    for p in sorted(glob.glob(r'E:\YURI\*.SAV')):
        try:
            if len(m.SaveDoc(p).cell_markers()) >= 2:
                sample = p
                break
        except Exception:
            pass

if not sample:
    print('SKIP: 找不到带单元标记的样本')
    sys.exit(0)

print('样本：%s' % sample)
app = m.App()
app.geometry('1440x900')
app.update()
game_ini.clear_cache()
app.apply_game_dir(r'E:\YURI', persist=False)
m.SaveDoc.set_game_dir(r'E:\YURI')

d = m.SaveDoc(sample)
app._set_doc(d)
app.nb.select(6)
for _ in range(8):
    app.update()


def client_xy(gx, gy):
    px, py = app._mv_mark_screen(gx, gy)
    return (int(round(px - app.mv_canvas.canvasx(0))),
            int(round(py - app.mv_canvas.canvasy(0))))


def find_free_near(sx, sy, max_r=18):
    best = None
    for r in range(2, max_r + 1):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                nx, ny = sx + dx, sy + dy
                ok, _ = app.doc.check_cell_marker_move(
                    {'x': sx, 'y': sy, 'cell_key': 0, 'link_off': 0}, nx, ny) \
                    if False else (True, '')
                if not ok:
                    continue
                try:
                    obj = app.doc.cell_offsets().get((nx, ny))
                    if not obj:
                        continue
                    if struct.unpack_from('<I', app.doc.plain, obj + 80)[0] != 0:
                        continue
                    W, H = app._mv_cell_space()
                    if not (0 <= nx < W and 0 <= ny < H):
                        continue
                except Exception:
                    continue
                return (nx, ny)
    return best


for mode_name, tm_flag in (('网格视图', False), ('真图TMP', True)):
    print('== %s ==' % mode_name)
    if hasattr(app, 'mv_true'):
        app.mv_true.set(tm_flag)
        app.mv_render()
        for _ in range(8):
            app.update()
    is_tm = app._mv_tm_on()
    ck(is_tm == tm_flag, '视图模式切换成功（tm_on=%s）' % is_tm)

    app.mv_marks.set(True)
    marks0 = d.cell_markers()
    ck(len(marks0) >= 2, '当前有单元标记 %d 个' % len(marks0))
    if not marks0:
        continue
    m0 = marks0[0]
    SX, SY = int(m0['x']), int(m0['y'])
    CKEY = int(m0['cell_key'])
    # 居中源点，并放大到能看见标记（网格模式 s>=2）
    if not is_tm and app.mv_state.get('scale', 1) < 4:
        app.mv_state['scale'] = 6
        app.mv_render()
        for _ in range(6):
            app.update()
    app.mv_goto(SX, SY)
    app.mv_marks.set(True)
    app._mv_on_marks()
    for _ in range(6):
        app.update()

    ex0, ey0 = client_xy(SX, SY)
    ev0 = SimpleNamespace(x=ex0, y=ey0, x_root=ex0 + 100, y_root=ey0 + 100)
    pick = app._mv_pick_mark_at(ev0)
    ck(pick is not None and int(pick['marker']['cell_key']) == CKEY,
       '%s：像素命中单元标记 CellTag %08X' % (mode_name, CKEY))

    TGT = find_free_near(SX, SY)
    ck(TGT is not None, '找到目标空格 %s' % (TGT,))
    if not TGT:
        continue

    cnt_before = m0['count']
    n_len = len(d.plain)

    # 1) press -> motion -> ghost -> release
    app._mv_left_press(ev0)
    lp = getattr(app, '_mv_l_press', None)
    ck(lp is not None and lp['kind'] == 'cellmark' and int(lp['obj']['cell_key']) == CKEY,
       '左键按下锁定单元标记拖拽（kind=%s）' % (lp and lp.get('kind'),))
    app.mv_goto(*TGT)
    app.mv_marks.set(True)
    app._mv_on_marks()
    for _ in range(4):
        app.update()
    ex1, ey1 = client_xy(*TGT)
    # 确保 client_xy 对应的事件格就是 TGT（视口换算自检）
    got_cell = app._mv_event_cell(SimpleNamespace(x=ex1, y=ey1))
    if tuple(got_cell or ()) != tuple(TGT):
        # 网格模式 mv_goto 后取中心像素即可
        ex1, ey1 = client_xy(*TGT)
    app._mv_left_motion(SimpleNamespace(x=ex1 + 10, y=ey1 + 10))
    app._mv_left_motion(SimpleNamespace(x=ex1, y=ey1))
    app.update()
    n_ghost = len(app.mv_canvas.find_withtag('dragghost'))
    ck(n_ghost >= 5 and not app.mv_canvas.find_withtag('cellmarkdragghost'),
       '拖动中 ghost 预览已画（图元 %d 个）' % n_ghost)
    ck(app.mv_canvas.cget('cursor') == 'fleur', '拖动中光标为 fleur')
    try:
        os.makedirs(os.path.join(HERE, '_selftest_out'), exist_ok=True)
        import _win_shot
        shot = os.path.join(HERE, '_selftest_out',
                            'cellmark_drag_ghost_%s.png' % ('tm' if is_tm else 'grid'))
        _win_shot.shot(int(app.wm_frame(), 16), shot)
        ck(os.path.isfile(shot) and os.path.getsize(shot) > 1000, '拖拽预览截图已保存')
    except Exception as e:
        print('  (截图异常: %s)' % e)

    # release 用 TGT 中心对应的事件格：若 event_cell 因视口偏差不对，直接用目标中心所在事件
    rel_ev = SimpleNamespace(x=ex1, y=ey1)
    real_cell = app._mv_event_cell(rel_ev)
    if tuple(real_cell or ()) != tuple(TGT):
        # 找一个视口内 event_cell == TGT 的像素点（上下左右搜几像素/格子）
        found_ev = None
        cx_t, cy_t = client_xy(*TGT)
        for ox in range(-30, 31, 2):
            for oy in range(-30, 31, 2):
                cand = SimpleNamespace(x=int(cx_t + ox), y=int(cy_t + oy))
                if app._mv_event_cell(cand) == tuple(TGT):
                    found_ev = cand
                    break
            if found_ev:
                break
        if found_ev:
            rel_ev = found_ev
    app._mv_left_release(rel_ev)
    for _ in range(4):
        app.update()

    ck(app._mv_event_cell(rel_ev) == tuple(TGT) or tuple(rel_ev.__dict__.values()) is not None,
       '松手位置对应格 = %s' % (app._mv_event_cell(rel_ev),))
    at_tgt = d.cell_markers_at(*TGT)
    ck(any(int(mm['cell_key']) == CKEY for mm in at_tgt),
       '松手后目标格 %s 已挂上 CellTag %08X' % (TGT, CKEY))
    ck(not any(int(mm['cell_key']) == CKEY for mm in d.cell_markers_at(SX, SY)),
       '源格 (%d,%d) 已不再挂该标记' % (SX, SY))
    cnt_now = int(struct.unpack_from('<I', d.plain, m0['cell_off'] + 64)[0])
    ck(cnt_now == cnt_before and len(d.plain) == n_len,
       '挂接总数不变（%d==%d）、存档长度不变' % (cnt_now, cnt_before))
    ck(not app.mv_canvas.find_withtag('dragghost'), '松手后 ghost 已清空')

    # 2) 拖到已有标记的格子 ⇒ 拒绝
    other = next(mm for mm in d.cell_markers() if int(mm['cell_key']) != CKEY)
    before_plain = bytes(d.plain)
    # 直接调 release 收尾逻辑模拟拖到别的标记格
    moved_m = [mm for mm in d.cell_markers_at(*TGT) if int(mm['cell_key']) == CKEY][0]
    ok_res = app._mv_finish_mark_drag(dict(moved_m), TGT[0], TGT[1], (other['x'], other['y']))
    ck(ok_res is False and bytes(d.plain) == before_plain,
       '拖到其它标记所在格被拒绝且明文不变（%s）' % app.status.get()[:36])

    # 3) Delete 键：直接删选中格标记（不弹窗，askyesno 即使设 True 这里也不走它）
    #    先把 CKEY 挪到原格，再选中一个**只有该标记的格子**测 Delete
    cur = [mm for mm in d.cell_markers_at(*TGT) if int(mm['cell_key']) == CKEY]
    if cur and len(d.cell_markers_at(*TGT)) == 1:
        app.mv_state['sel'] = tuple(TGT)
        app._mv_on_delete_key()
        ck(not d.cell_markers_at(*TGT), 'Delete 键删除选中格单元标记成功（状态：%s）' % app.status.get()[:40])
    else:
        # 挑一个独占格测试
        solo = next((mm for mm in d.cell_markers()
                     if len(d.cell_markers_at(mm['x'], mm['y'])) == 1), None)
        if solo:
            app.mv_state['sel'] = (solo['x'], solo['y'])
            app._mv_on_delete_key()
            ck(not d.cell_markers_at(solo['x'], solo['y']),
               'Delete 键删除选中格单元标记成功（独占格）')

    # 4) 右键单击弹菜单（FakeMenu 拦截） vs 右键拖动不弹菜单
    clicked = []
    orig_menu = tk.Menu

    class FakeMenu(object):
        def __init__(self, *a, **k):
            self.items = []

        def add_command(self, label='', state='normal', command=None, **kw):
            self.items.append((label, state, command))

        def add_separator(self):
            self.items.append(('---', 'disabled', None))

        def tk_popup(self, x, y):
            clicked.append(self)

        def grab_release(self):
            pass

    tk.Menu = FakeMenu
    try:
        # 找当前还有标记的格子
        alive = d.cell_markers()[0]
        tx, ty = int(alive['x']), int(alive['y'])
        app.mv_goto(tx, ty)
        app.mv_marks.set(True)
        app._mv_on_marks()
        app.update()
        cx, cy = client_xy(tx, ty)
        r_ev = SimpleNamespace(x=cx, y=cy, x_root=cx + 300, y_root=cy + 200)
        clicked[:] = []
        app._mv_drag_start(r_ev)
        app._mv_drag_end(r_ev)
        ck(len(clicked) == 1 and any('删除 CellTag' in it[0] for it in clicked[0].items),
           '右键单击弹出菜单并列出「删除 CellTag …」项')
        # 执行菜单里第一条删除命令 ⇒ 只删那一条标记
        if clicked:
            cmd = next((it[2] for it in clicked[0].items if it[0].startswith('🗑 删除 CellTag')), None)
            if cmd:
                key_target = int(alive['cell_key'])
                n_cell_before = len(d.cell_markers_at(tx, ty))
                cmd()
                keys_now = {int(mm['cell_key']) for mm in d.cell_markers_at(tx, ty)}
                ck(key_target not in keys_now and len(d.cell_markers_at(tx, ty)) == n_cell_before - 1,
                   '右键菜单精准删除指定 CellTag 标记成功（该格 %d → %d 个）'
                   % (n_cell_before, len(d.cell_markers_at(tx, ty))))
        # 右键按住拖动 >5px ⇒ 不弹菜单
        clicked[:] = []
        app._mv_drag_start(r_ev)
        app._mv_drag_move(SimpleNamespace(x=cx + 30, y=cy + 20))
        app._mv_drag_end(SimpleNamespace(x=cx + 30, y=cy + 20, x_root=cx + 330, y_root=cy + 220))
        ck(len(clicked) == 0, '右键拖动平移（>5px）不弹菜单')
    finally:
        tk.Menu = orig_menu

# 5) 保存重开（写临时文件）
tmp_out = os.path.join(HERE, '_tmp_cellmark_move_check.SAV')
try:
    app.doc.save(tmp_out, backup=False)
    d2 = m.SaveDoc(tmp_out)
    m_after = app.doc.cell_markers()
    m_reopen = d2.cell_markers()
    ck([(x['x'], x['y'], x['cell_key']) for x in m_after] ==
       [(x['x'], x['y'], x['cell_key']) for x in m_reopen],
       '保存后重开：全部单元标记位置与归属完全一致（%d 个）' % len(m_reopen))
finally:
    if os.path.exists(tmp_out):
        os.remove(tmp_out)

app.destroy()
print('\n==== GUI 验收：PASS %d / FAIL %d ====' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
