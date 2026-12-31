# -*- coding: utf-8 -*-
"""真 App 自检：地形对象（树/石）「手持连刷」——粘到鼠标上、左键连续种、右键/Esc 取消（2027-01-01）。

对照单位/建筑/覆盖物连刷（`_mv_brush_st`）验证同款手感 + 攒批写入：
  1. 点「种树/放石」（`terr_panel.arm_tree_place`）⇒ 进入手持，按钮变「手持中」，状态栏提示已粘到鼠标；
  2. 鼠标移动 ⇒ 画布出现 brush_ghost（树贴图 + 绿框 + 树种名，真图下半透明贴图非空）；
  3. 左键连点 3 格（静默 240ms 前）⇒ 立即出现 brush_pending 残影、尚未写入存档；
     停手 240ms 后 **一次批量写入**（`SaveDoc.add_terrain_objects_batch`）→ 三格都成树、placed==3、残影清空；
  4. 已有树格 ⇒ 跳过不改；再点已放格 ⇒ 判为已放过跳过；
  5. 右键按下 ⇒ 先把待写队列落完再收回鼠标、按钮复原、ghost/残影清空、**不弹右键菜单**；
  6. Esc 同样能取消（也会先落完待写）；换档 `_mv_reset` 则**丢弃**待写不写入新档；
  7. 「更多 ▾」旧入口 `do_add_tree()` 立即种一棵仍可用；
  8. core：`add_terrain_objects_batch` 与逐棵 `add_terrain_object` 最终明文字节完全一致。

样本缺失自动跳过（不 FAIL）；只在临时副本内存里改，不动玩家文件。
运行：D:/py/python.exe _selftest_tree_brush.py
"""
import glob
import importlib.util
import io
import os
import shutil
import struct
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

TMP_DIR = tempfile.mkdtemp(prefix='ui_treebrush_')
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
    return types.SimpleNamespace(x=px - c.canvasx(0), y=py - c.canvasy(0))


def wait_flush(app, sec=3.0):
    t_end = time.time() + sec
    while time.time() < t_end:
        app.update()
        bst = getattr(app, '_mv_brush_st', None) or {}
        if not bst.get('tree_pending') and bst.get('tree_job') is None:
            break
        time.sleep(0.02)
    app.update()


# ── 0. core：批量写入 == 逐棵写入（逐字节一致）────────────────────────
def core_equiv():
    d1 = SaveDoc(TMP)
    d2 = SaveDoc(TMP)
    cells = d1.cell_offsets()
    trees = {(t.get('x'), t.get('y')) for t in d1.terrain_objects()}
    oc = d1.overlay_cells() or {}
    spots = []
    for x in range(30, 200):
        for y in range(30, 200):
            co = cells.get((x, y))
            if co is None or (x, y) in trees or (x, y) in oc:
                continue
            if struct.unpack_from('<I', d1.plain, co + d1.CELL_HEAD_OFF)[0] != 0:
                continue
            spots.append((x, y))
            if len(spots) >= 5:
                break
        if len(spots) >= 5:
            break
    if len(spots) < 5:
        print('  [SKIP] 样本找不到 5 个可用空格，跳过 core 等价断言')
        return True, spots
    for (x, y) in spots:
        d1.add_terrain_object('TREE01', x, y)
    r = d2.add_terrain_objects_batch('TREE01', spots)
    same = bytes(d1.plain) == bytes(d2.plain)
    chk(same and len(r['added']) == 5,
        'core：add_terrain_objects_batch 与逐棵 add_terrain_object 明文逐字节一致',
        'added=%d skipped=%d' % (len(r['added']), len(r['skipped'])))
    return same, spots


