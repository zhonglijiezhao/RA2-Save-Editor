# -*- coding: utf-8 -*-
"""自检：地图页地编式「左键按住拖动单位/建筑到别处放置」（2026-12-27）。

覆盖：
  A. core 层（小样本多格建筑 + SAVE0029 大档交叉验证）：
     - 建筑移动零增长、Position/屏幕坐标/镜像坐标/动画坐标平移、旧格清空与新格占用写入；
     - 保存重开（`save()` → 新 `SaveDoc`）后位置、格占用、总数保持；
     - 冲突/越界拦截抛 RuntimeError 且明文逐字节未变；
     - `lv_delta` 跨层高差 Z 平移；
     - 单位落点体检（压建筑/越界拦截）与移动后格占用更新。
  B. GUI 层（真实 App + Canvas 事件 handler 模拟）：
     - 左键单击不误移动（仍选中该格）；
     - 左键按住单位拖到目标格松手 → 单位落盘移动、预览图元清空、信息栏提示成功；
     - 点在 4×4 建造厂**非左上角格**按住拖动 → 抓起整栋落到目标格；
     - 拖到另一栋建筑地基上 → 不移动并给出原因；
     - 双击仍弹选项窗；
     - 拖拽中 ghost 预览截图（网格视图）。

用法：D:/py/python.exe _selftest_map_drag_move.py
"""
from __future__ import print_function

import importlib.util
import io
import os
import struct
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


def _find_free_spot(d, w, h, near, max_r=30):
    """找一块以 (nx,ny) 为左上角、w*h 可放的地基，返回 (nx,ny) 或 None。"""
    ctx = d.drop_context()
    b = {'type': '_probe_', 'base': -1}  # 不依赖类型名，下面手动按尺寸查
    cx0, cy0 = near
    for r in range(1, max_r + 1):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                nx, ny = cx0 + dx, cy0 + dy
                ok = True
                for i in range(w):
                    for j in range(h):
                        x, y = nx + i, ny + j
                        if (x, y) not in ctx['co'] or (x, y) in ctx['bld_cells'] \
                                or ctx['unit_cells'].get((x, y)) \
                                or (x, y) in ctx['tree_cells']:
                            ok = False
                            break
                        s = ctx['co'][(x, y)]
                        if struct.unpack_from('<I', d.plain, s + 0xF8)[0]:
                            ok = False
                            break
                        if d.cell_ovl_blocked(x, y):
                            ok = False
                            break
                    if not ok:
                        break
                if ok:
                    return (nx, ny)
    return None


