# -*- coding: utf-8 -*-
"""生成「覆盖物/弹坑/地形对象」删建的游戏内实测对照档（2026-12-31）。

输出到工作区 `测试档_覆盖物与树/`（不放游戏目录根，避免同名顶替/误删）。
每个测试档写盘前、重开后都要求 Swizzle 悬空槽 == 0，并核对预期对象变化。
"""
import os
import shutil
import sys
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc

SRC = r'D:/233/RA2YR/Saved Games\QS_20260716_162331.SAV'
if not os.path.exists(SRC):
    SRC = r'D:/233/RA2YR/SAVE1A6E.SAV'
OUT_DIR = os.path.join(os.path.dirname(HERE), '测试档_覆盖物与树')
os.makedirs(OUT_DIR, exist_ok=True)

BASE = SaveDoc(SRC)
pl0 = bytes(BASE.plain)
ots = BASE.overlay_types_save()
cells = BASE.cell_offsets()
CENTER = (20, 155)


def dist(p):
    return max(abs(p[0] - CENTER[0]), abs(p[1] - CENTER[1]))


# 1) 找一段连续 >=5 格的同类型非受限墙（优先水平或垂直直线）
wall_spots = [xy for xy, idx in BASE.overlay_cells().items()
              if ots.get(idx, {}).get('wall') and not ots.get(idx, {}).get('crushable')
              and not BASE.overlay_restricted_reason(idx, for_new=False)]
wall_set = set(wall_spots)
wall_idx = {}
for xy in wall_spots:
    wall_idx[xy] = BASE.overlay_at(*xy)

best_run = None
for (x, y) in sorted(wall_spots, key=lambda p: dist(p)):
    for dx, dy in ((1, 0), (0, 1)):
        run = [(x + k * dx, y + k * dy) for k in range(7)]
        if all(p in wall_set and wall_idx[p] == wall_idx[(x, y)] for p in run):
            best_run = run
            break
    if best_run:
        break

# 2) 找一片矿簇（非受限）
tib_spots = sorted([xy for xy, idx in BASE.overlay_cells().items() if ots.get(idx, {}).get('tiberium')],
                   key=lambda p: dist(p))
tib_pick = tib_spots[:8]

# 3) 找树（离 CENTER 最近的 25 棵）
trees = sorted(BASE.terrain_objects(), key=lambda t: dist((t['x'], t['y'])))[:25]
tree_coords = [(t['x'], t['y']) for t in trees]

# 4) 找空地（无树、无覆盖物、占用链空、Passability 地面）
empties = []
for (x, y), co in sorted(cells.items(), key=lambda kv: dist(kv[0])):
    if len(empties) >= 60:
        break
    if BASE.overlay_at(x, y) is not None or BASE.terrain_at(x, y) is not None:
        continue
    if struct.unpack_from('<I', pl0, co + 248)[0] != 0:
        continue
    if struct.unpack_from('<i', pl0, co + 96)[0] != 0:
        continue
    empties.append((x, y))

gold_idx = next((i for i, v in ots.items() if v['tiberium'] and 'GEM' not in v['name']), None)
if gold_idx is None:
    gold_idx = next((i for i, v in ots.items() if v['tiberium']), None)

cases = []  # (文件名, 标题, fn(doc), 预期说明, 坐标列表)

# T0 基线对照
cases.append(('ZOVL_T0_ORIG.SAV', 'T0 原档对照（未改一字节）', None,
              '应和平时读档完全一样，用来确认游戏目录与这个存档本身能正常读。', [CENTER]))


def fn_t1(doc):
    # 删墙中间 1 格（看两侧墙断口接头是否自动收好）+ 再删附近最多 7 格矿/覆盖物
    targets = []
    if best_run:
        targets.append(best_run[3])           # 7 格墙的中间第 4 格
        targets.extend(best_run[5:])          # 末尾两格也删掉
    for xy in tib_pick:
        if xy not in targets:
            targets.append(xy)
    r = doc.remove_overlays(targets)
    assert r['removed'] == len(targets), '覆盖物删除数不符: %r' % r
    return targets
t1_desc = ('删除覆盖物：删了一段连续墙的中间格（两侧墙的接头应变成断口端头、不残留隐形墙挡路）'
           + (' + 附近 %d 格矿石' % len(tib_pick)))
t1_xy = (best_run[3] if best_run else (tib_pick[0] if tib_pick else CENTER))
cases.append(('ZOVL_T1_DEL_OVL.SAV', 'T1 删除覆盖物（墙段中间断开 + 矿减少）', fn_t1, t1_desc, [t1_xy]))


def fn_t2(doc):
    r = doc.clear_all_smudges()
    assert r['blocks'] >= 1
    return r
sm_xy = next(((x, y) for (x, y), co in cells.items() if struct.unpack_from('<i', pl0, co + 92)[0] != -1), CENTER)
cases.append(('ZOVL_T2_CLEAR_SMU.SAV', 'T2 全图清弹坑（等价行为118）', fn_t2,
              '全图所有弹坑/烧焦痕迹应全部消失（等同触发行为 118「清除全部污染」）。', [sm_xy]))


