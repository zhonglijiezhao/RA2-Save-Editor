# -*- coding: utf-8 -*-
"""真 App 自检：覆盖物「手持连刷」——粘到鼠标上、左键连续放、右键/Esc 取消（2026-12-31）。

对照单位/建筑连刷（`_mv_brush_st`）验证覆盖物同款手感：
  1. 点「放置」（`terr_panel.arm_ovl_place`）⇒ 进入手持，按钮变「手持中」，状态栏提示已粘到鼠标；
  2. 鼠标移动 ⇒ 画布出现 brush_ghost（格子高亮 + 覆盖物名，真图下还有半透明覆盖物贴图）；
  3. 左键点 3 格 ⇒ 连续放 3 个，doc.overlay_at 三格都等于选中类型，placed==3；
  4. 已有覆盖物格（未勾「替换」）⇒ 跳过不改；勾「替换」⇒ 覆盖成功；
  5. 树/石头格 ⇒ 跳过（引擎规则不许叠放）；
  6. 右键按下 ⇒ 取消手持、清 ghost、按钮复原，**不弹右键菜单**；
  7. Esc 同样能取消；换档 `_mv_reset` 也会自动收回鼠标；
  8. 「更多 ▾」里的旧入口 `do_add_ovl()` 立即放一个仍然可用（向后兼容）。

样本缺失自动跳过（不 FAIL）；只在临时副本内存里改，不动玩家文件。
运行：D:/py/python.exe _selftest_ovl_brush.py
"""
import glob
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import time
import types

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

TMP_DIR = tempfile.mkdtemp(prefix='ui_ovlbrush_')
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


def mk_ev(app, gx, gy):
    """构造画布客户区坐标事件，使 canvasx/canvasy 正好落在格 (gx, gy) 的绘制中心。"""
    c = app.mv_canvas
    px, py = app._mv_placed_px(gx, gy)
    app._mv_center_canvas_px(px, py)
    app.update_idletasks()
    ex = px - c.canvasx(0)
    ey = py - c.canvasy(0)
    return types.SimpleNamespace(x=ex, y=ey)