def test_core_one(path, label, do_save=False):
    print('\n=== core [%s] %s ===' % (label, os.path.basename(path)))
    if not os.path.isfile(path):
        print('  [SKIP] 样本不存在，跳过')
        return
    d = SaveDoc(path)
    pl = d.plain
    co = d.cell_offsets()
    nb0, nu0 = len(d.buildings()), len(d.unit_records())

    # 挑一栋多格建筑（没有就第一栋）和一台有坐标的单位
    blds = [b for b in d.buildings() if b['x'] > 2 and b['y'] > 2]
    multi = None
    for b in blds:
        w, h = d.foundation_of(b['type'])
        if w * h > 1:
            multi = b
            break
    b = multi or blds[0]
    w, h = d.foundation_of(b['type'])
    R = b['base'] - 72
    ox, oy = b['x'], b['y']
    key = struct.unpack_from('<I', pl, R + 16)[0]
    old_px, old_py = struct.unpack_from('<ii', pl, R + 176)
    old_zs = [struct.unpack_from('<i', pl, R + zo)[0] for zo in d.BLD_Z_OFFS_R]
    old_sx, old_sy = struct.unpack_from('<ii', pl, R + 1616)
    old_ax, old_ay = struct.unpack_from('<ii', pl, R + 1632)
    old_slots_before = set(d.cell_struct_slots(key))

    # 1) 冲突拦截：把本楼移到另一栋建筑地基上（若存在另一栋）
    other = next((bb for bb in blds if bb is not b and bb['base'] != b['base']), None)
    if other:
        ow, oh = d.foundation_of(other['type'])
        clash = (other['x'], other['y'])
        # 若两楼部分重叠取重叠格作为锚点外的不合法点
        ok_c, why_c = d.check_building_drop(b, clash[0], clash[1])
        snap = bytes(d.plain)
        raised = False
        try:
            d.move_building_to(b['base'], clash[0], clash[1])
        except RuntimeError:
            raised = True
        ck(not ok_c and raised and bytes(d.plain) == snap,
           '压到另一栋建筑时拦截且存档零改动（原因：%s）' % why_c)

    # 2) 合法空地移动
    spot = _find_free_spot(d, w, h, (ox + 5, oy + 5))
    ck(spot is not None, '%s %s (%dx%d) 找到合法空地 %s' % (b['type'], (ox, oy), w, h, spot))
    if not spot:
        return
    res = d.move_building_to(b['base'], spot[0], spot[1], lv_delta=2)
    dx, dy = spot[0] - ox, spot[1] - oy
    ck(res['moved'] and len(d.plain) == len(pl), '移动完成且明文长度不变（零增长）')
    ck(res['lv_delta'] == 2, 'lv_delta=2 已传入（Z 平移 %d）' % (2 * d.BLD_Z_PER_LEVEL))
    ck(struct.unpack_from('<ii', d.plain, R + 176) == (old_px + dx * 256, old_py + dy * 256),
       'ObjectClass::Position (R+176/180) 已精确平移')
    new_zs = [struct.unpack_from('<i', d.plain, R + zo)[0] for zo in d.BLD_Z_OFFS_R]
    ck(all(nz - oz == 2 * d.BLD_Z_PER_LEVEL for nz, oz in zip(new_zs, old_zs)),
       '三处 Z（R+184/624/1640）均按 lv_delta*416 增加 %d' % (2 * d.BLD_Z_PER_LEVEL))
    if (old_sx or old_sy):
        nsx, nsy = struct.unpack_from('<ii', d.plain, R + 1616)
        ck((nsx - old_sx, nsy - old_sy) == (30 * (dx - dy), 15 * (dx + dy)),
           '屏幕坐标 R+1616/1620 按 30(dx-dy)/15(dx+dy) 平移')
    nasx, nasx_y = struct.unpack_from('<ii', d.plain, R + 1632)
    if abs(old_ax - ox * 256) <= 256:
        ck(nasx - old_ax == dx * 256 and nasx_y - old_ay == dy * 256,
           '左角 lepton 镜像 R+1632/1636 平移一致')

    # 格占用：旧格不再含本楼 key / 0x80 位，新格全写本楼 key + 0x80 位
    old_leak = 0
    for i in range(w):
        for j in range(h):
            s = co.get((ox + i, oy + j))
            if s is None or (ox + i, oy + j) in [(spot[0] + ii, spot[1] + jj)
                                                 for ii in range(w) for jj in range(h)]:
                continue
            if struct.unpack_from('<I', d.plain, s + 0xF8)[0] == key:
                old_leak += 1
            if struct.unpack_from('<I', d.plain, s + 0x138)[0] & 0x80:
                old_leak += 1
    new_ok = 0
    for i in range(w):
        for j in range(h):
            s = co.get((spot[0] + i, spot[1] + j))
            if s is not None and struct.unpack_from('<I', d.plain, s + 0xF8)[0] == key \
                    and (struct.unpack_from('<I', d.plain, s + 0x138)[0] & 0x80):
                new_ok += 1
    ck(old_leak == 0, '旧地基格占用键与 0x80 掩码已清干净（泄漏 %d）' % old_leak)
    ck(new_ok == w * h, '新地基 %d/%d 格全部写入 key + 0x80 Building 位' % (new_ok, w * h))
    ck(len(d.cell_struct_slots(key)) == len(old_slots_before),
       'cell_struct_slots(key) 数量前后一致（%d → %d）' % (len(old_slots_before), len(d.cell_struct_slots(key))))

    # 3) 保存重开验证
    if do_save:
        tmp = os.path.join(tempfile.gettempdir(), '_ra2_drag_test_%d.SAV' % os.getpid())
        try:
            d.save(tmp, backup=False)
            d2 = SaveDoc(tmp)
            b2 = next((bb for bb in d2.buildings() if bb['base'] == b['base']), None)
            # base 在跨会话重开时可能因 CFB 流重组保持一致（明文不变 ⇒ 明文内偏移不变）
            if b2 is None:
                b2 = next((bb for bb in d2.buildings() if bb['type'] == b['type']
                           and (bb['x'], bb['y']) == spot), None)
            ck(b2 is not None and (b2['x'], b2['y']) == spot,
               '保存重开后建筑仍在新位置 %s' % ((b2 and (b2['x'], b2['y'])),))
            ck(len(d2.buildings()) == nb0 and len(d2.unit_records()) == nu0,
               '保存重开后建筑/单位总数不变（%d/%d）' % (len(d2.buildings()), len(d2.unit_records())))
            c2 = d2.cell_offsets()
            n2 = sum(1 for i in range(w) for j in range(h)
                     if (spot[0] + i, spot[1] + j) in c2
                     and struct.unpack_from('<I', d2.plain, c2[(spot[0] + i, spot[1] + j)] + 0xF8)[0] == key)
            ck(n2 == w * h, '保存重开后新地基格占用键仍为该楼 key（%d/%d）' % (n2, w * h))
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    # 4) 单位拖放体检 + 移动
    if nu0:
        urs = [u for u in d.unit_records() if isinstance(u.get('x'), int)]
        if urs:
            u = urs[0]
            uctx = d.drop_context()
            # 压建筑格必拦
            ob_cell = next(iter(uctx['bld_cells']), None)
            if ob_cell:
                ok_u, _ = d.check_unit_drop(u, ob_cell[0], ob_cell[1], ctx=uctx)
                ck(not ok_u, '单位拖到建筑地基格被 check_unit_drop 拦截')
            ok_u0, _ = d.check_unit_drop(u, -5, -5, ctx=uctx)
            ck(not ok_u0, '单位拖到 (-5,-5) 越界被拦截')
            uspot = None
            for r in range(1, 20):
                for ddx in range(-r, r + 1):
                    for ddy in range(-r, r + 1):
                        cand = (u['x'] + ddx, u['y'] + ddy)
                        if cand != (u['x'], u['y']) and d.check_unit_drop(u, cand[0], cand[1], ctx=uctx)[0]:
                            uspot = cand
                            break
                    if uspot:
                        break
                if uspot:
                    break
            if uspot:
                old_c = co.get((u['x'], u['y']))
                r = d.set_unit_cell(u, uspot[0], uspot[1])
                u2 = next((x for x in d.unit_records() if x['key'] == u['key']), None)
                ck(u2 is not None and (u2['x'], u2['y']) == uspot,
                   '单位 set_unit_cell 后坐标更新为 %s' % (uspot,))
                co2 = d.cell_offsets()
                new_s = co2[uspot]
                ck(struct.unpack_from('<I', d.plain, new_s + 0xF8)[0] == u['key'],
                   '单位新格 +0xF8 占用键已写入本机 key')
                if old_c is not None and old_c != new_s:
                    ck(struct.unpack_from('<I', d.plain, old_c + 0xF8)[0] != u['key'],
                       '单位旧格 +0xF8 占用键已清除')


