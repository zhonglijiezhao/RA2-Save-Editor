# -*- coding: utf-8 -*-
"""纯 Python 像素对拍自检：`patch_true_map` 局部补丁 == 全量 `render_true_map` 重烘（2026-12-31）。

不依赖 Tk。对同一份存档内存副本连续做：
  种树 → 邻近再种树（验证 ctx 清单缓存回写）→ 删其中一棵 → 放覆盖物 → 删覆盖物 → 相邻放两道墙 → 拆一道墙，
每步都对「增量 patch 更新后的 1x 缓冲」与「当前状态重新全量渲染的 1x 缓冲」做逐字节比较。
另测 `render_true_map` 抽取 `_build_ovl_items`/`_build_tree_items` 后默认路径（无 layers_cb）正常。

样本/游戏目录缺失自动跳过（不 FAIL）。只在内存改 `doc`，绝不写盘。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import tile_render as tr   # noqa: E402
from editor_core import SaveDoc   # noqa: E402

OK = FAIL = 0


def chk(c, msg, extra=None):
    global OK, FAIL
    if c:
        OK += 1
        print('  PASS %s%s' % (msg, '' if extra is None else '  <%s>' % (extra,)))
    else:
        FAIL += 1
        print('  FAIL %s%s' % (msg, '' if extra is None else '  <%s>' % (extra,)))


SAV = None
for p in (r'D:\233\RA2YR\SAVE1A6E.SAV', r'E:\YURI\SAVE1A6E.SAV'):
    if os.path.isfile(p):
        SAV = p
        break
GAME = next((g for g in (r'D:\YURI', r'D:\233', r'E:\YURI')
             if os.path.isfile(os.path.join(g, 'ra2md.mix'))), None)

if not SAV or not GAME:
    print('（样本或游戏目录缺失，跳过）')
    sys.exit(0)

doc = SaveDoc(SAV)
mp = doc.terrain_from_save('NEWURBAN')
vfs = tr.GameVfs(GAME, extra_dirs=[os.path.dirname(SAV)])
cap = {}


def on_layers(w, h, buf, ctx):
    ctx['base_rgb'] = bytes(buf)
    cap['ctx'] = ctx


def cur_ovl():
    oc = doc.overlay_cells() or {}
    od = doc.overlay_data_cells() or {}
    return {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}


def cur_trees():
    return [(t.get('x'), t.get('y'), t.get('type')) for t in (doc.terrain_objects() or [])]


w, h, buf1, meta = tr.render_true_map(
    GAME, '', vfs=vfs, scale=1, mp=mp, overlays=cur_ovl(), terrain_objs=cur_trees(),
    draw_overlays=True, draw_trees=True, draw_entities=False, layers_cb=on_layers)
chk(cap.get('ctx') is not None and len(buf1) == w * h * 3, '全量渲染 + layers_cb 捕获纯 TMP 底图成功', '%dx%d' % (w, h))

# 默认无 layers_cb 路径与带 layers_cb 路径输出完全一致（验证抽取重构零影响）
w0, h0, b0, _m0 = tr.render_true_map(
    GAME, '', vfs=vfs, scale=1, mp=mp, overlays=cur_ovl(), terrain_objs=cur_trees(),
    draw_overlays=True, draw_trees=True, draw_entities=False)
chk((w0, h0) == (w, h) and bytes(b0) == bytes(buf1), '默认路径（无 layers_cb）像素逐字节不变')


def case(label, dirty):
    t0 = time.perf_counter()
    pr = tr.patch_true_map(cap['ctx'], buf1, cur_ovl(), cur_trees(), dirty)
    ms = (time.perf_counter() - t0) * 1000.0
    if pr is None:
        chk(False, label + '：patch 未走兜底（应返回局部矩形）')
        return
    bx0, by0, dw, dh, _pb = pr
    _w2, _h2, bref, _m2 = tr.render_true_map(
        GAME, '', vfs=vfs, scale=1, mp=mp, overlays=cur_ovl(), terrain_objs=cur_trees(),
        draw_overlays=True, draw_trees=True, draw_entities=False)
    eq = bytes(buf1) == bytes(bref)
    chk(eq and dw * dh < w * h * 0.05, '%s：局部补丁像素与全量重烘逐字节一致' % label,
        '%dx%d, %.1fms' % (dw, dh, ms))


cells = sorted(doc.cell_offsets().keys())
ts_xy = {(t['x'], t['y']) for t in doc.terrain_objects()}
oc_xy = set(cur_ovl().keys())
if ts_xy:
    cx0 = sum(x for x, _y in ts_xy) / len(ts_xy)
    cy0 = sum(y for _x, y in ts_xy) / len(ts_xy)
    free = min((c for c in cells if c not in ts_xy and c not in oc_xy),
               key=lambda c: (c[0] - cx0) ** 2 + (c[1] - cy0) ** 2)
else:
    free = next(c for c in cells if c not in oc_xy)
print('测试格 =', free)

doc.add_terrain_object('TREE01', free[0], free[1])
case('A1 加一棵树', [free])
f2 = (free[0] + 2, free[1])
try:
    doc.add_terrain_object('TREE02', f2[0], f2[1])
    case('A2 邻近格连续加第二棵树（测缓存清单更新）', [f2])
except ValueError as e:
    print('  （邻格有占用链，跳过 A2：%s）' % e)

doc.remove_terrain_at(free[0], free[1])
case('A3 删掉第一棵树（第二棵保留）', [free])

ots = doc.overlay_types_save()
ov_idx = next((idx for idx, info in ots.items()
               if not doc.overlay_restricted_reason(idx, for_new=True)
               and not info.get('wall') and not info.get('tiberium')), None)
if ov_idx is not None:
    try:
        doc.add_overlay(free[0], free[1], ov_idx)
        case('B1 放覆盖物', [free])
        doc.remove_overlay(free[0], free[1])
        case('B2 删覆盖物', [free])
    except Exception as e:
        print('  （覆盖物测试跳过：%s）' % e)

wall_idx = next((idx for idx, info in ots.items()
                 if info.get('wall') and not doc.overlay_restricted_reason(idx, for_new=True)), None)
if wall_idx is not None:
    try:
        doc.add_overlay(free[0], free[1], wall_idx)
        doc.add_overlay(free[0] + 1, free[1], wall_idx)
        case('C1 相邻放两道墙（墙接头联动）', [free, (free[0] + 1, free[1])])
        doc.remove_overlay(free[0], free[1])
        case('C2 拆一道墙（邻墙接头帧恢复）', [free])
    except Exception as e:
        print('  （墙接头测试跳过：%s）' % e)

print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
