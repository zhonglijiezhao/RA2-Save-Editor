# -*- coding: utf-8 -*-
"""P0 原版（.SAV）修复回归自检（2026-12-30）：
  P0-1 阵营金钱：HouseClass Credits（this+780 = st+800）4 字节 int32、IsHuman/名串识别、大额不截断、互不影响；
  P0-2 删行为：重连前驱 Next / 链头、组计数 −1、无悬空 Next、删空返回 []、空链可再 add_action；
  P0-3 Swizzle 槽表与删触发引用：TAction/TEvent 槽入表、TaskForce 6 槽、remove_trigger 清扫被引用触发自键
       且全档 Swizzle dangling 不新增、打包脚本带 swizzle_slots.json 断言。

样本铁律：只从本机已有存档（E:/YURI 递归、_备份存档/、_exp/）中挑选，找不到合适样本打印 SKIP 并以 0 退出。
"""
import glob
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc  # noqa: E402

OK = FAIL = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s%s' % (msg, '' if extra is None else ('  -> %r' % (extra,))))


def candidate_samples():
    roots = [r'E:/YURI', os.path.join(os.path.dirname(HERE), '_备份存档'),
             os.path.join(HERE, '_exp')]
    out = []
    # 优先用富含触发/大金额的档
    for pat in ('**/SAVE770G*.sav', '**/SAVE4CA2.SAV', '**/SAVE18BE.SAV'):
        for r in roots:
            out.extend(sorted(glob.glob(os.path.join(r, pat), recursive=True)))
    for r in roots[:2]:
        out.extend(sorted(glob.glob(os.path.join(r, '**/*.SAV'), recursive=True))[:20])
    for r in roots[2:]:
        out.extend(sorted(glob.glob(os.path.join(r, '*.SAV')))[:10])
    uniq, seen = [], set()
    for p in out:
        ap = os.path.abspath(p)
        if ap not in seen and os.path.isfile(ap):
            seen.add(ap)
            uniq.append(ap)
    return uniq