print('--- A1. 小样本 core（含保存重开） ---')
test_core_one(os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV'), '小样本', do_save=True)
print('\n--- A2. SAVE0029 大档 core ---')
test_core_one(r'E:/YURI/SAVE0029.SAV', '大档', do_save=False)


# ==================== B. GUI 事件流测试 ====================
print('\n=== B. GUI 左键拖拽事件流 ===')
spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import game_ini  # noqa: E402
from ui.msg import messagebox  # noqa: E402

m.messagebox = messagebox
# 防止测试弹出模态框挂死
messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(AssertionError('弹了错误框: %r' % (a,)))
messagebox.showwarning = lambda *a, **k: None
messagebox.showinfo = lambda *a, **k: None
messagebox.askyesno = lambda *a, **k: False

app = m.App()
app.geometry('1400x900')
app.update()
if os.path.isdir(r'E:\YURI'):
    game_ini.clear_cache()
    app.apply_game_dir(r'E:\YURI', persist=False)
    m.SaveDoc.set_game_dir(r'E:\YURI')

sample = os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV')
app._set_doc(m.SaveDoc(sample))
app.nb.select(6)
app.update()
app.mv_scale = getattr(app, 'mv_scale', None)
# 强制走轻量网格视图（无地图分支），避免测试里重烘真图 12s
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
    """地图格中心 → event 用的客户端坐标 (x,y)（换算与 _mv_event_cell 一致）。"""
    dx, dy = app._mv_cell(gx, gy)
    s = st['scale']
    sx = s * app._mv_xscale()
    # _mv_cell 返回显示格整数坐标（左上角），格中心再加半格
    px = (dx + 0.5) * sx
    py = (dy + 0.5) * s
    return (int(px - app.mv_canvas.canvasx(0)), int(py - app.mv_canvas.canvasy(0)))


# 验证 _mv_event_cell 与 cell_to_screen 互逆
for gx, gy in [(ox, oy) for (ox, oy) in [(76, 51), (82, 50), (84, 52)]]:
    ex, ey = cell_to_screen(gx, gy)
    got = app._mv_event_cell(SimpleNamespace(x=ex, y=ey))
    ck(got == (gx, gy), '像素↔格换算互逆：(%d,%d) → 像素(%d,%d) → %s' % (gx, gy, ex, ey, got))

# 1. 单击（不拖动）：选中但不移动
b0 = next(b for b in app.doc.buildings() if b['type'] == 'GACNST')
src_b = (b0['x'], b0['y'])
# 点在 GACNST (4×4) 的偏移格 (+2,+3)，验证非左上角也能抓起
grab = (src_b[0] + 2, src_b[1] + 3)
ex, ey = cell_to_screen(*grab)
app._mv_left_press(SimpleNamespace(x=ex, y=ey))
app._mv_left_release(SimpleNamespace(x=ex, y=ey))
app.update()
ck(tuple(st['sel']) == grab and (app.doc.buildings()[0]['x'] is not None), '单击非左上角格正常选中，未触发移动')
ck(any((b['x'], b['y']) == src_b for b in app.doc.buildings()), '单击后原 4×4 建筑位置未变')

# 2. 拖动 4×4 建筑：press(grab) → 多次 motion → release(目标格) → 移动成功 + 截图
w4, h4 = app._mv_bld_size(b0)
tgt_b = None
for dx in range(5, 35):
    for dy in (-12, -8, -5, 6, 10):
        nx, ny = src_b[0] + dx, src_b[1] + dy
        ok, _ = app.doc.check_building_drop(b0, nx, ny)
        if ok:
            tgt_b = (nx, ny)
            break
    if tgt_b:
        break
ck(tgt_b is not None, 'GUI 找到 4×4 建筑可放目标格 %s' % (tgt_b,))

if tgt_b:
    ex0, ey0 = cell_to_screen(*grab)
    app._mv_left_press(SimpleNamespace(x=ex0, y=ey0))
    ck(getattr(app, '_mv_l_press', None) is not None
       and app._mv_l_press['kind'] == 'building', '按下非左上角格成功锁定建筑拖拽目标')
    # 中途 motion（>6px，进入拖拽态）
    mid = (src_b[0] + 8, src_b[1] + 8)
    mx, my = cell_to_screen(*mid)
    app._mv_left_motion(SimpleNamespace(x=mx, y=my))
    app.update()
    ghosts_mid = app.mv_canvas.find_withtag('dragghost')
    ck(len(ghosts_mid) > 10, '拖拽中途画出了地基预览 ghost（图元 %d 个）' % len(ghosts_mid))
    ck(app.mv_canvas.cget('cursor') == 'fleur', '拖拽中光标切为 fleur（移动）')

    # 移动到最终落点：鼠标要放在「目标锚点 + 抓起偏移」上，建筑左上角才精确落在 tgt_b
    b_off = app._mv_l_press['b_off']
    ck(b_off == (2, 3), '抓起偏移记录为 (2,3)（点在建筑非左上角）: %s' % (b_off,))
    hover_mouse = (tgt_b[0] + b_off[0], tgt_b[1] + b_off[1])
    ex1, ey1 = cell_to_screen(*hover_mouse)
    app._mv_left_motion(SimpleNamespace(x=ex1, y=ey1))
    app.update()
    # 把画布视口滚到 ghost 附近，保证截图能拍到预览框与标签
    try:
        s_sc = st['scale']
        total_w = max(1, int(st['canv'][0] * s_sc))
        total_h = max(1, int(st['canv'][1] * s_sc))
        gx_px, gy_px = app._mv_cell(*tgt_b)
        px_px = (gx_px + 2) * s_sc
        py_px = (gy_px + 2) * s_sc
        app.update_idletasks()
        vw = max(1, app.mv_canvas.winfo_width())
        vh = max(1, app.mv_canvas.winfo_height())
        app.mv_canvas.xview_moveto(max(0.0, (px_px - vw * 0.5) / float(total_w)))
        app.mv_canvas.yview_moveto(max(0.0, (py_px - vh * 0.5) / float(total_h)))
        app.update()
        bb_ghost = app.mv_canvas.bbox('dragghost')
        print('  ghost bbox = %s, 当前视口 xview=%s yview=%s' % (
            bb_ghost, app.mv_canvas.xview(), app.mv_canvas.yview()))
    except Exception as _ve:
        print('  (滚动视口跳过: %s)' % _ve)
    try:
        os.makedirs(os.path.join(HERE, '_selftest_out'), exist_ok=True)
        shot_path = os.path.join(HERE, '_selftest_out', 'map_drag_ghost.png')
        sys.path.insert(0, HERE)
        import _win_shot
        hwnd = int(app.wm_frame(), 16)
        _win_shot.shot(hwnd, shot_path)
        ck(os.path.isfile(shot_path) and os.path.getsize(shot_path) > 1000,
           '拖拽预览截图已保存：%s' % shot_path)
    except Exception as _se:
        print('  (截图跳过: %s)' % _se)

    # 视口滚动后客户端坐标变了，release 前按当前视口重算鼠标坐标
    ex1, ey1 = cell_to_screen(*hover_mouse)
    app._mv_left_release(SimpleNamespace(x=ex1, y=ey1))
    app.update()
    moved_b = [b for b in app.doc.buildings() if (b['x'], b['y']) == tgt_b and b['type'] == 'GACNST']
    ck(len(moved_b) == 1, '松手后 4×4 建筑落到目标格 %s' % (tgt_b,))
    ck(not app.mv_canvas.find_withtag('dragghost'), '松手后预览 ghost 图元已清空')
    ck(app.mv_canvas.cget('cursor') == '', '松手后光标恢复正常')
    ck('已把 建筑' in app.mv_info.cget('text'), '信息栏显示移动成功提示：%s' % app.mv_info.cget('text')[:40])

    # 3. 拖到另一栋建筑地基上 → 拦截不动
    other_b = next(b for b in app.doc.buildings() if b['type'] == 'GAPOWR')
    cur_b = moved_b[0]
    before_plain = bytes(app.doc.plain)
    exa, eya = cell_to_screen(cur_b['x'], cur_b['y'])
    exb, eyb = cell_to_screen(other_b['x'], other_b['y'])
    app._mv_left_press(SimpleNamespace(x=exa, y=eya))
    app._mv_left_motion(SimpleNamespace(x=exb, y=eyb))
    app._mv_left_release(SimpleNamespace(x=exb, y=eyb))
    app.update()
    ck(bytes(app.doc.plain) == before_plain and '未移动' in app.status.get(),
       '拖到另一栋建筑上被拒绝：明文未变，状态栏提示「%s」' % app.status.get()[:45])

# 4. 拖动一台单位到空格
u0 = next(u for u in app.doc.unit_records() if isinstance(u.get('x'), int) and u.get('x'))
u_tgt = None
uctx = app.doc.drop_context()
for dx in range(1, 30):
    for dy in range(1, 30):
        c = (u0['x'] + dx, u0['y'] + dy)
        if app.doc.check_unit_drop(u0, c[0], c[1], ctx=uctx)[0]:
            u_tgt = c
            break
    if u_tgt:
        break
if u_tgt:
    exa, eya = cell_to_screen(u0['x'], u0['y'])
    exb, eyb = cell_to_screen(*u_tgt)
    app._mv_left_press(SimpleNamespace(x=exa, y=eya))
    app._mv_left_motion(SimpleNamespace(x=exb, y=eyb))
    app._mv_left_release(SimpleNamespace(x=exb, y=eyb))
    app.update()
    u_now = next((u for u in app.doc.unit_records() if u['key'] == u0['key']), None)
    ck(u_now is not None and (u_now['x'], u_now['y']) == u_tgt,
       'GUI 左键拖拽单位 %s → %s 成功' % ((u0['x'], u0['y']), u_tgt))
else:
    ck(False, '未找到单位可落点')

# 5. 双击仍走选项窗（mock open_obj_options）
import ui.obj_options_dlg as _ood  # noqa: E402
called = []
_orig_open = _ood.open_obj_options
_ood.open_obj_options = lambda *a, **k: called.append((a[1], a[2]))
try:
    mb = next(b for b in app.doc.buildings() if (b['x'], b['y']) == tgt_b) if tgt_b else None
    if mb:
        exd, eyd = cell_to_screen(mb['x'], mb['y'])
        app.mv_open_options_at_click(SimpleNamespace(x=exd, y=eyd))
        ck(len(called) == 1 and called[0][0] == 'building', '双击建筑仍正常弹「建筑选项」窗逻辑')
finally:
    _ood.open_obj_options = _orig_open

# 6. 保存重开：把 GUI 内存里这份拖完的档另存到临时文件，重开核对全部位置
tmp_out = os.path.join(tempfile.gettempdir(), '_ra2_gui_drag_%d.SAV' % os.getpid())
try:
    app.doc.save(tmp_out, backup=False)
    d_re = SaveDoc(tmp_out)
    ok_all = True
    if tgt_b:
        ok_all = ok_all and any((b['type'] == 'GACNST' and (b['x'], b['y']) == tgt_b)
                                for b in d_re.buildings())
    if u_tgt:
        ok_all = ok_all and any((u['key'] == u0['key'] and (u['x'], u['y']) == u_tgt)
                                for u in d_re.unit_records())
    ck(ok_all, 'GUI 拖拽结果写盘后重新加载全部保持')
finally:
    if os.path.exists(tmp_out):
        os.remove(tmp_out)

app.destroy()
print('\n==== 总计：PASS %d / FAIL %d ====' % (len(PASS), len(FAIL)))
if FAIL:
    for f in FAIL:
        print('  FAIL:', f)
    sys.exit(1)
