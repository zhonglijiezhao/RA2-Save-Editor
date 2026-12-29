# -*- coding: utf-8 -*-
"""P1 原版（.SAV）修复回归自检（2026-12-30）：
  P1-5 建筑归属：只写当前 Owner（o+544）并同步 House Buildings/专属向量与电力；不动 WhoLastHurtMe（o+1344）
       与 InitialOwner（o+336，默认）；house_power 固定写 st+0x53B8 不按数值改锚。
  P1-6 House Buildings：流解析器精确定位（12 家 count_off 互不重复且落在各自 House 块内，含 n=0 阵营）；
       `_house_bld_keys` 按当前 Owner 筛。
  P1-7 删建筑：去掉全文「前 4B 为 1 删 8B」盲删兜底后，删除仍有 leftover_refs=={}、可保存重开。
  P1-8 行为参数：静态槽（arg=0 不漂槽）、71/72 float、TechnoID 25B 长串与清槽、129/132 Value2@+92、
       copy_trigger 全字段保留、set_action 后 _objs 缓存同步刷新。

样本铁律：只读本机已有存档，找不到含 HouseClass 与行为的样本打印 SKIP 并以 0 退出。
"""
import glob
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc, action_arg_off, ACT_VAR_OFF, OBJ_ARG_OFF  # noqa: E402

OK = FAIL = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s%s' % (msg, '' if extra is None else ('  -> %r' % (extra,))))


def pick_sample():
    pats = [
        r'C:\Users\zhao5\Desktop\1RA2存档分析工具\_备份存档\SAVE770G*.sav',
        r'E:\YURI\*\*.SAV',
        os.path.join(HERE, '_exp', '*.SAV'),
    ]
    for pat in pats:
        for p in sorted(glob.glob(pat, recursive=True)):
            try:
                d = SaveDoc(p, write_cache=False)
                if len(d.house_keys()) >= 6 and len(d.actions()) >= 10 and len(d.buildings()) >= 4:
                    return p
            except Exception:
                continue
    return None


def house_flow_exact(doc):
    frames = doc._house_class_frames()
    if len(frames) < 2:
        return False
    for i, (st, _k, _p) in enumerate(frames[:-1]):
        lay = doc._house_stream_by_st(st)
        if not lay or lay['end'] != frames[i + 1][0]:
            return False
    return True