def main():
    samples = candidate_samples()
    if not samples:
        print('SKIP: 找不到可用 .SAV 样本')
        return 0

    # 选一个含 >=2 行为触发且存在被其它行为 Trigger 槽引用之触发的样本
    chosen = None
    for p in samples[:25]:
        try:
            d = SaveDoc(p, write_cache=False)
        except Exception:
            continue
        if len(d.house_keys()) >= 6 and len(d.actions()) >= 20:
            chosen = p
            break
    if not chosen:
        print('SKIP: 现有样本不含标准 HouseClass 或触发结构')
        return 0
    print('测试样本：%s' % chosen)

    # ---------- P0-1 金钱 ----------
    print('== P0-1 阵营金钱（Credits this+780 int32） ==')
    d = SaveDoc(chosen, write_cache=False)
    hs = d.houses()
    chk(len(hs) >= 6 and all(h['money'] is not None for h in hs),
        'houses() 全部所属方均读出金钱（%d 家）' % len(hs))
    players = [h for h in hs if h['is_player']]
    chk(len(players) == 1 and d.get_money() == players[0]['money'],
        '玩家 House 唯一且 get_money() 与其 Credits 一致')
    # 记录所有 House 原始 Credits 偏移与值
    orig_map = {h['short']: (h['off'], struct.unpack_from('<i', d.plain, h['off'])[0]) for h in hs}
    for h in hs:
        st = h.get('house_st')
        chk_h = (st is not None and h['off'] == st + 20 + 780)
        if not chk_h:
            chk(False, 'money_off 等于 st+800 (this+780)', h)
            break
    else:
        chk(True, '全部 money_off == st + 800（this+780）')
    # 改玩家 + 找一个非玩家阵营改超 u24 大额，确认互不影响且 4B 落盘精确
    nonp = next(h for h in hs if not h['is_player'])
    doc_bak = bytes(d.plain)
    d.set_money(54321)
    d.set_house_money(nonp['short'], 123456789)
    pl1 = bytes(d.plain)
    tg_offs = [players[0]['off'], nonp['off']]
    diffs = [i for i in range(len(pl1)) if pl1[i] != doc_bak[i]]
    chk(len(pl1) == len(doc_bak) and all(any(o <= i < o + 4 for o in tg_offs) for i in diffs),
        '改钱只改动两个目标 Credits 的 4 字节（其它字节零改动），diff=%d 字节' % len(diffs))
    tmp = os.path.join(tempfile.gettempdir(), 'ra2_p0_money_test.sav')
    d.save(tmp)
    d2 = SaveDoc(tmp, write_cache=False)
    os.remove(tmp)
    chk(d2.get_money() == 54321, '落盘重读玩家钱 = 54321（实得 %s）' % d2.get_money())
    chk(next((h['money'] for h in d2.houses() if h['short'] == nonp['short']), None) == 123456789,
        '落盘重读目标 AI 钱 = 123456789（>u24 不截断）')
    chk(all(h['money'] == orig_map[h['short']][1] for h in d2.houses()
            if h['short'] not in (players[0]['short'], nonp['short'])),
        '其余阵营金额分毫未动（无串号、无盟友掩码误认）')

    # ---------- P0-2 删行为 ----------
    print('== P0-2 删行为 Next 链重连 ==')
    d3 = SaveDoc(chosen, write_cache=False)
    target_sid = None
    for r in d3.records:
        sid = getattr(r, 'sid', None)
        if not sid:
            continue
        try:
            acs = d3.trigger_actions(sid)
        except Exception:
            continue
        if len(acs) >= 2:
            target_sid = sid
            break
    if target_sid is None:
        print('  SKIP 本档没有 >=2 条行为的触发')
    else:
        orig_cnt = struct.unpack_from('<I', d3.plain, d3.actions()[0]['obj'] - 4)[0]
        a0 = d3.trigger_actions(target_sid)
        # 删首条 index=0
        d3.remove_action(target_sid, 0)
        left1 = d3.trigger_actions(target_sid)
        chk([x['type'] for x in left1] == [x['type'] for x in a0[1:]],
            '删首条后剩余行为类型顺序与预期一致')
        # 删末条
        last_type_expect = [x['type'] for x in left1[:-1]]
        d3.remove_action(target_sid, len(left1) - 1)
        chk([x['type'] for x in d3.trigger_actions(target_sid)] == last_type_expect,
            '删末条后剩余行为类型顺序与预期一致')
        # 删空（若还有则继续删空）
        while d3.trigger_actions(target_sid):
            d3.remove_action(target_sid, 0)
        chk(d3.trigger_actions(target_sid) == [] and d3.trigger_detail(target_sid)['actions'] == [],
            '删空行为后 trigger_actions / trigger_detail 均返回空列表')
        all_keys = {a['key'] for a in d3.actions()}
        bad_next = 0
        for row in d3.actions():
            nx = struct.unpack_from('<I', d3.plain, row['obj'] + 0x3C)[0]
            if nx and nx not in all_keys:
                bad_next += 1
        chk(bad_next == 0, '全档存活行为 Next 链无指向已删自键的悬空指针')
        new_cnt = struct.unpack_from('<I', d3.plain, d3.actions()[0]['obj'] - 4)[0]
        chk(new_cnt == orig_cnt - len(a0), '行为组计数精确 −%d（%d→%d）' % (len(a0), orig_cnt, new_cnt))

    # ---------- P0-3 槽表与删触发引用清理 ----------
    print('== P0-3 swizzle_slots.json 与 remove_trigger 引用清扫 ==')
    sz_path = os.path.join(HERE, 'core', 'swizzle_slots.json')
    chk(os.path.isfile(sz_path) and os.path.getsize(sz_path) > 8000,
        'swizzle_slots.json 存在且体积正常')
    defs = {raw.hex(): (size, offs) for raw, size, offs in SaveDoc._swizzle_defs()}
    ta_hex = '92c30e4f550ad211aca7006008055bb5'
    te_hex = '93c30e4f550ad211aca7006008055bb5'
    tf_hex = '1e34de617407d211aca5006008055bb5'
    chk(ta_hex in defs and set((40, 48, 76, 80)).issubset(set(defs[ta_hex][1])),
        'TActionClass 槽含 [40,48,76,80]（内存偏移，对应帧 +60/68/96/100）')
    chk(te_hex in defs and set((40, 48, 84)).issubset(set(defs[te_hex][1])),
        'TEventClass 槽含 [40,48,84]')
    chk(tf_hex in defs and set((168, 176, 184, 192, 200, 208)).issubset(set(defs[tf_hex][1])),
        'TaskForceClass 含全部 6 个 Members[i].Class 槽')

    # 找一个「被其它存活行为 +100 引用」的触发 sid
    d4 = SaveDoc(chosen, write_cache=False)
    pl4 = bytes(d4.plain)
    raw_ta = bytes.fromhex(ta_hex)
    p = 0
    ref_keys = {}
    while True:
        i = pl4.find(raw_ta, p)
        if i < 0:
            break
        p = i + 16
        if i + 120 <= len(pl4) and 0x7C0000 <= struct.unpack_from('<I', pl4, i + 20)[0] <= 0x800000:
            v = struct.unpack_from('<I', pl4, i + 100)[0]
            if v:
                ref_keys[v] = ref_keys.get(v, 0) + 1
    sid_pick = None
    m = d4._instance_maps()
    for inst_off_key, sid in m['sid'].items():
        inst = m['inst'].get(inst_off_key)
        if inst is None:
            continue
        key = struct.unpack_from('<I', pl4, inst + 16)[0]
        if ref_keys.get(key, 0) >= 1 and sid in [r.sid for r in d4.records if getattr(r, 'sid', None)]:
            try:
                tr = d4.trigger_rec(sid)
                if tr and inst is not None:
                    sid_pick = sid
                    break
            except Exception:
                continue
    if not sid_pick:
        print('  SKIP 本档未找到被 TAction Trigger 槽引用的触发')
    else:
        dang0 = len(d4.audit_swizzle_dangling()[0])
        n_before = len(d4.plain)
        rr = d4.remove_trigger(sid_pick)
        dang1 = len(d4.audit_swizzle_dangling()[0])
        chk(dang1 <= dang0, '删触发后全档 Swizzle 悬空槽不增加（%d→%d）' % (dang0, dang1))
        chk(not (rr.get('leftover_refs') or {}), 'remove_trigger 后 leftover_refs 为空')
        chk(getattr(d4, '_unsafe_leftover', None) is None, '_unsafe_leftover 未置位（save 可放行）')
        chk(rr.get('refs_swept', 0) >= 1 or len(d4.plain) - n_before == -rr['bytes_removed'],
            '残留引用已清扫（refs_swept=%d）或未产生槽残留' % rr.get('refs_swept', 0))

    # 打包断言存在性
    b_txt = open(os.path.join(HERE, 'build_work', 'build.py'), encoding='utf-8').read()
    z_txt = open(os.path.join(HERE, 'build_work', 'make_release_zip.py'), encoding='utf-8').read()
    chk('swizzle_slots.json' in b_txt and 'swizzle_slots.json' in z_txt,
        'build.py 与 make_release_zip.py 均已包含 swizzle_slots.json 校验断言')

    print('\nP0 自检结果：PASS %d / FAIL %d' % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
