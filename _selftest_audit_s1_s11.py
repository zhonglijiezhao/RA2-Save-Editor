# -*- coding: utf-8 -*-
"""自检：2026-12-30 源码审核 S-1..S-11 修复（docs/源码级审核-无源码推论专项-20261230.md）。

素材用 D:\\YURI\\SAVE01BE.SAV 与 D:\\YURI\\ALL01UMD.sav（缺哪个就跳过相关组，不 FAIL）。
全部只读加载 + 内存副本写入（不落盘，除 S-4 的临时存盘回读）。
"""
import os
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, '_pylibs'))
from core.editor_core import SaveDoc    # noqa: E402

S1 = r'D:\YURI\SAVE01BE.SAV'
S2 = r'D:\YURI\ALL01UMD.sav'
S9 = r'D:\YURI\SAVE0029.SAV'

OK = FAIL = 0


def chk(cond, msg):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [OK]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


def free_cell(d, avoid=()):
    co = d.cell_offsets()
    for xy in sorted(co):
        if xy in avoid:
            continue
        if struct.unpack_from('<I', d.plain, co[xy] + 248)[0] == 0 and not d.cell_taken(*xy):
            return xy
    raise RuntimeError('no free cell')


# ---------------------------------------------------------------- S-2 / S-4 / S-5 / S-7 / S-8
if os.path.exists(S1):
    print('== S-2 单位等级写入（Experience + CurrentRanking） ==')
    d = SaveDoc(S1)
    cell = free_cell(d)
    for vet in (0, 1, 2):
        r = d.add_unit_by_synth('E1', cell[0], cell[1], house=None, veterancy=vet)
        rec = [x for x in d.unit_records() if x['key'] == r['key']][0]
        exp = struct.unpack_from('<f', d.plain, rec['off'] + d.VET_EXP_OFF)[0]
        rank = struct.unpack_from('<i', d.plain, rec['off'] + d.VET_RANK_OFF)[0]
        chk(exp == float(vet) and rank == 2 - vet,
            'synth E1 vet=%d ⇒ Experience=%.1f, CurrentRanking=%d' % (vet, exp, rank))
        chk(rec.get('veterancy') == vet, 'unit_records() 读回 veterancy=%s' % rec.get('veterancy'))

    print('\n== S-1 synth 格占用（链头 + Flag + InfType） ==')
    rec = [x for x in d.unit_records() if x['key'] == r['key']][0]
    co = d.cell_offsets()
    cell_off = co[cell]
    chk(struct.unpack_from('<I', d.plain, cell_off + 248)[0] == rec['key'],
        '格 +248 = 新单位自键')
    chk(d.cell_kind(*cell) & 0x1F, 'Flag 有步兵位（实际 %#x）' % d.cell_kind(*cell))
    itype = struct.unpack_from('<i', d.plain, cell_off + 104)[0]
    chk(itype == d._unit_owner_idx(d.plain, rec['off']),
        'InfType(+104)=%d 与 Owner 的 HousesType 一致' % itype)

    print('\n== S-4 建筑耗能/工作（IsOn + IsPoweredOn，不写 WasOnline） ==')
    b = d.buildings()[0]
    p0 = d.building_power(b['base'])
    chk('mixed' not in p0, 'building_power 不再返回 mixed')
    was0 = p0['vals'][d.BLD_WASONLINE_OFF]
    r = d.set_building_power(False, base=b['base'])
    p1 = d.building_power(b['base'])
    chk(p1['vals'][d.BLD_ISON_OFF] == 0 and p1['vals'][d.BLD_ISPOWEREDON_OFF] == 0,
        'set(false) 写 IsOn=0 与 IsPoweredOn=0')
    chk(p1['vals'][d.BLD_WASONLINE_OFF] == was0, 'WasOnline 未被改写')
    chk('中间态' not in p1['text'], '文案不再出现"中间态"警告')
    d.set_building_power(True, base=b['base'])

    print('\n== S-5 所属方 player_ctrl 只写 IsPlayerControl ==')
    hs = d.country_order()
    nm0 = next(h['short'] for h in hs if h['short'] in d.house_keys())
    a0 = d.house_attr(nm0)
    d.set_house_attr(nm0, player_ctrl=True)
    a1 = d.house_attr(nm0)
    chk(a1['player_ctrl'] is True, 'player_ctrl 写入成功')
    chk(a1['cur_player'] == a0['cur_player'], 'IsHuman(+0x200) 保持原值')
    d.set_house_attr(nm0, player_ctrl=a0['player_ctrl'])

    print('\n== S-7 celltag_persist 读 G+0xB0 ==')
    nodes = d.celltag_nodes()
    by = d._tag_objs_by_key()
    good = tot = 0
    for nd in nodes[:40]:
        kt = struct.unpack_from('<I', d.plain, nd['node'] + 56)[0]
        off = by.get(kt)
        if off is None:
            continue
        tot += 1
        want = struct.unpack_from('<i', d.plain, off + 0xB0)[0]
        got = d.celltag_persist(nd['node'])
        if got == want:
            good += 1
    chk(tot > 0 and good == tot, 'celltag_persist 与 G+0xB0 直读一致（%d/%d）' % (good, tot))

    print('\n== S-8 set_unit_house：只写 Owner + 清 Captured 账本 ==')
    u = d.unit_records()[0]
    cur_hk = struct.unpack_from('<I', d.plain, u['off'] + 560)[0]
    nm8 = next(h['short'] for h in d.country_order()
               if d.house_key_of(h['short']) and d.house_key_of(h['short']) != cur_hk)
    hk = d.house_key_of(nm8)
    init0 = struct.unpack_from('<I', d.plain, u['off'] + 352)[0]
    r = d.set_unit_house(u, nm8)
    pl = d.plain
    chk(r.get('changed') == 1, '改归属有实际变化')
    chk(struct.unpack_from('<I', pl, u['off'] + 560)[0] == hk, 'Owner(+560) 写成目标 House')
    chk(struct.unpack_from('<I', pl, u['off'] + 352)[0] == init0, 'InitialOwner(+352) 默认不动')
    chk(struct.unpack_from('<i', pl, u['off'] + 200)[0] == 5, 'QueuedMission 排队 MISSION_GUARD(5)')
    chk('cleaned' in r and 'warnings' in r, '返回带 cleaned/warnings')

    print('\n== S-9 AttachCount 上限放宽 ==')
    sids = []
    for nd in d.celltag_nodes():
        pass
    try:
        sids = [ov['trigger_id'] for ov in d.attach_overview() if ov.get('trigger_id')]
    except Exception:
        sids = []
    if sids:
        sid = sids[0]
        try:
            rr = d.set_attach_count(sid, 70)
            chk(rr['new'] == 70, 'set_attach_count(70) 被接受（旧上限 64 会拒）')
        except Exception as e:
            chk(False, 'set_attach_count(70) 失败：%s' % e)
    else:
        print('  (无可用 CellTag 节点，跳过)')