_core_ok, _spots = core_equiv()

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
    tree_names = list(panel.cb_tree_type['values'] or ())
    chk(bool(tree_names), '地形对象下拉有可选树种', tree_names[:4])
    if not tree_names:
        raise SystemExit('无树种，后续跳过')
    tname = 'TREE01' if 'TREE01' in tree_names else tree_names[0]
    panel.cb_tree_type.set(tname)

    # ── 找一块连排空地（无树/无覆盖物/占用链空）──────────────────────
    ts_xy = {(t.get('x'), t.get('y')) for t in (app.doc.terrain_objects() or [])}
    oc0 = app.doc.overlay_cells() or {}
    cells = app.doc.cell_offsets()
    maxx = max(x for x, _y in cells)
    maxy = max(y for _x, y in cells)

    def cell_free(x, y):
        co = cells.get((x, y))
        if co is None or (x, y) in ts_xy or (x, y) in oc0:
            return False
        return struct.unpack_from('<I', app.doc.plain, co + app.doc.CELL_HEAD_OFF)[0] == 0

    base = None
    for cx in range(30, max(31, maxx - 8)):
        for cy in range(30, max(31, maxy - 8)):
            if all(cell_free(cx + dx, cy + dy) for dx in range(0, 6) for dy in range(-1, 3)):
                base = (cx, cy)
                break
        if base:
            break
    chk(base is not None, '找到测试用空地', base)
    if base is None:
        raise SystemExit('无空地，后续跳过')
    n_tree0 = len(app.doc.terrain_objects())

    # ── 1. 点「种树/放石」→ 手持 ───────────────────────────────────
    panel.arm_tree_place()
    app.update()
    bst = app._mv_brush_st
    chk(bool(bst.get('on')) and bst.get('kind') == 'tree',
        '点「种树/放石」进入地形对象手持（kind=tree）', bst.get('kind'))
    chk(panel.btn_add_tr.cget('text') == '手持中', '按钮文字变「手持中」',
        panel.btn_add_tr.cget('text'))
    chk('已粘到鼠标上' in app.status.get(), '状态栏提示「已粘到鼠标上」', app.status.get()[:40])

    # ── 2. 鼠标移动 → ghost ────────────────────────────────────────
    e0 = mk_ev(app, base[0], base[1])
    app._mv_brush_motion(e0)
    app.update()
    chk(bst.get('cell') == (base[0], base[1]), '鼠标移动后手持格 = 鼠标所在格', bst.get('cell'))
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) >= 1,
        '画布出现 brush_ghost 图元（树贴图 + 绿框 + 名称）',
        len(app.mv_canvas.find_withtag('brush_ghost')))
    if app._mv_tm_on() and st.get('tm_ctx') is not None:
        img, _dx, _dy = app._mv_tree_ghost_photo(tname, 0.62)
        chk(img is not None, '真图下树半透明贴图 ghost 生成成功（有真实贴图）')
    else:
        print('  [SKIP] 非真图/无 tm_ctx，跳过树贴图 ghost 断言')

    # ── 3. 左键连点 3 格（240ms 静默前）：入队 + 残影，停手后批量落盘 ──
    cells3 = [(base[0] + i, base[1]) for i in range(3)]
    for gx, gy in cells3:
        e = mk_ev(app, gx, gy)
        app._mv_left_press(e)
    chk(len(bst.get('tree_pending') or []) == 3,
        '连点 3 格：全部进入待写队列（tree_pending==3）', len(bst.get('tree_pending') or []))
    chk(len(app.mv_canvas.find_withtag('brush_pending')) >= 3,
        '连点 3 格：画布立即出现待写入残影（brush_pending 图元）',
        len(app.mv_canvas.find_withtag('brush_pending')))
    chk(all(app.doc.terrain_at(x, y) is None for x, y in cells3),
        '静默窗口内尚未写入存档（延迟批量提交）')
    t0 = time.perf_counter()
    wait_flush(app, 6.0)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    got = [app.doc.terrain_at(x, y) for x, y in cells3]
    ok_types = [g.get('type') if g else None for g in got]
    chk(ok_types == [tname, tname, tname], '停手后批量写入：三格都成树', ok_types)
    chk(len(app.doc.terrain_objects()) == n_tree0 + 3,
        '树总数 +3', (n_tree0, len(app.doc.terrain_objects())))
    chk(int(bst.get('placed') or 0) == 3 and int(bst.get('skipped') or 0) == 0,
        '手持计数 placed==3 / skipped==0', (bst.get('placed'), bst.get('skipped')))
    chk(len(app.mv_canvas.find_withtag('brush_pending')) == 0, '写入后残影清空')
    chk(bool(bst.get('on')), '写入后仍在手持状态（可继续种）')
    print('   （3 棵批量写入+刷新共 %.0f ms）' % dt_ms)

    # 等节流局部刷新执行
    t_end = time.time() + 1.2
    while time.time() < t_end:
        app.update()
        time.sleep(0.03)
    info = getattr(app, '_last_terrain_patch_info', None)
    if app._mv_tm_on():
        chk(info is not None and info.get('mode') == 'patch',
            '批量种树后走局部增量刷新（未退化成全量重烘）', info)

    # ── 4. 已有树格 / 已放格 ⇒ 跳过 ─────────────────────────────────
    e_tree = mk_ev(app, cells3[0][0], cells3[0][1])
    sk0 = int(bst.get('skipped') or 0)
    app._mv_left_press(e_tree)
    chk(int(bst.get('skipped') or 0) == sk0 + 1 and int(bst.get('placed') or 0) == 3,
        '同一格再点：判为已放过 → 跳过', (bst.get('placed'), bst.get('skipped')))
    old_tree = next((t for t in app.doc.terrain_objects()
                     if (t.get('x'), t.get('y')) not in cells3), None)
    if old_tree is not None:
        e_old = mk_ev(app, old_tree['x'], old_tree['y'])
        sk1 = int(bst.get('skipped') or 0)
        app._mv_left_press(e_old)
        chk(int(bst.get('skipped') or 0) == sk1 + 1,
            '已有树的格：跳过不改', (old_tree['x'], old_tree['y']))

    # ── 5. 右键取消：先把待写落完，再收回；不弹右键菜单 ──────────────
    e_q = mk_ev(app, base[0] + 3, base[1])
    app._mv_left_press(e_q)
    chk(len(bst.get('tree_pending') or []) == 1, '取消前再点 1 格：进入待写队列')
    called = {'n': 0}
    orig_menu = app._mv_mark_context_menu

    def _spy_menu(ev):
        called['n'] += 1
        return orig_menu(ev)

    app._mv_mark_context_menu = _spy_menu
    e5 = mk_ev(app, base[0] + 4, base[1])
    r = app._mv_drag_start(e5)
    app.update()
    chk(r == 'break' and not app._mv_brush_st.get('on'), '右键按下：退出地形对象手持',
        app._mv_brush_st.get('on'))
    chk(app.doc.terrain_at(base[0] + 3, base[1]) is not None,
        '右键取消前已点下的树被落完（不丢）')
    chk(panel.btn_add_tr.cget('text') == '种树/放石', '右键取消后按钮复原「种树/放石」',
        panel.btn_add_tr.cget('text'))
    chk(len(app.mv_canvas.find_withtag('brush_ghost')) == 0
        and len(app.mv_canvas.find_withtag('brush_pending')) == 0,
        '右键取消后 ghost / 残影图元都已清除')
    chk(getattr(app, '_mv_r_press', None) is None, '右键取消不进入拖动平移状态')
    app._mv_drag_end(e5)
    app.update()
    chk(called['n'] == 0, '右键取消不弹右键菜单', called['n'])
    app._mv_mark_context_menu = orig_menu
    chk('已收回鼠标' in app.status.get(), '右键结束后状态栏给出放置汇总', app.status.get()[:46])

    # ── 6. Esc 取消（也落完待写）；换档丢弃待写 ─────────────────────
    panel.cb_tree_type.set(tname)
    panel.arm_tree_place()
    app.update()
    e6 = mk_ev(app, base[0] + 4, base[1])
    app._mv_left_press(e6)
    r2 = app._mv_brush_esc()
    app.update()
    chk(r2 == 'break' and not app._mv_brush_st.get('on'), 'Esc 同样收回鼠标',
        app._mv_brush_st.get('on'))
    chk(app.doc.terrain_at(base[0] + 4, base[1]) is not None, 'Esc 取消前也把已点下的树落完')

    panel.arm_tree_place()
    app.update()
    n_tree1 = len(app.doc.terrain_objects())
    e7 = mk_ev(app, base[0] + 5, base[1])
    app._mv_left_press(e7)
    chk(len(app._mv_brush_st.get('tree_pending') or []) == 1, '换档前点了 1 格（待写队列==1）')
    app._mv_reset(lazy=True)
    chk(not app._mv_brush_st.get('on') and not (app._mv_brush_st.get('tree_pending') or []),
        '换档 _mv_reset 收回手持并丢弃待写队列')
    chk(len(app.doc.terrain_objects()) == n_tree1
        and app.doc.terrain_at(base[0] + 5, base[1]) is None,
        '换档丢弃的待写没有写进存档')
    chk(panel.btn_add_tr.cget('text') == '种树/放石', '换档后按钮文字复原')
    app.update()

    # ── 7. 旧入口 do_add_tree 仍立即在选中格种一棵 ────────────────────
    panel.cb_tree_type.set(tname)
    panel.set_cell(base[0] + 5, base[1] + 1)
    panel.do_add_tree()
    app.update()
    t_now = app.doc.terrain_at(base[0] + 5, base[1] + 1)
    chk(t_now is not None and t_now.get('type') == tname,
        '「更多 ▾」旧入口 do_add_tree 仍立即种一棵（向后兼容）',
        t_now.get('type') if t_now else None)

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