app = m.App()
app.geometry('1380x900+20+10')
app.update()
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
        if st.get('ok') and st.get('img') is not None:
            break
    app.update()
    st = app.mv_state
    chk(bool(st.get('ok')), '存档/地图就绪', 'tm=%s' % app._mv_tm_on())

    panel = app.mv_open_terrain_dlg()
    app.update()
    chk(panel is not None and panel.cb_ov_type.get() != '', '覆盖物面板已就绪并默认选了类型',
        panel.cb_ov_type.get())

    # ── 找一片测试空地（无树/无覆盖物/无单位/无建筑）──────────────────
    ts_xy = {(t.get('x'), t.get('y')) for t in (app.doc.terrain_objects() or [])}
    oc0 = app.doc.overlay_cells() or {}
    cells = app.doc.cell_offsets()
    unit_xy = {(int(u['x']), int(u['y'])) for u in (app.doc.unit_records() or [])
               if isinstance(u.get('x'), int)}
    bld_xy = set()
    for b in (app.doc.buildings() or []):
        if not isinstance(b.get('x'), int):
            continue
        try:
            bw, bh = app._mv_bld_size(b)
        except Exception:
            bw = bh = 1
        for dx in range(max(1, bw)):
            for dy in range(max(1, bh)):
                bld_xy.add((b['x'] + dx, b['y'] + dy))
    maxx = max(x for x, _y in cells)
    maxy = max(y for _x, y in cells)
    base = None
    for cx in range(30, max(31, maxx - 8)):
        for cy in range(30, max(31, maxy - 8)):
            block = [(cx + dx, cy + dy) for dx in range(-1, 5) for dy in range(-1, 3)]
            if all((x, y) in cells and (x, y) not in ts_xy and (x, y) not in oc0
                   and (x, y) not in unit_xy and (x, y) not in bld_xy for x, y in block):
                base = (cx, cy)
                break
        if base:
            break
    chk(base is not None, '找到测试用空地', base)
    if base is None:
        raise SystemExit('无空地，后续跳过')

    ots = app.doc.overlay_types_save()
    sand_idx = next((i for i, inf in ots.items() if inf.get('name') == 'GASAND'), None)
    if sand_idx is None:
        sand_idx = next(i for i, inf in ots.items()
                        if inf.get('wall') and not app.doc.overlay_restricted_reason(i, for_new=True))
    sand_txt = next((t for i, t in panel._ovl_choices if i == sand_idx), None)
    chk(sand_txt is not None, '覆盖物下拉里能选到沙袋', sand_txt)

    # ── 1. 点「放置」→ 手持 ─────────────────────────────────────────
    panel.cb_ov_type.set(sand_txt)
    panel.arm_ovl_place()
    app.update()
    bst = app._mv_brush_st
    chk(bool(bst.get('on')) and bst.get('kind') == 'ovl',
        '点「放置」进入覆盖物手持（kind=ovl）', bst.get('kind'))
    chk(panel.btn_add_ov.cget('text') == '手持中', '按钮文字变「手持中」',
        panel.btn_add_ov.cget('text'))
    chk('已粘到鼠标上' in app.status.get(), '状态栏提示「已粘到鼠标上」', app.status.get()[:40])

    # ── 2. 鼠标移动 → ghost 出现 ───────────────────────────────────
    e0 = mk_ev(app, base[0], base[1])
    app._mv_brush_motion(e0)
    app.update()
    chk(bst.get('cell') == (base[0], base[1]), '鼠标移动后手持格 = 鼠标所在格', bst.get('cell'))
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) >= 1,
        '画布出现 brush_ghost 图元（格子高亮 + 名称）',
        len(app.mv_canvas.find_withtag('brush_ghost')))
    if app._mv_tm_on() and st.get('tm_ctx') is not None:
        img, _dx, _dy = app._mv_ovl_ghost_photo('GASAND', sand_idx, 0)
        chk(img is not None, '真图下覆盖物半透明贴图 ghost 生成成功（有真实贴图）')
    else:
        print('  [SKIP] 非真图/无 tm_ctx，跳过覆盖物贴图 ghost 断言')

    # ── 3. 左键连续放 3 格 ─────────────────────────────────────────
    cells3 = [(base[0] + i, base[1]) for i in range(3)]
    for gx, gy in cells3:
        e = mk_ev(app, gx, gy)
        app._mv_left_press(e)
        app.update()
    app.update()
    got = [app.doc.overlay_at(x, y) for x, y in cells3]
    chk(got == [sand_idx, sand_idx, sand_idx], '左键连点 3 格：三格都写入选中覆盖物', got)
    chk(int(bst.get('placed') or 0) == 3 and int(bst.get('skipped') or 0) == 0,
        '手持计数 placed==3 / skipped==0', (bst.get('placed'), bst.get('skipped')))
    chk(bool(bst.get('on')), '连放后仍在手持状态（可继续放）')
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) >= 1, '放置后 ghost 仍在画布上')

    # 等 120ms 节流回调执行，确认走了局部增量刷新
    t_end = time.time() + 1.2
    while time.time() < t_end:
        app.update()
        time.sleep(0.03)
    info = getattr(app, '_last_terrain_patch_info', None)
    if app._mv_tm_on():
        chk(info is not None and info.get('mode') == 'patch',
            '手持连放走局部增量刷新（未退化成全量重烘）', info)
    # 局部刷新后 ghost 应被补回最上层
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) >= 1, '局部刷新后 ghost 仍在画布上')

    # ── 4. 已有覆盖物格：未勾替换 → 跳过；勾替换 → 覆盖成功 ──────────
    e1 = mk_ev(app, base[0], base[1])
    app._mv_left_press(e1)
    app.update()
    chk(int(bst.get('skipped') or 0) == 1 and int(bst.get('placed') or 0) == 3,
        '同一格再点：判为已放过 → 跳过（placed 仍为 3，skipped==1）',
        (bst.get('placed'), bst.get('skipped')))
    # 找一个别的类型用于替换
    other_idx = next((i for i, t in panel._ovl_choices
                      if i != sand_idx and not app.doc.overlay_restricted_reason(i, for_new=True)), None)
    if other_idx is not None:
        other_txt = next(t for i, t in panel._ovl_choices if i == other_idx)
        panel.cb_ov_type.set(other_txt)
        panel.var_ov_overwrite.set(False)
        panel.arm_ovl_place()          # 重新手持（未勾替换）
        app.update()
        bst = app._mv_brush_st
        e2 = mk_ev(app, base[0], base[1])
        app._mv_left_press(e2)
        app.update()
        chk(app.doc.overlay_at(base[0], base[1]) == sand_idx and int(bst.get('skipped') or 0) == 1,
            '新类型 + 未勾「替换」：已有覆盖物格被跳过、原覆盖物不变',
            app.doc.overlay_at(base[0], base[1]))
        # 勾「替换」再手持
        panel.var_ov_overwrite.set(True)
        panel.arm_ovl_place()
        app.update()
        bst = app._mv_brush_st
        e3 = mk_ev(app, base[0], base[1])
        app._mv_left_press(e3)
        app.update()
        chk(app.doc.overlay_at(base[0], base[1]) == other_idx and int(bst.get('placed') or 0) == 1,
            '勾「替换」后同格再点：成功覆盖为新类型',
            (app.doc.overlay_at(base[0], base[1]), other_idx))
        panel.var_ov_overwrite.set(False)
    else:
        print('  [SKIP] 样本里没有第二个可放覆盖物类型，跳过替换断言')

    # ── 5. 树/石头格 → 跳过 ─────────────────────────────────────────
    tree_cell = next((c for c in sorted(ts_xy) if c in cells
                      and app.doc.overlay_at(c[0], c[1]) is None), None)
    panel.cb_ov_type.set(sand_txt)
    panel.arm_ovl_place()
    app.update()
    bst = app._mv_brush_st
    if tree_cell is not None:
        e4 = mk_ev(app, tree_cell[0], tree_cell[1])
        app._mv_left_press(e4)
        app.update()
        chk(app.doc.overlay_at(tree_cell[0], tree_cell[1]) is None and int(bst.get('skipped') or 0) == 1,
            '树/石头格：跳过且不写入覆盖物', tree_cell)
    else:
        print('  [SKIP] 样本没找到树格，跳过树格断言')

    # ── 6. 右键取消：不弹右键菜单 ───────────────────────────────────
    called = {'n': 0}
    orig_menu = app._mv_mark_context_menu

    def _spy_menu(ev):
        called['n'] += 1
        return orig_menu(ev)

    app._mv_mark_context_menu = _spy_menu
    e5 = mk_ev(app, base[0] + 3, base[1])
    r = app._mv_drag_start(e5)
    app.update()
    chk(r == 'break' and not app._mv_brush_st.get('on'), '右键按下：退出覆盖物手持',
        app._mv_brush_st.get('on'))
    chk(panel.btn_add_ov.cget('text') == '放置', '右键取消后按钮复原「放置」',
        panel.btn_add_ov.cget('text'))
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) == 0, '右键取消后 ghost 图元已清除')
    chk(getattr(app, '_mv_r_press', None) is None, '右键取消不进入拖动平移状态')
    app._mv_drag_end(e5)
    app.update()
    chk(called['n'] == 0, '右键取消不弹右键菜单', called['n'])
    app._mv_mark_context_menu = orig_menu
    chk('已收回鼠标' in app.status.get(), '右键结束后状态栏给出放置汇总', app.status.get()[:40])

    # ── 7. Esc 取消 + 换档自动收回 ──────────────────────────────────
    panel.cb_ov_type.set(sand_txt)
    panel.arm_ovl_place()
    app.update()
    chk(bool(app._mv_brush_st.get('on')), '再次点「放置」重新进入手持')
    r2 = app._mv_brush_esc()
    app.update()
    chk(r2 == 'break' and not app._mv_brush_st.get('on'),
        'Esc 同样收回鼠标', app._mv_brush_st.get('on'))
    panel.arm_ovl_place()
    app.update()
    app._mv_reset(lazy=True)
    chk(not app._mv_brush_st.get('on'), '换档 _mv_reset 自动收回手持')
    chk(panel.btn_add_ov.cget('text') == '放置', '换档后按钮文字复原')

    # ── 8. 旧入口 do_add_ovl 仍可立即在选中格放一个 ──────────────────
    panel.set_cell(base[0] + 4, base[1])
    panel.cb_ov_type.set(sand_txt)
    panel.do_add_ovl()
    app.update()
    chk(app.doc.overlay_at(base[0] + 4, base[1]) == sand_idx,
        '「更多 ▾」旧入口 do_add_ovl 仍立即放一个（向后兼容）',
        app.doc.overlay_at(base[0] + 4, base[1]))

    print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
finally:
    try:
        app.destroy()
    except Exception:
        pass
    try:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
    except Exception:
        pass

sys.exit(1 if FAIL else 0)
