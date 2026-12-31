# -*- coding: utf-8 -*-
"""行为 40「调整玩家视野大小」矩形参数 + 源码核对补齐项 自检（2026-12-30）。

背景（玩家截图：存档读出的行为 40 只显示一个参数 3、改不了）：
  · 源码 `taction.h`：`TActionClass::TriggerRect` 是 `Rect`(TRect<int>) → **4 个 int32**
    X/Y/Width/Height，位于 this+52 ⇒ 帧 obj+72..87；全表只有 40 的 `GetMode` 返回 NEED_RECT；
    `TAction_RESIZE_PLAYER_VIEW` 直接 `Map.LocalRect = TriggerRect;`
  · 样本 SAVE4582 的 01000000：obj+72..87 = (3, 106, 97, 90) = 玩家地编截图「左 上 宽 高」。
所以：
  A 读：trigger_actions / trigger_detail 给出 rect 4 值、+164 不被动；
  B 写：set_action(rect=…) 只动这 16 字节里的 4 个 int；set_action(arg=…) 只改 X；
  C 新建/复制：add_action(40, rect=…)、create_trigger_multi、copy_trigger 都保留矩形；
  D 文本型 11/103：源码 Text[32] @obj+129（样本实测 'azsgt:a001' / 'MISSION:ALL01a'），
    读写都走 text，不再把 0 当参数；
  E 104/105：Team(+0x44) + Data.Value(+164)（源码 `Team->Flash(Data.Value)` /
    `Set_Talker(team->Member, Data.Value)`；实测 104 +0x44 非 0、+164=210）；
  F 129/132：Data.Value(+164)=超武下标、Value2(+92)=数值（源码 `SuperWeapon[Data.Value]` +
    `SetCharge(Value2)`）；
  G 保存到临时文件再读回，矩形仍在。

用法：python _selftest_action_40_rect.py
样本缺失自动跳过（不 FAIL）。只在临时副本上改，不动样本。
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

from editor_core import (SaveDoc, ACT_VAR_OFF, RECT_FRAME_OFF, TEXT_FRAME_OFF,
                         TEXT_FRAME_SIZE, ACTION_RECT_TYPES, ACTION_TEXT_TYPES,
                         ACTION_TEAM_VALUE_TYPES, ACTION_VALUE2_TYPES)   # noqa: E402

OK = FAIL = SKIP = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  PASS %s' % msg)
    else:
        FAIL += 1
        print('  FAIL %s%s' % (msg, '' if extra is None else '  <%r>' % (extra,)))


SRC = r'E:/YURI/新建文件夹 (32)/SAVE4582.SAV'
print('== 0. 常量 ==')
chk(40 in ACTION_RECT_TYPES and RECT_FRAME_OFF == 72, 'RECT 常量：40 / +72')
chk(11 in ACTION_TEXT_TYPES and 103 in ACTION_TEXT_TYPES and TEXT_FRAME_OFF == 129
    and TEXT_FRAME_SIZE == 32, 'TEXT 常量：11/103 / +129 / 32B')
chk(104 in ACTION_TEAM_VALUE_TYPES and 105 in ACTION_TEAM_VALUE_TYPES,
    'TEAM_VALUE 常量：104/105')
chk(129 in ACTION_VALUE2_TYPES and 132 in ACTION_VALUE2_TYPES, 'VALUE2 常量：129/132')

if not os.path.isfile(SRC):
    print('\n（没有样本 %s，后续跳过）' % SRC)
    print('\n== 汇总：PASS %d / FAIL %d / SKIP ==' % (OK, FAIL))
    sys.exit(0)

tmpdir = tempfile.mkdtemp(prefix='ra2_a40_')
tmp = os.path.join(tmpdir, 't.sav')
shutil.copy2(SRC, tmp)
d = SaveDoc(tmp)

print('\n== A. 读：行为 40 的 4 个矩形值 ==')
rows = d.trigger_actions('01000000')
a40 = next((a for a in rows if a['type'] == 40), None)
chk(a40 is not None, '01000000 有行为 40')
if a40 is not None:
    o = a40['action_off']
    chk(a40.get('rect') == (3, 106, 97, 90),
        'rect = (3, 106, 97, 90)（地编截图左/上/宽/高）', a40.get('rect'))
    chk(struct.unpack_from('<i', d.plain, o + ACT_VAR_OFF)[0] == 0,
        '行为对象 +164 仍是 0（不是参数槽）')
    chk(a40['arg'] == 3, '兼容字段 arg = X = 3')
det = d.trigger_detail('01000000')
row40 = next((a for a in det['actions'] if a['type'] == 40), None)
chk(row40 is not None and row40.get('rect') == (3, 106, 97, 90),
    'trigger_detail 行也带 rect', row40 and row40.get('rect'))
chk(row40 is not None and '左 3 上 106 宽 97 高 90' in (row40.get('arg_text') or ''),
    'trigger_detail arg_text 显示 4 个值', row40 and row40.get('arg_text'))

print('\n== B. 写：rect 只动 4 个 int，其它字节不动 ==')
base = bytes(d.plain)
o40 = a40['action_off']
wps0 = struct.unpack_from('<I', base, o40 + 88)[0]
v2_0 = struct.unpack_from('<i', base, o40 + 92)[0]
tag0 = struct.unpack_from('<I', base, o40 + 96)[0]
trg0 = struct.unpack_from('<I', base, o40 + 100)[0]
tech0 = bytes(base[o40 + 104:o40 + 129])
x164_0 = struct.unpack_from('<I', base, o40 + 164)[0]
a40x = d.trigger_actions('01000000')
r40 = next(a for a in a40x if a['type'] == 40)
d.set_action(r40, atype=40, rect=(5, 6, 7, 8))
r40 = next(a for a in d.trigger_actions('01000000') if a['type'] == 40)
chk(r40.get('rect') == (5, 6, 7, 8), 'set_action(rect=…) 读回 (5,6,7,8)', r40.get('rect'))
dif = [i for i in range(len(base)) if base[i] != d.plain[i]]
chk(dif == [o40 + 72, o40 + 76, o40 + 80, o40 + 84],
    '明文只在 obj+72/76/80/84 四个位置变了', dif[:8])
chk(struct.unpack_from('<I', d.plain, o40 + 88)[0] == wps0
    and struct.unpack_from('<i', d.plain, o40 + 92)[0] == v2_0
    and struct.unpack_from('<I', d.plain, o40 + 96)[0] == tag0
    and struct.unpack_from('<I', d.plain, o40 + 100)[0] == trg0
    and bytes(d.plain[o40 + 104:o40 + 129]) == tech0
    and struct.unpack_from('<I', d.plain, o40 + 164)[0] == x164_0,
    '+88/+92/+96/+100/+104/+164 原样')
# 单值兼容：只改 X
d.set_action(r40, atype=40, arg=99)
r40 = next(a for a in d.trigger_actions('01000000') if a['type'] == 40)
chk(r40.get('rect') == (99, 6, 7, 8), '旧口径 arg=99 只改 X，其余 3 值保留', r40.get('rect'))
d.set_action(r40, atype=40, rect=(3, 106, 97, 90))       # 还原

print('\n== C. 新建 / 追加 / 复制保留矩形 ==')
info = d.add_action('01000000', 40, 0, rect=(11, 22, 33, 44))
r2 = [a for a in d.trigger_actions('01000000') if a['type'] == 40 and a.get('rect') == (11, 22, 33, 44)]
chk(len(r2) == 1, 'add_action(40, rect=(11,22,33,44)) 读回', [a.get('rect') for a in d.trigger_actions('01000000')])
info_m = d.create_trigger_multi('测矩形', [(8, 0)], [{'type': 40, 'arg': 0, 'rect': (12, 34, 56, 78)}])
rsm = d.trigger_actions(info_m['trigger_id'])
chk(rsm and rsm[0]['type'] == 40 and rsm[0].get('rect') == (12, 34, 56, 78),
    'create_trigger_multi 第一条 40 带 rect', [(a['type'], a.get('rect')) for a in rsm])
cp = d.copy_trigger('01000000', '复制矩形')
rcp = d.trigger_actions(cp['sid'])
chk(any(a['type'] == 40 and a.get('rect') == (3, 106, 97, 90) for a in rcp),
    'copy_trigger 保留首条 40 的 rect', [(a['type'], a.get('rect')) for a in rcp])

print('\n== D. 文本型 11/103（Text[32] @obj+129） ==')
i11 = d.add_action('01000000', 11, 0, text='azsgt:a001')
r11 = [a for a in d.trigger_actions('01000000') if a['type'] == 11][0]
chk(r11.get('text') == 'azsgt:a001' and r11['arg'] == 0,
    'add_action(11, text=azsgt:a001) 读回', (r11.get('text'), r11['arg']))
chk(bytes(d.plain[r11['action_off'] + 129:r11['action_off'] + 129 + 8]) == b'azsgt:a0',
    'Text 字节写在 obj+129 起')
chk(struct.unpack_from('<I', d.plain, r11['action_off'] + 164)[0] == 0, '+164 保持 0')
d.set_action(r11, atype=11, text='MISSION:ALL01a')
r11 = next(a for a in d.trigger_actions('01000000') if a['type'] == 11)
chk(r11.get('text') == 'MISSION:ALL01a', 'set_action(text=MISSION:ALL01a) 读回', r11.get('text'))
d.set_action(r11, atype=11, text='A' * 40)
r11 = next(a for a in d.trigger_actions('01000000') if a['type'] == 11)
chk(len(r11.get('text') or '') == 31, 'Text 超长截断到 31 字符（Text[32]）', len(r11.get('text') or ''))

print('\n== E. 104 / 105：小队(+0x44) + 数值(+164) ==')
tk = next((t['key'] for t in d.team_types() if t.get('defined', True)), None)
chk(bool(tk), '样本里有可用的作战小队键')
if tk:
    d.add_action('01000000', 104, 210, team=tk)
    r104 = [a for a in d.trigger_actions('01000000') if a['type'] == 104][0]
    chk(r104['team'] == tk and r104['arg'] == 210, 'add_action(104, arg=210, team) 读回 team+帧数',
        (r104['team'], r104['arg']))
    d.set_action(r104, atype=104, arg=15, team=tk)
    r104 = next(a for a in d.trigger_actions('01000000') if a['type'] == 104)
    chk(r104['arg'] == 15 and r104['team'] == tk, 'set_action(104, arg=15) 改帧数不改小队',
        (r104['team'], r104['arg']))
    d.add_action('01000000', 105, 2, team=tk)
    r105 = [a for a in d.trigger_actions('01000000') if a['type'] == 105][0]
    chk(r105['team'] == tk and r105['arg'] == 2, 'add_action(105, arg=2, team) 读回 team+气泡帧号',
        (r105['team'], r105['arg']))

print('\n== F. 129 / 132：超武(+164) + Value2(+92) ==')
d.add_action('01000000', 129, 2, value2=50)
r129 = [a for a in d.trigger_actions('01000000') if a['type'] == 129][0]
chk(r129['arg'] == 2 and r129['value2'] == 50, 'add_action(129, arg=2, value2=50) 读回',
    (r129['arg'], r129['value2']))
d.set_action(r129, atype=129, arg=2, value2=80)
r129 = next(a for a in d.trigger_actions('01000000') if a['type'] == 129)
chk(r129['value2'] == 80 and r129['arg'] == 2, 'set_action(129, value2=80) 读回',
    (r129['arg'], r129['value2']))
chk(struct.unpack_from('<i', d.plain, r129['action_off'] + 92)[0] == 80,
    'Value2 写在 obj+92')

print('\n== G. 写盘→再读回，矩形仍在 ==')
out = os.path.join(tmpdir, 'out.sav')
d.set_action(next(a for a in d.trigger_actions('01000000') if a['type'] == 40),
             atype=40, rect=(3, 106, 97, 90))
d.save(out, backup=False)
d2 = SaveDoc(out)
r2 = [a for a in d2.trigger_actions('01000000') if a['type'] == 40]
chk(any(a.get('rect') == (3, 106, 97, 90) for a in r2),
    '保存后重新打开 rect 仍是 (3,106,97,90)', [a.get('rect') for a in r2])

try:
    shutil.rmtree(tmpdir, ignore_errors=True)
except Exception:
    pass
print('\n== 汇总：PASS %d / FAIL %d ==' % (OK, FAIL))
sys.exit(0 if not FAIL else 1)