def main():
    sp = pick_sample()
    if not sp:
        print('SKIP: 缺少满足条件的 .SAV 样本')
        return 0
    print('测试样本：%s' % sp)

    print('== P1-5 / P1-6 归属、Buildings 流槽与电力 ==')
    d = SaveDoc(sp, write_cache=False)
    houses = d.houses()
    bls = {}
    ok_in = True
    for h in houses:
        lay = d._house_stream_by_key(h['short'])
        bl = d.house_build_list(h['short'])
        if not lay or not bl or not bl[3]:
            ok_in = False
            break
        if not (lay['st'] < bl[0] < bl[2] and bl[2] + 4 * bl[1] <= lay['end']):
            ok_in = False
        bls[h['short']] = bl[0]
    chk(ok_in, '全部所属方 house_build_list 返回精确槽（exact=True）且落在各自 House 流内')
    chk(len(set(bls.values())) == len(houses), '各所属方 Buildings count_off 互不相同（无错拿别家表）')

    blds = d.buildings_of_house(None)
    cand = next((b for b in blds if b['type'] == 'GAPOWR'), blds[0])
    new_short = next(h['short'] for h in houses if h['key'] != cand['owner'] and h['short'] not in ('Neutral', 'Special'))
    old_hkey = cand['owner']
    new_hkey = d.house_keys()[new_short]
    bkey = cand['key']
    pl0 = bytes(d.plain)
    g0 = next(g for g in d._bld_group()[0] if struct.unpack_from('<I', pl0, g + 16)[0] == bkey)
    whl0 = struct.unpack_from('<I', pl0, g0 + 16 + 1344)[0]
    init0 = struct.unpack_from('<I', pl0, g0 + 16 + 336)[0]
    old_power0 = d.house_power(old_hkey)[:2]

    r = d.set_building_owner(new_hkey, key=bkey)
    g1 = next(g for g in d._bld_group()[0] if struct.unpack_from('<I', d.plain, g + 16)[0] == bkey)
    o1 = g1 + 16
    chk(struct.unpack_from('<I', d.plain, o1 + 544)[0] == new_hkey, '当前归属 Owner（o+544）已写为新主键')
    chk(struct.unpack_from('<I', d.plain, o1 + 1344)[0] == whl0, 'WhoLastHurtMe（o+1344）保持原值未动')
    chk(struct.unpack_from('<I', d.plain, o1 + 336)[0] == init0, 'InitialOwner（o+336）默认保持原值未动')
    chk(bkey in d._house_stream_by_key(new_short)['_vals']['Buildings'] and
        (old_hkey == new_hkey or bkey not in d._house_stream_by_key(
            next(h['short'] for h in houses if h['key'] == old_hkey))['_vals']['Buildings']),
        '旧主 Buildings 剔除、新主 Buildings 追加该建筑自键')
    hp_old = d.house_power(old_hkey)
    st_old = next(h['house_st'] for h in d.houses() if h['key'] == old_hkey)
    chk(hp_old[2] == st_old + 0x53B8, 'house_power 返回偏移固定 st+0x53B8（不随数值改锚）')
    chk(house_flow_exact(d), '改归属迁移向量后各 House 流终点与下一 House GUID 精确相邻（差=0）')
    tmp = os.path.join(tempfile.gettempdir(), 'ra2_p1_owner_test.sav')
    d.save(tmp)
    d2 = SaveDoc(tmp, write_cache=False)
    os.remove(tmp)
    chk(house_flow_exact(d2), '落盘重读后全部 House 尾部流结构依然逐块精确相邻')
    chk(bkey in d2._house_stream_by_key(new_short)['_vals']['Buildings'],
        '落盘重读后新主 Buildings 向量仍含目标建筑')

    print('== P1-7 remove_building 无盲删兜底 ==')
    d3 = SaveDoc(sp, write_cache=False)
    n_b0 = len(d3.buildings())
    r1 = d3.remove_building(0)
    chk(r1.get('leftover_refs') == {} and getattr(d3, '_unsafe_leftover', None) is None,
        '删首栋建筑后无真残留引用、_unsafe_leftover 未置位（无 8B 盲删兜底）')
    src_code = open(os.path.join(HERE, 'core', 'editor_core.py'), encoding='utf-8').read()
    chk("out['single_tables_trimmed'] = 0" in src_code and "del pl[i:i + 4]" not in src_code.split("out['single_tables_trimmed'] = 0")[0][-1500:],
        '代码中旧单键全文盲删循环已移除')

    print('== P1-8 行为参数 schema 与复制 ==')
    chk(action_arg_off(27, 600, 0) == ACT_VAR_OFF and action_arg_off(27, 0, 0) == ACT_VAR_OFF
        and action_arg_off(27, 600, 600) == ACT_VAR_OFF and action_arg_off(40, 0, 0) == OBJ_ARG_OFF,
        'action_arg_off 静态化：不看现场非 0 值，40 在 +72，其余在 +164')
    d4 = SaveDoc(sp, write_cache=False)
    # 找有实例的触发 sid
    sid = None
    for rec in d4.records:
        s = getattr(rec, 'sid', None)
        if not s:
            continue
        try:
            if d4.trigger_objects(s)['inst'] is not None:
                sid = s
                break
        except Exception:
            continue
    if not sid:
        print('  SKIP 找不到可测试的实例触发')
    else:
        r0 = d4.trigger_actions(sid)
        if r0:
            row0 = r0[0]
            d4.set_action(row0, atype=27, arg=600)
            d4.set_action(d4.trigger_actions(sid)[0], arg=0)
            chk(d4.trigger_actions(sid)[0]['arg'] == 0 and
                struct.unpack_from('<I', d4.plain, row0['action_off'] + 72)[0] == 0,
                '行为 27 参数改为 0 后仍写 +164 且 +72 为 0（不漂槽）')
        d4.set_action(d4.trigger_actions(sid)[0], atype=71, arg=0.05)
        chk(abs(d4.trigger_actions(sid)[0]['arg'] - 0.05) < 1e-6, '71 float 参数写入 0.05 回读精确')
        LONG = 'LONG_BUILDING_ID_X99'
        for at in (106, 115, 125, 131):
            kw = {'waypoint': 5} if at == 125 else {}
            ra = d4.add_action(sid, at, 3, tech_name=LONG, **kw)
            rw = next(x for x in d4.trigger_actions(sid) if x['key'] == ra['key'])
            if rw['tech_name'] != LONG:
                chk(False, 'add_action %d 长 tech_name' % at, rw['tech_name'])
                break
        else:
            chk(True, '106/115/125/131 写入 18 字符长 tech_name 均不截 8B')
        rw0 = next(x for x in d4.trigger_actions(sid) if x['type'] == 106 and x['tech_name'] == LONG)
        d4.set_action(rw0, tech_name='S')
        obj = next(x for x in d4.trigger_actions(sid) if x['key'] == rw0['key'])['action_off']
        chk(bytes(d4.plain[obj + 104:obj + 129])[1:] == b'\x00' * 24, '长串改短串后 25B TechnoID 槽无残留尾巴')
        ra129 = d4.add_action(sid, 129, 2, value2=85)
        r129 = next(x for x in d4.trigger_actions(sid) if x['key'] == ra129['key'])
        chk(r129['value2'] == 85 and struct.unpack_from('<i', d4.plain, r129['action_off'] + 92)[0] == 85,
            '129 Value2 写入 obj+92（帧偏移 92）并可回读')
        # set_action 缓存同步：改首行为类型后 trigger_detail 立即反映
        first = d4.trigger_actions(sid)[0]
        d4.set_action(first, atype=27, arg=12)
        chk(d4.trigger_detail(sid)['actions'][0]['type'] == 27, 'set_action 后 trigger_detail 立即读到新类型（_objs 缓存已清）')
        cp = d4.copy_trigger(sid)
        o_list = d4.trigger_actions(sid)
        c_list = d4.trigger_actions(cp['sid'])
        same = len(o_list) == len(c_list) and all(
            a['type'] == b['type'] and
            (a['type'] not in (106, 115, 125, 131) or a['tech_name'] == b['tech_name']) and
            (a['type'] not in (129, 132) or a['value2'] == b['value2'])
            for a, b in zip(o_list, c_list))
        chk(same, 'copy_trigger 后全部行为 type/tech_name/value2 与原触发一致')
    print('\nP1 自检结果：PASS %d / FAIL %d' % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
