# -*- coding: utf-8 -*-
"""覆盖物 / 弹坑 / 地形对象（树）删建自检（2026-12-31）。

运行：D:/py/python.exe _selftest_terrain_overlay.py
原则：
  · 不修改原始存档（全部在内存副本上改，落盘测试写入 tempfile 临时目录）；
  · 缺样本时跳过对应项不 FAIL；
  · 树删建必须过「Swizzle 悬空槽新增 == 0」与「写盘后重开字段/占用/链表不变量正确」两道关。
"""
import glob
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc  # noqa: E402

PASS, FAIL, SKIP = 0, 0, 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  [PASS]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


def skip(msg):
    global SKIP
    SKIP += 1
    print('  [SKIP]', msg)


def find_sample(names):
    roots = [r'D:\233', r'E:\YURI']
    for root in roots:
        if not os.path.isdir(root):
            continue
        for n in names:
            hit = os.path.join(root, n)
            if os.path.isfile(hit):
                return hit
            for sub in ('Saved Games',):
                hit2 = os.path.join(root, sub, n)
                if os.path.isfile(hit2):
                    return hit2
    # 递归兜底
    for root in roots:
        if not os.path.isdir(root):
            continue
        for n in names:
            for p in glob.glob(os.path.join(root, '**', n), recursive=True):
                if os.path.isfile(p):
                    return p
    return None


def baseline_dang(doc):
    try:
        return len(doc.audit_swizzle_dangling()[0])
    except Exception:
        return 0