else:
    print('SKIP S-2/S-4/S-5/S-7/S-8/S-9：缺 %s' % S1)

# ---------------------------------------------------------------- S-1 链表 / S-3 克隆
if os.path.exists(S2):
    print('\n== S-1 set_unit_cell 链表（ALL01UMD 多节点链） ==')
    d = SaveDoc(S2)
    co = d.cell_offsets()
    gm = {r['key']: r['off'] for r in d.unit_records()}
    chains = []
    for xy, o in co.items():
        h = struct.unpack_from('<I', d.plain, o + 248)[0]
        if not h:
            continue
        cur, n = h, 0
        while cur and cur in gm and n < 10:
            n += 1
            cur = struct.unpack_from('<I', d.plain, gm[cur] + 68)[0]
        if n >= 2:
            chains.append((xy, h, n))
    chk(len(chains) > 0, '找到多节点占用链 %d 个' % len(chains))
    if chains:
        xy, head, n = chains[0]
        rec = [r for r in d.unit_records() if r['key'] == head][0]
        old_next = struct.unpack_from('<I', d.plain, gm[head] + 68)[0]
        dst = free_cell(d, avoid=(xy,))
        r = d.set_unit_cell(rec, dst[0], dst[1])
        chk(struct.unpack_from('<I', d.plain, co[xy] + 248)[0] == old_next,
            '旧格链头改为自己的 Next（%#x）' % old_next)
        chk(struct.unpack_from('<I', d.plain, co[dst] + 248)[0] == head,
            '新格链头 = 该单位')
        chk(struct.unpack_from('<I', d.plain, gm[head] + 68)[0] == 0,
            '单位 Next 清 0（未跨格串链）')
        # 目标格 InfType（步兵）
        if rec['class'] == 'infantry':
            chk(struct.unpack_from('<i', d.plain, co[dst] + 104)[0]
                == d._unit_owner_idx(d.plain, rec['off']),
                '目标格 InfType = 步兵 Owner 的 HousesType')
        # 再搬链上的下一个对象（非链头成员）
        rest = [r for r in d.unit_records() if r['key'] == old_next]
        if rest and old_next in gm:
            r2 = rest[0]
            n2 = struct.unpack_from('<I', d.plain, gm[old_next] + 68)[0]
            dst2 = free_cell(d, avoid=(xy, dst))
            d.set_unit_cell(r2, dst2[0], dst2[1])
            chk(struct.unpack_from('<I', d.plain, co[xy] + 248)[0] == n2,
                '旧格链头（原 next 成员）搬走后链头改为 %#x' % n2)
            chk(struct.unpack_from('<I', d.plain, co[dst2] + 248)[0] == old_next,
                '新格链头 = 该 next 成员')

    print('\n== S-3 克隆容器登记（不再因 _key_tables 张数拒绝） ==')
    d2 = SaveDoc(S1) if os.path.exists(S1) else None
    if d2 is not None:
        cell = free_cell(d2)
        try:
            r = d2.add_unit_by_clone('E1', cell[0], cell[1])
            chk(r.get('tables') == 2, 'add_unit_by_clone 成功且登记 2 个对象层容器')
            chk(not any('只找到' in w for w in r.get('warnings', [])), '无"只找到 N 张"警告')
            # 新键在 Logic / Ground 层里
            lcp = mcp = None
            try:
                lcp, mcp = d2._synth_find_layers()
            except Exception:
                pass
            found_l = found_m = False
            if lcp is not None:
                n_l = struct.unpack_from('<I', d2.plain, lcp)[0]
                for i in range(n_l):
                    if struct.unpack_from('<I', d2.plain, lcp + 4 + 4 * i)[0] == r['key']:
                        found_l = True
                        break
            if mcp is not None:
                n_m = struct.unpack_from('<I', d2.plain, mcp)[0]
                for i in range(n_m):
                    if struct.unpack_from('<I', d2.plain, mcp + 4 + 4 * i)[0] == r['key']:
                        found_m = True
                        break
            chk(found_l and found_m, '新键已登记进 Logic 层与地面显示层')
        except Exception as e:
            chk(False, 'add_unit_by_clone 抛错：%s' % e)
