# -*- coding: utf-8 -*-
"""自检：纯源码直写单位（add_unit_by_synth）静态边界 + Swizzle 对账不变量 + 保存重载 + 参数正确性。"""
import os, sys, struct, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.editor_core import SaveDoc

def check(cond, msg, stats):
    stats[0] += 1
    if cond:
        print('  [OK]', msg)
    else:
        print('  [FAIL]', msg)
        stats[1] += 1

def swizzle_nonzero_values(doc, keys):
    """读取指定自键对应主记录的裸块内所有非 0 Swizzle 槽值（用于验证引用都有效）。"""
    szoffs = doc._swizzle_szoffs()
    pl = bytes(doc.plain)
    out = set()
    recs = [r for r in doc.unit_records() if r['key'] in keys]
    for r in recs:
        c = r['class']
        clsid = doc.SYNTH_INF_CLSID if c == 'infantry' else doc.SYNTH_UNIT_CLSID
        size, offs = szoffs[clsid]
        for mo in offs:
            v = struct.unpack_from('<I', pl, r['off'] + 20 + mo)[0]
            if v:
                out.add(v)
    return out

def test_on(path, label):
    print('== 测试样本:', label, os.path.basename(path))
    doc = SaveDoc(path, write_cache=False)
    stats = [0, 0]
    pl0 = bytes(doc.plain)
    orig_n = len(doc.unit_records())

    # 原生档非 0 Swizzle 值集合（原生档本身可被引擎加载 ⇒ 这些键都是有效上报键）
    all_orig_keys = [r['key'] for r in doc.unit_records()]
    native_vals = swizzle_nonzero_values(doc, set(all_orig_keys))
    logic_cp0, map_cp0 = doc._synth_find_layers()
    ln0, mn0 = struct.unpack_from('<I', pl0, logic_cp0)[0], struct.unpack_from('<I', pl0, map_cp0)[0]

    # 型号选择：GGI(Walk步兵, 通常本档无) 与 HTNK(Drive载具)
    ok_types = [t for t in ('GGI', 'HTNK') if doc.can_synth_unit(t)]
    check(len(ok_types) == 2, 'can_synth_unit 识别 GGI/HTNK 可用（%s）' % ok_types, stats)
    check(not doc.can_synth_unit('NO_SUCH_TYPE_99'), '未知型号 can_synth_unit=False', stats)

    house = None
    hk2 = None
    hkeys = sorted(k for k in doc.house_keys().values() if k)
    if len(hkeys) >= 2:
        # 选一个跟默认不同的 House（用其名字/键作为 house 参数，若 house_key_of 支持 key 传 key）
        hk2 = hkeys[-1]
        try:
            doc.house_key_of(hk2)
            house = hk2
        except Exception:
            house = None

    placed = []
    sapc_t = 'SAPC' if doc.can_synth_unit('SAPC') else 'HTNK'
    specs = [
        (sapc_t, True, None, 2),     # 若支持 Hover 则直接测 SAPC 两栖运兵车
        ('HTNK', False, house, 1),  # 载具、指定 house、老兵 veterancy=1
        ('GGI', True, None, None),
        ('HTK' if doc.can_synth_unit('HTK') else 'HTNK', False, None, 0),
    ]
    base_cell = None
    e_ground = next((r for r in doc.unit_records() if pl0[r['off']+172] == 1 and pl0[r['off']+168] == 2), doc.unit_records()[0])
    ex, ey = e_ground['x'], e_ground['y']
    spots = []
    for rad in range(1, 20):
        for dx in range(-rad, rad+1):
            for dy in range(-rad, rad+1):
                cx, cy = ex+dx, ey+dy
                if (cx, cy) in spots:
                    continue
                try:
                    if doc.cell_taken(cx, cy) or doc.terrain_at(cx, cy):
                        continue
                except Exception:
                    pass
                spots.append((cx, cy))
                if len(spots) >= len(specs):
                    break
            if len(spots) >= len(specs):
                break
        if len(spots) >= len(specs):
            break

    for i, (t, _, h, vet) in enumerate(specs):
        cx, cy = spots[i]
        inf = doc.add_unit_by_synth(t, cx, cy, house=h, veterancy=vet, auto_nudge=False)
        placed.append((inf, t, cx, cy, vet, h))

    new_keys = [p[0]['key'] for p in placed]
    check(len(set(new_keys)) == len(new_keys) and all(new_keys), '4 次连续直写自键互不重复且非 0', stats)
    check(all(p[0].get('method') == 'synth_direct' and p[0].get('scaffold_idle') is True for p in placed),
          '返回 info 标记 method=synth_direct 且不触发骨架非空闲警告', stats)

    # 重读记录核对
    d_recs = doc.unit_records()
    got = [r for r in d_recs if r['key'] in new_keys]
    check(len(got) == 4 and len(d_recs) == orig_n + 4, '内存 unit_records 增加 4 条且全部命中新键 (%d→%d)' % (orig_n, len(d_recs)), stats)
    xy_ok = all(any(r['key'] == p[0]['key'] and r['type'] == p[1] and r['x'] == p[2] and r['y'] == p[3] for r in got) for p in placed)
    check(xy_ok, '4 个新单位型号与落点坐标全部一致', stats)

    # 等级与 House 槽检查
    pl = bytes(doc.plain)
    vet_ok, house_ok = True, True
    for inf, t, cx, cy, vet, h in placed:
        r = next(x for x in got if x['key'] == inf['key'])
        # ★S-2（2026-12-30 源码审核）：等级真值 = Experience（G+0x164 float 0/1/2）+
        #   CurrentRanking（G+0x150 = 2-等级）
        if vet is not None:
            _exp = struct.unpack_from('<f', pl, r['off'] + doc.VET_EXP_OFF)[0]
            _rank = struct.unpack_from('<i', pl, r['off'] + doc.VET_RANK_OFF)[0]
            if _exp != float(vet) or _rank != 2 - vet:
                vet_ok = False
        want_hk = doc.house_key_of(h) if h else None
        if want_hk:
            vals = [struct.unpack_from('<I', pl, r['off'] + fo)[0] for fo in doc.UNIT_HOUSE_OFF]
            if not all(v == want_hk for v in vals):
                house_ok = False
    # ★出厂原地待命与伴随移动状态检查（防「直写单位不受控直冲」回归）
    idle_ok = True
    for inf, t, cx, cy, vet, h in placed:
        r = next(x for x in got if x['key'] == inf['key'])
        if struct.unpack_from('<i', pl, r['off'] + 20 + 172)[0] != 5 or struct.unpack_from('<i', pl, r['off'] + 20 + 1476)[0] != -1:
            idle_ok = False
        L = r['comp'] + 20
        lcls = bytes(pl[r['comp']:r['comp']+16]).hex()
        if lcls == '4427584a3998d111b70900a024ddafd1':
            if struct.unpack_from('<3i', pl, L+28) != (0,0,0) or struct.unpack_from('<3i', pl, L+40) != (0,0,0) or pl[L+52] != 0 or pl[L+54] != 0:
                idle_ok = False
        elif lcls == '4127584a3998d111b70900a024ddafd1':
            if struct.unpack_from('<3i', pl, L+52) != (0,0,0) or struct.unpack_from('<3i', pl, L+64) != (0,0,0) or pl[L+101] != 1:
                idle_ok = False
        elif lcls == '4227584a3998d111b70900a024ddafd1':
            if struct.unpack_from('<3i', pl, L+24) != (0,0,0) or struct.unpack_from('<d', pl, L+88)[0] != 1.0:
                idle_ok = False
    check(idle_ok, '新单位均为原地待命出厂态（CurrentMission=GUARD，伴随 Destination/HeadTo 清零，速度/轨道初值正确）', stats)
    check(vet_ok, 'veterancy 等级槽 (Experience +0x164 + CurrentRanking +0x150=2-vet) 写入正确', stats)
    check(house_ok, '指定所属方 House 双槽写入目标 House 自键', stats)

    # Logic 层与 Map 地面层都包含全部新键，且 count 各 +4
    ln1, mn1 = struct.unpack_from('<I', pl, logic_cp0)[0], struct.unpack_from('<I', pl, map_cp0)[0]
    # 注意层 count_pos 可能因主组插入而移位！用内容重定位校验
    lcp_new, mcp_new = doc._synth_find_layers()
    ln1, mn1 = struct.unpack_from('<I', pl, lcp_new)[0], struct.unpack_from('<I', pl, mcp_new)[0]
    lkeys = {struct.unpack_from('<I', pl, lcp_new + 4 + 4*k)[0] for k in range(ln1)}
    mkeys = {struct.unpack_from('<I', pl, mcp_new + 4 + 4*k)[0] for k in range(mn1)}
    check(ln1 == ln0 + 4 and mn1 == mn0 + 4 and all(k in lkeys and k in mkeys for k in new_keys),
          'Logic 层与地面层 count 各 +4 且包含全部 4 个新自键', stats)

    # Swizzle 对账模拟：新记录所有非 0 指针槽值 ∈ 原生有效键集合 ∪ 本批新增自键集合
    new_vals = swizzle_nonzero_values(doc, set(new_keys))
    allowed = native_vals | set(new_keys)
    # 目标类型键和 House 键也加入允许集（它们本来就是主向量对象自键，已在 native_vals 或主组里）
    bad = new_vals - allowed
    # native_vals 只来自单位，而 House/Type 自键也在新记录里：把它们显式补进已知合法集
    known_type_keys = {v['key'] for v in doc.unit_type_index().values()}
    known_house_keys = set(doc.house_keys().values())
    bad = new_vals - (native_vals | set(new_keys) | known_type_keys | known_house_keys)
    check(len(bad) == 0, '新记录全部非 0 Swizzle 槽值均可对账（无悬空指针，悬空=%d）' % len(bad), stats)

    # 保存临时档并重载验证
    tmp = os.path.join(tempfile.gettempdir(), 'synth_selftest_%d.SAV' % (abs(hash(label)) % 100000))
    doc.save(tmp, backup=False)
    d2 = SaveDoc(tmp, write_cache=False)
    got2 = [r for r in d2.unit_records() if r['key'] in new_keys]
    check(len(got2) == 4 and all(r['x'] is not None for r in got2),
          '另存为后重新读档：4 个新单位全部存在且坐标可解析', stats)
    # 在新档对象上再叠加直写一次（模拟连续编辑后再放）
    inf5 = d2.add_unit_by_synth('GGI' if doc.can_synth_unit('GGI') else got2[0]['type'], spots[0][0]+3, spots[0][1]+3, auto_nudge=True)
    check(inf5['key'] not in new_keys, '重载后的新档上继续直写第 5 个单位不撞键', stats)
    try:
        os.remove(tmp)
    except Exception:
        pass
    return stats

if __name__ == '__main__':
    tot = [0, 0]
    for p in (r'D:/YURI/SAVE01BE_修改.SAV', r'D:/YURI/SAVE6EC4.SAV', r'D:/YURI/SAVE2C3E.SAV'):
        if os.path.exists(p):
            s = test_on(p, p)
            tot[0] += s[0]; tot[1] += s[1]
    print('\nTOTAL: %d passed, %d failed' % (tot[0] - tot[1], tot[1]))
    sys.exit(1 if tot[1] else 0)