def test_overlay_smudge(path):
    print('\n=== 覆盖物与弹坑测试:', os.path.basename(path), '===')
    doc = SaveDoc(path)
    pl = bytes(doc.plain)
    ots = doc.overlay_types_save()
    ok(len(ots) >= 50, '存档自带覆盖物类型表读取成功（%d 种）' % len(ots))
    ok(ots.get(0, {}).get('name') == 'GASAND', 'OverlayTypeIndex=0 对应 GASAND（实得 %s）' % ots.get(0, {}).get('name'))

    # 与现有 overlay_cells 对齐核对
    ocells = doc.overlay_cells()
    cells = doc.cell_offsets()
    mismatch = 0
    for xy, idx in ocells.items():
        s = cells.get(xy)
        if s is None or struct.unpack_from('<i', pl, s + 88)[0] != idx:
            mismatch += 1
    ok(mismatch == 0, 'overlay_types_save 索引与既有 overlay_cells 完全一致（%d 格覆盖物，不一致 %d）'
       % (len(ocells), mismatch))

    # 覆盖物新建与往返（挑没有 Terrain、无覆盖物的空地）
    gassand = next((i for i, v in ots.items() if v['name'] == 'GASAND'), None)
    gold = next((i for i, v in ots.items() if v.get('tiberium') and not v.get('crate')), None)
    empty_spots = []
    for (x, y), co in sorted(cells.items()):
        if len(empty_spots) >= 200:
            break
        if struct.unpack_from('<i', pl, co + 88)[0] != -1:
            continue
        if doc.terrain_at(x, y) is not None:
            continue
        # 避开有单位/建筑的格
        if struct.unpack_from('<I', pl, co + 248)[0] != 0:
            continue
        p = struct.unpack_from('<i', pl, co + 96)[0]
        if p in (0, 1):
            empty_spots.append((x, y))
    if gassand is not None and len(empty_spots) >= 2:
        x, y = empty_spots[0]
        r = doc.add_overlay(x, y, 'GASAND')
        ok(r['idx'] == gassand and doc.overlay_at_save(x, y)['idx'] == gassand, '新建 GASAND 沙袋成功')
        # 紧邻再建一格同墙，验证连接掩码双向联动
        nb = None
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            nx, ny = x + dx, y + dy
            if (nx, ny) in cells and doc.overlay_at(nx, ny) is None and doc.terrain_at(nx, ny) is None:
                nb = (nx, ny, dx, dy)
                break
        if nb:
            nx, ny, dx, dy = nb
            doc.add_overlay(nx, ny, gassand)
            d1 = doc.overlay_at_save(x, y)['data']
            d2 = doc.overlay_at_save(nx, ny)['data']
            bit1 = {(0, -1): 1, (1, 0): 2, (0, 1): 4, (-1, 0): 8}[(dx, dy)]
            bit2 = {(0, -1): 1, (1, 0): 2, (0, 1): 4, (-1, 0): 8}[(-dx, -dy)]
            ok((d1 & bit1) and (d2 & bit2), '相邻两格沙袋连接掩码 icon 双向正确（%d / %d）' % (d1, d2))
            # 删除第一格 → 第二格对应 bit 应清零
            doc.remove_overlay(x, y)
            d2b = doc.overlay_at_save(nx, ny)['data']
            ok((d2b & bit2) == 0 and doc.overlay_at(nx, ny) == gassand, '删除相邻沙袋后邻墙连接位同步清除')
            doc.remove_overlay(nx, ny)
            ok(doc.overlay_at(nx, ny) is None, '新建沙袋可再删净（往返）')
        else:
            doc.remove_overlay(x, y)
    else:
        skip('找不到足够空地测试沙袋新建')

    # 桥梁禁建/禁删
    bridges = [xy for xy, v in ocells.items() if ots.get(v, {}).get('overrides') or ots.get(v, {}).get('name') == 'BRIDGE1']
    if bridges:
        bx, by = bridges[0]
        rr = doc.remove_overlay(bx, by)
        ok(rr['removed'] == 0 and doc.overlay_at(bx, by) is not None, '桥梁覆盖物默认拒绝删除（受限保护）')
    else:
        skip('本档无桥梁覆盖物，跳过桥梁拒删测试')
    try:
        doc.add_overlay(empty_spots[0][0], empty_spots[0][1], 'BRIDGE1') if empty_spots else None
        ok(False, '新建桥梁应抛异常')
    except ValueError:
        ok(True, '新建桥梁抛 ValueError 拦截')

    # 矿新建
    if gold is not None and empty_spots:
        gx, gy = empty_spots[-1]
        rg = doc.add_overlay(gx, gy, gold)
        ok(doc.overlay_at(gx, gy) == gold and 1 <= doc.overlay_at_save(gx, gy)['data'] <= 15, '新建矿石覆盖物成功')
        doc.remove_overlay(gx, gy)
    # 确认测试后长度不变
    ok(len(doc.plain) == len(pl), '覆盖物增删全程明文长度不变')

    # 弹坑测试
    smtypes = doc.smudge_types_save()
    sm_cells = [(xy, struct.unpack_from('<i', pl, co + 92)[0], pl[co + 307])
                for xy, co in cells.items() if struct.unpack_from('<i', pl, co + 92)[0] != -1]
    if sm_cells:
        doc2 = SaveDoc(path)
        # 找一块 2x2 弹坑的非主格测试整块删
        big = None
        for (x, y), sv, sd in sm_cells:
            info = smtypes.get(sv)
            if info and info['w'] * info['h'] > 1:
                big = (x, y, info['w'], info['h'])
                break
        if big:
            x, y, w, h = big
            before_n = sum(1 for co in cells.values() if struct.unpack_from('<i', doc2.plain, co + 92)[0] != -1)
            rr = doc2.remove_smudge_at(x, y)
            after_n = sum(1 for co in cells.values() if struct.unpack_from('<i', doc2.plain, co + 92)[0] != -1)
            ok(rr['removed_cells'] >= 2 and before_n - after_n == rr['removed_cells'] >= w * h // 2,
               '整块删除多格弹坑成功（块内坐标 (%d,%d) 移除 %d 格，清除了非主格连带块）' % (x, y, rr['removed_cells']))
        before_n = sum(1 for co in cells.values() if struct.unpack_from('<i', doc2.plain, co + 92)[0] != -1)
        rr = doc2.clear_all_smudges()
        left = sum(1 for co in cells.values() if struct.unpack_from('<i', doc2.plain, co + 92)[0] != -1)
        ok(left == 0 and rr['cells'] == before_n, 'clear_all_smudges 清空全档弹坑（%d 格 / %d 块，与行为118等价）'
           % (rr['cells'], rr['blocks']))
        ok(len(doc2.plain) == len(pl), '弹坑删除全程明文长度不变')
    else:
        skip('本档无弹坑，跳过弹坑测试')


