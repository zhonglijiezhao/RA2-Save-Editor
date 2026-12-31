# -*- coding: utf-8 -*-
"""2026-12-31 审核回归自检：行为编辑「失败零副作用（事务回滚）」+ 125/106 型号槽 + 文本型清槽。

覆盖审核实测的 4 个缺陷：
  1. add_action 在参数校验失败前已把后续行为 +0x38 序号 +1，抛异常不回滚。
  2. 行为 125「将建筑建于…」核心 tech_name 三元把 None 变 'NONE'、或型号被覆盖成空串；
     add_action(106, 5) 不传型号写入 'NONE'。
  3. set_action 先写 atype 再校验 arg / trigger / tag，抛 ValueError 后类型已被改坏。
  4. 改成文本行为 11/103 后明文 +164 残留旧数值（与「+164 恒 0」不符）。

样本缺失自动跳过（不 FAIL）。只在临时副本上改，不动样本。
用法：python _selftest_action_txn_125.py
"""
import io
import os
import shutil
import struct
import sys
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

from editor_core import (SaveDoc, ACTION_TRIG_TYPES, ACTION_TYPES,   # noqa: E402
                         TECH_ID_OFF, TECH_ID_SIZE)

OK = FAIL = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  PASS %s' % msg)
    else:
        FAIL += 1
        print('  FAIL %s%s' % (msg, '' if extra is None else '  <%r>' % (extra,)))


def expect_raise(fn):
    try:
        fn()
    except Exception:
        return True
    return False


SRC = r'E:/YURI/新建文件夹 (32)/SAVE4582.SAV'
if not os.path.isfile(SRC):
    # 兜底：找任一含可编辑触发的样本由外部传入 argv[1]
    SRC = sys.argv[1] if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]) else SRC

if not os.path.isfile(SRC):
    print('（没有样本 %s，跳过）' % SRC)
    sys.exit(0)

tmpdir = tempfile.mkdtemp(prefix='ra2_txn_')
tmp = os.path.join(tmpdir, 't.sav')
shutil.copy2(SRC, tmp)
d = SaveDoc(tmp)

# 找一条至少 2 条行为、且有后续其它行为可平移序号的触发
target_sid = None
target_acts = None
for r in d.records:
    if getattr(r, 'kind', '') != '触发':
        continue
    try:
        sid = r.sid
        acts = d.trigger_actions(sid)
    except Exception:
        continue
    if len(acts) >= 2:
        target_sid, target_acts = sid, acts
        break
if not target_sid:
    print('（样本里没有 ≥2 条行为的可编辑触发，跳过）')
    sys.exit(0)

print('== 1. add_action 失败零副作用（序号/明文/字节长度全回滚） ==')
orig = bytes(d.plain)
chk(expect_raise(lambda: d.add_action(target_sid, 40, rect=(1, 2))),
    'add_action(40, rect=(1,2)) 抛异常')
chk(bytes(d.plain) == orig, 'rect 长度错后明文逐字节与调用前完全一致')

trig_t = sorted(ACTION_TRIG_TYPES)[0]
orig = bytes(d.plain)
chk(expect_raise(lambda: d.add_action(target_sid, trig_t, trigger='ZZZZZZZZ')),
    'add_action(触发型 %d, 不存在触发) 抛异常' % trig_t)
chk(bytes(d.plain) == orig, '目标触发不存在后明文逐字节完全一致')

wps = sorted((d.waypoints_save() or {}).keys())
wp0 = wps[0] if wps else 1
orig = bytes(d.plain)
chk(expect_raise(lambda: d.add_action(target_sid, 125, 0, tech_name='CABHUT')),
    '125 只给型号不给落点 → 抛异常')
chk(bytes(d.plain) == orig, '125 缺落点后明文逐字节完全一致')

team_t = None
for t, v in ACTION_TYPES.items():
    if d.is_team_action(t) and t not in getattr(d, 'ACTION_TEAM_VALUE_TYPES', ()):
        team_t = t
        break
if team_t is not None:
    orig = bytes(d.plain)
    chk(expect_raise(lambda: d.add_action(target_sid, team_t, 0,
                                          team='NO_SUCH_TEAM_QQ', waypoint=wp0)),
        '小队型 %d 传不存在小队 → 抛异常' % team_t)
    chk(bytes(d.plain) == orig, '小队认不出后明文逐字节完全一致')