else:
    print('SKIP S-1/S-3：缺 %s' % S2)

print('\n== S-8b 活动小队成员摘除（TeamClass::Remove） ==')
if os.path.exists(S9):
    def _team_inv(doc, tk):
        t = next((x for x in doc.live_team_objects() if x['key'] == tk), None)
        if t is None:
            return None
        urecs = {r['key']: r for r in doc.unit_records()}
        cur = struct.unpack_from('<I', doc.plain, t['off'] + 104)[0]
        n, seen = 0, set()
        while cur and cur not in seen:
            seen.add(cur)
            n += 1
            if cur not in urecs:
                break
            cur = struct.unpack_from('<I', doc.plain, urecs[cur]['off'] + 1516)[0]
        tot = struct.unpack_from('<i', doc.plain, t['off'] + 92)[0]
        q = struct.unpack_from('<6i', doc.plain, t['off'] + 156)
        return {'n': n, 'total': tot, 'qty': q, 'sumq': sum(q)}

    d9 = SaveDoc(S9)
    t9 = next((x for x in d9.live_team_objects() if x['total'] >= 3 and x['head']), None)
    chk(t9 is not None, '找到含≥3成员的活动小队（SAVE0029）')
    if t9:
        tk9 = t9['key']
        inv0 = _team_inv(d9, tk9)
        chk(inv0['n'] == inv0['total'] == inv0['sumq'],
            '初始不变量 链长==Total==ΣQuantity（%s）' % inv0)
        urecs = {r['key']: r for r in d9.unit_records()}
        head = struct.unpack_from('<I', d9.plain, t9['off'] + 104)[0]
        u_head = urecs[head]
        r = d9.detach_unit_from_team(u_head)
        chk(r['member_of_chain'] and r['unlinked_from'] == 'head', '摘链头成功')
        chk(struct.unpack_from('<I', d9.plain, t9['off'] + 104)[0] == r['next'],
            '链头改为被摘者的 next')
        chk(r['total_after'] == inv0['total'] - 1, 'Total −1')
        inv1 = _team_inv(d9, tk9)
        chk(inv1['n'] == inv1['total'] == inv1['sumq'], '摘后不变量保持（%s）' % inv1)
        chk(struct.unpack_from('<I', d9.plain, u_head['off'] + 1512)[0] == 0, '单位 Team=0')
        chk(struct.unpack_from('<I', d9.plain, u_head['off'] + 1516)[0] == 0, '单位 Member=0')
        chk(struct.unpack_from('<i', d9.plain, u_head['off'] + 196)[0] == -1,
            'SuspendedMission=-1')
        chk(d9.plain[u_head['off'] + 1740] == 1, 'IsDroppedFromTeam=1')
        rest = [x for x in d9.unit_records()
                if struct.unpack_from('<I', d9.plain, x['off'] + 1512)[0] == tk9]
        if rest:
            u2 = rest[0]
            r2 = d9.set_unit_house(u2, 'Russians')
            chk(r2.get('changed') == 1, 'set_unit_house 改所属方成功')
            chk(struct.unpack_from('<I', d9.plain, u2['off'] + 1512)[0] == 0,
                'set_unit_house 后 Team=0')
            inv2 = _team_inv(d9, tk9)
            chk(inv2['n'] == inv2['total'] == inv2['sumq'],
                'set_unit_house 后小队账本一致（%s）' % inv2)
        rest2 = [x for x in d9.unit_records()
                 if struct.unpack_from('<I', d9.plain, x['off'] + 1512)[0] == tk9]
        if rest2:
            rr = d9.remove_unit(rest2[0])
            chk((rr.get('team_detach') or {}).get('member_of_chain'),
                'remove_unit 先摘小队链（不再因 other 引用被拒）')
            inv3 = _team_inv(d9, tk9)
            chk(inv3['n'] == inv3['total'] == inv3['sumq'],
                'remove_unit 后小队账本一致（%s）' % inv3)
        tmp9 = os.path.join(tempfile.gettempdir(), '_s8b_team.SAV')
        d9.save(tmp9, backup=False)
        dr = SaveDoc(tmp9)
        inv4 = _team_inv(dr, tk9)
        chk(inv4['n'] == inv4['total'] == inv4['sumq'],
            '存盘回读后小队账本一致（%s）' % inv4)
        try:
            os.remove(tmp9)
        except Exception:
            pass
else:
    print('SKIP S-8b：缺 %s' % S9)

print('\n== S-10 / S-11 静态项 ==')
try:
    defs = {raw: sz for raw, sz, _o in SaveDoc._swizzle_defs()}
    tag_cls = bytes.fromhex('32e4f654ed09d211aca5006008055bb5')
    chk(defs.get(tag_cls) == 56, 'swizzle_slots.json TagClass size == 56（实际 %s）'
        % defs.get(tag_cls))
except Exception as e:
    chk(False, 'swizzle_defs 读取失败：%s' % e)
try:
    src = open(os.path.join(ROOT, 'ui', 'trigger_editor.py'), encoding='utf-8').read()
    chk('8997' in src and '4475' in src, 'trigger_editor 下拉含 8997 与 4475..4482')
except Exception as e:
    chk(False, 'trigger_editor 读取失败：%s' % e)

print('\n结果：绿 %d / 红 %d' % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