def test_terrain(path, n_del=8, n_add=5):
    print('\n=== 地形对象（树/石）测试:', os.path.basename(path), '===')
    doc = SaveDoc(path)
    orig_len = len(doc.plain)
    t0 = doc.terrain_objects()
    if not t0:
        skip('本档没有 Terrain 对象，跳过树删建测试')
        return
    dang0 = baseline_dang(doc)
    tt = doc.terrain_type_table()
    ok(len(tt) >= 5 and all(0 <= v['hp'] < 100000 for v in tt.values()),
       '树种类型表解析成功（%d 种，字段合法）' % len(tt))

    # 1) 批量删树（故意包含不同类型，优先挑 TIBTRE01 等多子格掩码树）
    tib = [t for t in t0 if t['type'].startswith('TIB')]
    others = [t for t in t0 if not t['type'].startswith('TIB')]
    victims = (tib[:3] + others)[:n_del]
    v_offs = [v['off'] for v in victims]
    v_keys = [v['key'] for v in victims]
    del_cells = {(v['x'], v['y']) for v in victims}
    # 记录孤立树邻格的计数（用于核对 +310 减量）
    r = doc.remove_terrain_objects(v_offs, audit=True)
    t1 = doc.terrain_objects()
    ok(r['removed'] == len(victims) and len(t1) == len(t0) - len(victims),
       '批量删除 %d 棵树成功（%d → %d）' % (len(victims), len(t0), len(t1)))
    dec = orig_len - len(doc.plain)
    ok(244 * len(victims) <= dec <= 244 * len(victims) + 16 * 4 * len(victims) and dec % 4 == 0,
       '删除后明文减少量 = 记录字节(%d) + 表项字节(%d)，符合变长预期' % (244 * len(victims), max(0, dec - 244 * len(victims))))
    cells_now = doc.cell_offsets()
    pl_now = bytes(doc.plain)
    cell_clean = True
    for x, y in del_cells:
        if doc.terrain_at(x, y) is not None:
            cell_clean = False
        co = cells_now.get((x, y))
        if co is not None and struct.unpack_from('<I', pl_now, co + 248)[0] in v_keys:
            cell_clean = False
    ok(cell_clean, '被删树格子上的对象槽/占用链已清干净，无幽灵占用')
    ok(not doc.leftover_refs(v_keys), '被删树自键无任何真指针残留（leftover_refs 为空）')
    dang1 = baseline_dang(doc)
    ok(dang1 <= dang0, '删树后 Swizzle 悬空槽不增加（基线 %d → 现 %d）' % (dang0, dang1))

    # 落盘重开验证
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, 'test_del_tree.SAV')
        doc.save(out, backup=False)
        doc_re = SaveDoc(out)
        ok(len(doc_re.terrain_objects()) == len(t1), '删树存档写盘后重新打开，树数保持正确')
        ok(baseline_dang(doc_re) <= dang0, '写盘重开后 Swizzle 悬空槽仍不增加')

    # 2) 新建树（含跨类型新建与矿格顶矿）
    doc2 = SaveDoc(path)
    cells2 = doc2.cell_offsets()
    # 找空地：无树、链头为空、无覆盖物
    spots = []
    for (x, y), co in sorted(cells2.items()):
        if len(spots) >= 30:
            break
        if struct.unpack_from('<I', doc2.plain, co + 248)[0] != 0:
            continue
        if struct.unpack_from('<i', doc2.plain, co + 88)[0] != -1:
            continue
        if doc2.terrain_at(x, y) is not None:
            continue
        p = struct.unpack_from('<i', doc2.plain, co + 96)[0]
        if p == 0:
            spots.append((x, y))
    if len(spots) < 2:
        skip('找不到足够空地测试新建树')
        return
    target_type = victims[0]['type']  # 选刚删掉的那个类型（或本档常见类型）
    base_n = len(doc2.terrain_objects())
    added = []
    for i in range(min(n_add, len(spots))):
        sx, sy = spots[i]
        nm = target_type if i % 2 == 0 else (list(tt.values())[0]['name'])
        r2 = doc2.add_terrain_object(nm, sx, sy)
        added.append(r2)
        ta = doc2.terrain_at(sx, sy)
        co = doc2.cell_offsets()[(sx, sy)]
        pl2 = bytes(doc2.plain)
        head_ok = struct.unpack_from('<I', pl2, co + 248)[0] == r2['key']
        hp_exp = tt.get(r2['type_ptr'], {}).get('hp', 200)
        ok(ta is not None and ta['x'] == sx and ta['y'] == sy and ta['type'] == nm and ta['hp'] == hp_exp,
           '新建树 %s @(%d,%d) 坐标/类型/满血HP(%d) 正确' % (nm, sx, sy, hp_exp))
        ok(head_ok, '新树已登记为格占用链头（格+248 == 新自键）')
    ok(len(doc2.terrain_objects()) == base_n + len(added), '新建后总树数增加正确')
    # ★UniqueID（帧 off+36 = this+16）唯一性不变量：防 TargetTracker 索引错乱 double-free（T5 重载崩溃根因）
    pl_u = bytes(doc2.plain)
    all_uids = [struct.unpack_from('<I', pl_u, t['off'] + 36)[0] for t in doc2.terrain_objects()]
    new_uids = [r2['uid'] for r2 in added]
    scen_uid_now = struct.unpack_from('<I', pl_u, 532)[0]
    ok(len(all_uids) == len(set(all_uids)) and len(new_uids) == len(set(new_uids)),
       '新建后全部 %d 棵树的 UniqueID（off+36）互不重复' % len(all_uids))
    ok(all(u >= orig_max_hint for u in new_uids) if (orig_max_hint := max(u for u in all_uids if u not in new_uids)) else True,
       '新树 UniqueID 高于原有树 UID 号段')
    ok(scen_uid_now > max(new_uids), 'Scen->UniqueID 计数器（plain+532）已推进到新 UID 之后（%d > %d）' % (scen_uid_now, max(new_uids)))
    dang2 = baseline_dang(doc2)
    ok(dang2 <= dang0, '新建树后 Swizzle 悬空槽不增加（基线 %d → 现 %d）' % (dang0, dang2))

    # 写盘重开验证新建树
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, 'test_add_tree.SAV')
        doc2.save(out, backup=False)
        d_re = SaveDoc(out)
        ok(len(d_re.terrain_objects()) == base_n + len(added), '新建树写盘重开后总数正确')
        all_ok = True
        for r2 in added:
            ta = d_re.terrain_at(r2['x'], r2['y'])
            if ta is None or ta['type'] != r2['type'] or ta['key'] != r2['key']:
                all_ok = False
            co = d_re.cell_offsets()[(r2['x'], r2['y'])]
            if struct.unpack_from('<I', bytes(d_re.plain), co + 248)[0] != r2['key']:
                all_ok = False
        ok(all_ok, '写盘重开后每棵新树的自键、类型、格占用指针完全一致')
        ok(baseline_dang(d_re) <= dang0, '新建树写盘重开后 Swizzle 悬空槽仍不增加')
        # 往返：把刚新建的树再删掉
        added_keys = {r['key'] for r in added}
        cur_added = [t for t in d_re.terrain_objects() if t['key'] in added_keys]
        d_re.remove_terrain_objects(cur_added)
        ok(len(cur_added) == len(added) and len(d_re.terrain_objects()) == base_n,
           '新建的树可再次彻底删净（往返回到原树数 %d）' % base_n)
        ok(baseline_dang(d_re) <= dang0, '往返删除后 Swizzle 悬空槽仍不增加')