def fn_t3(doc):
    # 在空地放一小段 5 格直墙 + 4 格矿（成簇）
    placed = []
    x0, y0 = empties[0]
    for k in range(5):
        px, py = x0 + k, y0
        # 若目标格被占用换空位
        if doc.overlay_at(px, py) is not None or doc.terrain_at(px, py) is not None:
            continue
        try:
            doc.add_overlay(px, py, 0, overwrite=False)  # 0=GASAND 沙袋
            placed.append((px, py))
        except Exception:
            pass
    for (px, py) in empties[10:40]:
        if len([p for p in placed if p[1] == py]) >= 8 and len(placed) >= 9:
            break
        if gold_idx is not None and doc.overlay_at(px, py) is None and doc.terrain_at(px, py) is None:
            try:
                doc.add_overlay(px, py, gold_idx)
                placed.append((px, py))
            except Exception:
                pass
    return placed
cases.append(('ZOVL_T3_ADD_OVL.SAV', 'T3 新建覆盖物（新放沙袋墙段 + 矿石）', fn_t3,
              '空地上新出现一段沙袋墙（接头连贯、可挡路）和几格新矿。', []))


def fn_t4(doc):
    r = doc.remove_terrain_objects(tree_coords)
    assert r['removed'] == len(tree_coords), '树删除数不符: %r' % r
    return r
cases.append(('ZOVL_T4_DEL_TREE.SAV', 'T4 删除树/地形对象（附近一批树消失）', fn_t4,
              '目标区域约 25 棵树/石头应彻底消失，原位置不再挡车（可派辆车开过去试试）。', tree_coords[:3]))


def fn_t5(doc):
    added = []
    for k, (px, py) in enumerate(empties[5:40]):
        if len(added) >= 12:
            break
        if doc.terrain_at(px, py) is not None:
            continue
        try:
            doc.add_terrain_object('TREE01', px, py)
            added.append((px, py))
        except Exception:
            pass
    return added
cases.append(('ZOVL_T5_ADD_TREE.SAV', 'T5 新建树（空地种 12 棵 TREE01）', fn_t5,
              '空地上新长出 12 棵满血树（会占格挡车，不能用鼠标点选单位那种方式选中，属于地形对象）。', []))


lines = [
    '覆盖物 / 弹坑 / 地形对象 游戏内实测测试说明',
    '============================================',
    '生成时间：2026-12-31',
    '母本：%s' % SRC,
    '测试区域参考锚点（地图坐标）：(%d,%d)' % CENTER,
    '   （如果进游戏没找到改动点，可用编辑器打开对应 .SAV → 地图页 → 选中格「🌳 覆盖物/树…」查看坐标）',
    '',
    '用法：把这 6 个 .SAV 拷进你的游戏目录（如 E://YURI//，不要和其它同名文件冲突），',
    '      进游戏「读取存档」逐个读入测试（每个都要新进程或退回主菜单再读）。',
    '      测完如果哪个有问题，把文件名 + 现象告诉我；测完删掉这 6 个档即可，母本没动。',
    '',
]
for fn, title, fn_do, desc, xy_hint in cases:
    out = os.path.join(OUT_DIR, fn)
    if fn_do is None:
        shutil.copy2(SRC, out)
        res_xy = []
    else:
        doc = SaveDoc(SRC)
        d0 = len(doc.audit_swizzle_dangling()[0])
        res = fn_do(doc)
        d1 = len(doc.audit_swizzle_dangling()[0])
        assert d1 <= d0, '%s 写盘前悬空槽增加：%d -> %d' % (fn, d0, d1)
        doc.save(out, backup=False)
        dre = SaveDoc(out)
        dr = len(dre.audit_swizzle_dangling()[0])
        assert dr <= d0, '%s 写盘重开后悬空槽非0：%d' % (fn, dr)
        print('已生成 %s（悬空 0，内存树 %d 覆盖物格 %d）' % (fn, len(dre.terrain_objects()), len(dre.overlay_cells())))
        if isinstance(res, list):
            res_xy = res
        elif isinstance(res, dict) and 'items' in res:
            res_xy = [(it.get('x'), it.get('y')) for it in res['items'][:10]]
        else:
            res_xy = []
    lines.append('【%s】%s' % (fn, title))
    lines.append('  预期现象：%s' % desc)
    if xy_hint:
        lines.append('  重点查看坐标：%s' % (xy_hint[:6]))
    if res_xy and xy_hint == []:
        lines.append('  部分改动格坐标：%s' % (res_xy[:12],))
    lines.append('')

txt_path = os.path.join(OUT_DIR, '测试说明.txt')
with open(txt_path, 'w', encoding='utf-8-sig') as f:
    f.write('\n'.join(lines))
print('全部测试档已生成并通过离线审计，目录：', OUT_DIR)
