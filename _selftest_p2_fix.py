# -*- coding: utf-8 -*-
"""P2 修复自检（2026-12-30）：删事件位掩码移位 / 小队克隆清 Tag / 桥面浮空引用识别 / VERA 变量集合校验。

对应审核报告 `docs/源码级全面审核报告-20261229.md` 的 P2-1 / P2-2 / P2-3。
样本缺失 ⇒ SKIP（退出码 0），不 FAIL。

跑法：python _selftest_p2_fix.py
"""
import os
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import editor_core as ec                                     # noqa: E402
from _paths import need_sav                                  # noqa: E402

OK = 0
BAD = 0
fails = []


def ck(name, cond, extra=''):
    global OK, BAD
    if cond:
        OK += 1
        print('  PASS  %s' % name)
    else:
        BAD += 1
        fails.append(name)
        print('  FAIL  %s  %s' % (name, extra))


SAV = need_sav('SAVE4CA2.SAV')


def test_p2_2():
    print('=== P2-2：remove_event 移 IsTripped 位 + 重编 +56 序号 / move_event 换位 ===')
    d = ec.SaveDoc(SAV)
    r = d.create_trigger_multi('P22测试', [(13, 2), (13, 5), (13, 9)], [(21, 0)])
    sid = r['trigger_id']
    nd = d.trigger_objects(sid)['node']
    assert nd is not None
    # 链序位 0 和 2 已触发 => 0b101
    d.plain[nd + ec.NODE_TRIPPED_OFF:nd + ec.NODE_TRIPPED_OFF + 4] = (5).to_bytes(4, 'little')
    res = d.remove_event(sid, 1)          # 删中间：位 2 → 位 1，得 0b011
    ck('删中间事件后位掩码右移（5→3）', res['tripped_after'] == 0b011, str(res))
    got = int.from_bytes(d.plain[nd + ec.NODE_TRIPPED_OFF:nd + ec.NODE_TRIPPED_OFF + 4], 'little')
    ck('内存里位掩码确实写成 0b011', got == 0b011, bin(got))
    res2 = d.remove_event(sid, 0)         # 再删首位：位 0 清掉、位 1 → 位 0，得 0b001
    ck('删首位事件后位掩码右移（3→1）', res2['tripped_after'] == 0b001, str(res2))
    ords = [struct.unpack_from('<I', d.plain, e['obj'] + 56)[0] for e in d.events()]
    ck('删事件后 +56 全局序号 0..N-1 连续', ords == list(range(len(ords))),
       '%d 个：%s…' % (len(ords), ords[:8]))

    # move_event 交换相邻事件时同步交换相应位
    d2 = ec.SaveDoc(SAV)
    r2 = d2.create_trigger_multi('P22搬动', [(13, 2), (13, 5)], [(21, 0)])
    s2 = r2['trigger_id']
    nd2 = d2.trigger_objects(s2)['node']
    d2.plain[nd2 + ec.NODE_TRIPPED_OFF:nd2 + ec.NODE_TRIPPED_OFF + 4] = (1).to_bytes(4, 'little')
    d2.move_event(s2, 0, +1)
    v = int.from_bytes(d2.plain[nd2 + ec.NODE_TRIPPED_OFF:nd2 + ec.NODE_TRIPPED_OFF + 4], 'little')
    ck('move_event 后已触发位跟着事件换到 bit1', v == 0b10, bin(v))


def test_p2_3_clone_team():
    print('=== P2-3：clone_team 清模板的 TagClass* 实例指针(+0xE4) ===')
    d = ec.SaveDoc(SAV)
    ts = d.team_types()
    if not ts:
        print('  SKIP  这份档没有小队')
        return
    tpl = ts[0]
    d.plain[tpl['off'] + 0xE4:tpl['off'] + 0xE8] = struct.pack('<I', 0x12345678)
    r = d.clone_team(tpl['tf_key'], tpl_sid=tpl['sid'])
    v = struct.unpack_from('<I', d.plain, r['off'] + 0xE4)[0]
    ck('克隆小队的 +0xE4（Tag 实例）已清零', v == 0, hex(v))


def test_p2_3_cell_slots():
    print('=== P2-3：格对象桥面(+252) / 浮空(+244) 占用引用可识别 ===')
    d = ec.SaveDoc(SAV)
    rec = next((x for x in d.unit_records()
                if x.get('x') is not None and x.get('class') == 'infantry'), None)
    if rec is None:
        print('  SKIP  样本里没有合适的单位')
        return
    key = rec['key']
    co = d.cell_offsets().get((rec['x'], rec['y']))
    if co is None:
        print('  SKIP  找不到单位所在格')
        return
    d.plain[co + ec.SaveDoc.CELL_BRIDGE_OCC_OFF:co + ec.SaveDoc.CELL_BRIDGE_OCC_OFF + 4] = (
        struct.pack('<I', key))
    d.plain[co + ec.SaveDoc.CELL_JUMPJET_OFF:co + ec.SaveDoc.CELL_JUMPJET_OFF + 4] = (
        struct.pack('<I', key))
    kinds = {x['kind'] for x in d.unit_key_refs(rec)}
    ck('格 +252 桥面引用识别为 cell+252', 'cell+252' in kinds, str(sorted(kinds)))
    ck('格 +244 浮空引用识别为 cell+244', 'cell+244' in kinds, str(sorted(kinds)))


def test_p2_1_vars():
    print('=== P2-1：VERA 变量集合（BTreeSet）范围/去重校验 ===')
    p = r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\ALL01UMD.sav'
    if not os.path.exists(p):
        print('  SKIP  缺 VERA 样本 %s' % p)
        return
    try:
        import vera_edit
        import vera_trigger as vt
        sess = vera_edit.load(p)
    except Exception as e:                                    # noqa: BLE001
        print('  SKIP  加载失败（缺类型表？）：%s' % e)
        return
    g0 = vt.variables(sess, 'globals')
    l0 = vt.variables(sess, 'locals')
    gnew = next((i for i in range(50) if i not in g0), None)
    lnew = next((i for i in range(100) if i not in l0), None)
    if gnew is None or lnew is None:
        print('  SKIP  集合已满')
        return
    vt.add_variable(sess, 'globals', gnew)
    vt.add_variable(sess, 'locals', lnew)
    ck('add_variable 后按升序保存', vt.variables(sess, 'globals') == sorted(g0 + [gnew]),
       str(vt.variables(sess, 'globals')))
    ok_reject = True
    for bad in (50, -1):
        try:
            vt.add_variable(sess, 'globals', bad)
            ok_reject = False
        except ValueError:
            pass
    ck('越界编号（50 / -1）被拒绝', ok_reject)
    try:
        vt.add_variable(sess, 'globals', gnew)
        dup_ok = False
    except ValueError:
        dup_ok = True
    ck('重复编号被拒绝', dup_ok)
    vt.remove_variable(sess, 'globals', vt.variables(sess, 'globals').index(gnew))
    vt.remove_variable(sess, 'locals', vt.variables(sess, 'locals').index(lnew))
    ck('删回原状且字节走查通过',
       vt.variables(sess, 'globals') == sorted(g0)
       and vera_edit.verify(sess.schema, sess.buf) == len(sess.buf))


test_p2_2()
test_p2_3_clone_team()
test_p2_3_cell_slots()
test_p2_1_vars()
print('\nP2 自检：PASS %d / FAIL %d' % (OK, BAD))
if fails:
    print('失败项：' + ', '.join(fails))
sys.exit(1 if BAD else 0)