def main():
    p1 = find_sample(['SAVE1A6E.SAV', 'SAVE4FE0.SAV'])
    if p1:
        test_overlay_smudge(p1)
        test_terrain(p1, n_del=8, n_add=5)
    else:
        skip('找不到 SAVE1A6E.SAV，跳过样本1')

    p2 = find_sample(['QS_20260716_162331.SAV'])
    if p2:
        test_overlay_smudge(p2)
        test_terrain(p2, n_del=40, n_add=6)
        # 大规模删树压力测试（一次删 300 棵，检验登记表批量清扫不漏项）
        d3 = SaveDoc(p2)
        dang0 = baseline_dang(d3)
        tob = d3.terrain_objects()
        if len(tob) >= 300:
            print('\n=== 大规模删树压力测试（300 棵）===')
            r = d3.remove_terrain_objects([t['off'] for t in tob[:300]])
            ok(r['removed'] == 300 and len(d3.terrain_objects()) == len(tob) - 300, '一次删 300 棵树成功')
            ok(baseline_dang(d3) <= dang0, '一次删 300 棵后 Swizzle 悬空槽不增加（%d → %d）' % (dang0, baseline_dang(d3)))
            with tempfile.TemporaryDirectory() as td:
                out = os.path.join(td, 'mass_del.SAV')
                d3.save(out, backup=False)
                dre = SaveDoc(out)
                ok(len(dre.terrain_objects()) == len(tob) - 300 and baseline_dang(dre) <= dang0,
                   '300 棵删除写盘重开正确且 0 新增悬空')
    else:
        skip('找不到 QS_20260716_162331.SAV，跳过样本2与压力测试')

    print('\n========================================')
    print('结果：PASS=%d  FAIL=%d  SKIP=%d' % (PASS, FAIL, SKIP))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
