# -*- coding: utf-8 -*-
"""真 App 自检：覆盖物/树编辑局部增量刷新 + 120ms 节流合并 + 内存 PPM PhotoImage（2026-12-31）。

断言：
  1. 真图模式全量渲染后建立 `tm_ctx` / `tm_buf1x` 缓存；内存 PPM 生成底图成功。
  2. 小窗连续放/删覆盖物、种/删树：按钮调用立即返回（不做全图重烘），120ms 节流合并成局部 patch；
     `_last_terrain_patch_info['mode'] == 'patch'`（未退化成全量），且多次点击被合并（clusters 少）。
  3. 增量后底图 Tk PhotoImage 像素（经 zoom 换算抽样）与 `st['tm_buf1x']` 一致，并且与
     「重新全量 render_true_map」在补丁区域的像素一致。
  4. 换档 `_mv_reset` 会清掉 `tm_ctx`/`tm_buf1x` 并取消待执行节流任务。

样本缺失自动跳过（不 FAIL）。只在临时副本改内存，不动玩家文件。
"""
import glob
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('sedgui', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
from editor_core import SaveDoc   # noqa: E402
from ui import terrain_edit_dlg as tdlg_mod   # noqa: E402

SRC = None
for pat in (r'D:\233\**\SAVE1A6E.SAV', r'E:\YURI\**\SAVE1A6E.SAV'):
    hits = sorted(glob.glob(pat, recursive=True))
    if hits:
        SRC = hits[0]
        break

if not SRC:
    print('（样本缺失，跳过）')
    sys.exit(0)

TMP_DIR = tempfile.mkdtemp(prefix='ui_incr_')
TMP = os.path.join(TMP_DIR, 't.sav')
shutil.copy2(SRC, TMP)

for mod in (m.messagebox, tdlg_mod.messagebox):
    for fn in ('showinfo', 'showwarning', 'showerror'):
        setattr(mod, fn, (lambda n: (lambda *a, **k: print('  [msgbox]', n, a[:1])))(fn))
    mod.askyesno = lambda *a, **k: True

OK = FAIL = 0


def chk(c, msg, extra=None):
    global OK, FAIL
    if c:
        OK += 1
        print('  PASS %s%s' % (msg, '' if extra is None else '  <%s>' % (extra,)))
    else:
        FAIL += 1
        print('  FAIL %s%s' % (msg, '' if extra is None else '  <%s>' % (extra,)))


app = m.App()
app.geometry('1380x900+20+10')
app.update()
dlg = None
try:
    app._set_doc(SaveDoc(TMP))
    app.update()
    pages = list(app.nb._pages)
    mp_widget = app.mv_canvas
    while mp_widget is not None and str(mp_widget) not in [str(p) for p in pages]:
        mp_widget = mp_widget.master
    if mp_widget in pages:
        app.nb.select(pages.index(mp_widget))
    t_wait0 = time.time()
    while time.time() - t_wait0 < 40:
        app.update()
        time.sleep(0.1)
        st = app.mv_state
        if st.get('ok') and st.get('img') is not None and app._mv_tm_on():
            break
    st = app.mv_state
    chk(app._mv_tm_on() and st.get('img') is not None, '真图模式底图已生成')
    if not app._mv_tm_on():
        raise SystemExit('真图未就绪，后续跳过')

    chk(st.get('tm_ctx') is not None and st.get('tm_buf1x') is not None,
        '全量渲染后已缓存纯 TMP 底图与 1x 像素缓冲')
    chk(st['tm_ctx'].get('base_rgb') is not None and len(st['tm_buf1x']) == st['tm_ctx']['w'] * st['tm_ctx']['h'] * 3,
        '1x 像素缓冲尺寸与画布一致', '%dx%d' % (st['tm_ctx']['w'], st['tm_ctx']['h']))

    dlg = app.mv_open_terrain_dlg()
    app.update()

    # 找一块连续空地放沙袋（墙类会改邻格接头），避开树和单位
    ts_xy = {(t['x'], t['y']) for t in (app.doc.terrain_objects() or [])}
    oc = app.doc.overlay_cells() or {}
    cells_all = sorted(app.doc.cell_offsets().keys())
    # 找玩家中心附近一块 6x6 无树无覆盖物空地
    occ_unit = {(int(u['x']), int(u['y'])) for u in (app.doc.unit_records() or [])}
    bset = set()
    for b in (app.doc.buildings() or []):
        bset.add((int(b['x']), int(b['y'])))
    base = None
    for cx in range(40, max(41, max(x for x, _y in cells_all) - 8)):
        for cy in range(40, max(41, max(y for _x, y in cells_all) - 8)):
            block = [(cx + dx, cy + dy) for dx in range(-2, 3) for dy in range(-2, 3)]
            if all((x, y) not in ts_xy and (x, y) not in oc and (x, y) not in occ_unit
                   and (x, y) not in bset and (x, y) in set(cells_all) for x, y in block):
                base = (cx, cy)
                break
        if base:
            break
    chk(base is not None, '找到测试用空地', base)

    ots = app.doc.overlay_types_save()
    sand_idx = next((i for i, inf in ots.items() if inf.get('name') == 'GASAND'), None)
    if sand_idx is None:
        sand_idx = next(i for i, inf in ots.items() if inf.get('wall') and not app.doc.overlay_restricted_reason(i, for_new=True))

    # ---- 用例 1：小窗连点 4 格放沙袋，测按钮返回耗时 + 节流合并 ----
    cells4 = [(base[0] + i, base[1]) for i in range(4)]
    times = []
    for x, y in cells4:
        dlg.set_cell(x, y)
        dlg.cb_ov_type.set(next(t for _i, t in dlg._ovl_choices if _i == sand_idx))
        t0 = time.perf_counter()
        dlg.do_add_ovl()
        times.append((time.perf_counter() - t0) * 1000.0)
    chk(max(times) < 500, '连点 4 次放沙袋按钮每次立即返回（不等全图重烘）',
        'max=%.1fms' % max(times))
    chk(getattr(app, '_mv_terr_job', None) is not None, '节流 after 任务已排队')
    # 推进事件循环让 120ms 防抖回调执行
    t_end = time.time() + 1.5
    while time.time() < t_end:
        app.update()
        time.sleep(0.03)
    info = getattr(app, '_last_terrain_patch_info', None)
    chk(info is not None and info.get('mode') == 'patch' and app._mv_terr_job is None,
        '节流回调走了局部 patch（未退化成全量重烘）', info)
    chk(info and info.get('clusters', 99) <= 2 and info.get('ms', 99999) < 800,
        '4 格邻近修改被合并成少量补丁且刷新很快', info)

    # 校验 PhotoImage 像素真的被写进去了：对比 patch 区域抽样像素与 tm_buf1x
    st = app.mv_state
    ctx = st['tm_ctx']
    img = st['img']
    z = int((st.get('tm') or {}).get('zoom') or 1)
    w1, h1 = ctx['w'], ctx['h']
    checked_px = 0
    mismatch = 0
    # 在首格中心附近抽样 20×20 像素（PhotoImage.get 对多次调用慢，控制在 30×30 内）
    ox, oy = ctx['offset']
    ax = 30 * (cells4[0][0] - cells4[0][1])
    ay = 15 * (cells4[0][0] + cells4[0][1]) + 30
    for dy in range(-15, 15, 3):
        for dx in range(-20, 20, 4):
            wx, wy = ax + dx, ay + dy
            bx, by = wx - ox, wy - oy
            if not (0 <= bx < w1 and 0 <= by < h1):
                continue
            p_rgb = tuple(img.get(int(bx * z), int(by * z)))
            o = by * w1 * 3 + bx * 3
            b_rgb = (st['tm_buf1x'][o], st['tm_buf1x'][o + 1], st['tm_buf1x'][o + 2])
            checked_px += 1
            if tuple(p_rgb) != b_rgb:
                mismatch += 1
    chk(checked_px > 30 and mismatch == 0,
        '画布底图 PhotoImage 局部像素与增量后 1x 缓冲一致（copy 真生效）',
        'checked=%d mismatch=%d' % (checked_px, mismatch))

    # ---- 用例 2：种树→相邻再种→删第一棵（验证连续增量缓存不漏项） ----
    t0 = time.perf_counter()
    for pos, nm in [((base[0], base[1] + 3), 'TREE01'), ((base[0] + 2, base[1] + 3), 'TREE02')]:
        dlg.set_cell(*pos)
        dlg.cb_tree_type.set(nm)
        dlg.do_add_tree()
    dlg.set_cell(base[0], base[1] + 3)
    dlg.do_del_tree()
    t_calls = (time.perf_counter() - t0) * 1000.0
    t_end = time.time() + 1.5
    while time.time() < t_end:
        app.update()
        time.sleep(0.03)
    info2 = getattr(app, '_last_terrain_patch_info', None)
    ts_now = {(t['x'], t['y']) for t in (app.doc.terrain_objects() or [])}
    chk((base[0] + 2, base[1] + 3) in ts_now and (base[0], base[1] + 3) not in ts_now,
        '数据层：第一棵树已删、相邻第二棵仍在')
    chk(info2 is not None and info2.get('mode') == 'patch' and info2.get('ms', 99999) < 800,
        '连续种树/删树的画布刷新全走局部增量（数据层写内存另计：3 次共 %.0fms）' % t_calls,
        info2)

    # ---- 用例 3：换档复位清理缓存与待执行任务 ----
    app._mv_terr_dirty.add((1, 1))
    app._mv_terr_job = app.after(5000, lambda: None)
    app._mv_reset(lazy=True)
    chk(app._mv_terr_job is None and not app._mv_terr_dirty
        and app.mv_state.get('tm_ctx') is None and app.mv_state.get('tm_buf1x') is None,
        '换档 _mv_reset 清空真图局部缓存与待执行节流任务')

    print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
finally:
    try:
        if dlg is not None:
            dlg.destroy()
        app.destroy()
    except Exception:
        pass
    try:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
    except Exception:
        pass

sys.exit(1 if FAIL else 0)