print('\n== 2. 行为 125 / 106 型号槽（TechnoID @+104） ==')
r125 = d.add_action(target_sid, 125, 0, tech_name='CABHUT', waypoint=wp0)
a125 = next((x for x in d.trigger_actions(target_sid) if x['key'] == r125['key']), None)
chk(a125 is not None, 'add_action(125, tech_name=CABHUT, waypoint) 写入后可回读到')
if a125 is not None:
    obj = a125.get('action_off') or (a125['off'] - 0x40)
    raw_tn = bytes(d.plain[obj + TECH_ID_OFF:obj + TECH_ID_OFF + TECH_ID_SIZE]).split(b'\x00')[0].decode('ascii')
    chk(raw_tn == 'CABHUT' and a125.get('tech_name') == 'CABHUT',
        '125 明文 +104 型号 = CABHUT（非空、非 NONE）', raw_tn)
    chk(a125.get('waypoint') == wp0, '125 路径点写入正确', a125.get('waypoint'))
    d.set_action(a125, tech_name='GAPILE')
    a125b = next(x for x in d.trigger_actions(target_sid) if x['key'] == r125['key'])
    chk(a125b.get('tech_name') == 'GAPILE', 'set_action 修改 125 型号为 GAPILE 生效', a125b.get('tech_name'))

orig = bytes(d.plain)
chk(expect_raise(lambda: d.add_action(target_sid, 106, 5)),
    'add_action(106, 5) 不给型号 → 抛异常（拒绝写入字面量 NONE）')
chk(bytes(d.plain) == orig, '106 缺型号抛异常后明文逐字节完全一致')
r106 = d.add_action(target_sid, 106, 5, tech_name='AEGIS')
a106 = next((x for x in d.trigger_actions(target_sid) if x['key'] == r106['key']), None)
chk(a106 is not None and a106.get('tech_name') == 'AEGIS' and a106.get('arg') == 5,
    'add_action(106, 5, tech_name=AEGIS) 型号与等级都对', a106 and (a106.get('tech_name'), a106.get('arg')))

print('\n== 3. set_action 校验失败不改类型（事务回滚） ==')
# 取刚加的 106（原类型 106）改不成别的失败类型
orig = bytes(d.plain)
chk(expect_raise(lambda: d.set_action(a106, atype=12, arg=99999999)),
    'set_action(106→12, arg=99999999 越界) 抛 ValueError')
chk(bytes(d.plain) == orig, '越界失败后明文逐字节完全一致（类型仍是 106）')

orig = bytes(d.plain)
chk(expect_raise(lambda: d.set_action(a106, atype=12, rect=(1, 2, 3, 4))),
    'set_action(106→12, rect=...) 类型不匹配抛异常')
chk(bytes(d.plain) == orig, 'rect 类型不匹配失败后明文逐字节完全一致')

orig = bytes(d.plain)
trig_t2 = sorted(ACTION_TRIG_TYPES)[0]
chk(expect_raise(lambda: d.set_action(a106, atype=trig_t2, trigger='ZZZZZZZZ')),
    'set_action(106→触发型, 不存在 trigger) 抛异常')
chk(bytes(d.plain) == orig, 'trigger 认不出失败后明文逐字节完全一致')

print('\n== 4. 改成文本行为 11/103 后 +164 / +72 恒 0 ==')
obj106 = a106.get('action_off') or (a106['off'] - 0x40)
# 人为把旧槽位弄脏（模拟原 +164=777）
struct.pack_into('<I', d.plain, obj106 + 164, 777)
struct.pack_into('<I', d.plain, obj106 + 72, 888)
d._objs = None
d._actions = None
d.set_action(a106, atype=11, arg=0, text='MISSION:ALL01a')
v164 = struct.unpack_from('<I', d.plain, obj106 + 164)[0]
v72 = struct.unpack_from('<I', d.plain, obj106 + 72)[0]
a_txt = next(x for x in d.trigger_actions(target_sid) if x['key'] == r106['key'])
chk(v164 == 0 and v72 == 0 and a_txt.get('text') == 'MISSION:ALL01a' and a_txt.get('arg') == 0,
    '改为 11 后 +164=0、+72=0、Text 正确', (v164, v72, a_txt.get('text')))

struct.pack_into('<I', d.plain, obj106 + 164, 555)
d._objs = None
d._actions = None
d.set_action(a_txt, atype=103)   # 只改类型、连 text 都不传，也不许残留旧 +164
v164b = struct.unpack_from('<I', d.plain, obj106 + 164)[0]
chk(v164b == 0, '改为 103（未传 text/arg）也不残留旧 +164', v164b)

try:
    shutil.rmtree(tmpdir, ignore_errors=True)
except Exception:
    pass

print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
