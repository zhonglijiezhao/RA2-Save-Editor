# -*- coding: utf-8 -*-
"""自检：CSF XOR 解码修复、GameTypes CSF 中文名、放置下拉手动输入解析（纯逻辑）。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import csf
import game_ini
from ui.page_gift import filter_type_entries, format_type_entry, resolve_type_choice

OK = FAIL = 0


def ck(cond, msg):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s' % msg)


def xor16(text):
    return bytes(b ^ 0xFF for b in text.encode('utf-16le'))


print('== A: CSF 解码（短中文不被 GBK 抢走）==')
ck(csf._decode(xor16('農莊')) == '農莊', 'XOR UTF-16LE 短中文「農莊」不再解成 Mpu|')
ck(csf._decode(xor16('灰熊坦克')) == '灰熊坦克', 'XOR UTF-16LE「灰熊坦克」')
ck(csf._decode(xor16('Grizzly Battle Tank')) == 'Grizzly Battle Tank', 'XOR UTF-16LE 英文原样')
ck(csf._decode(b'') == '', '空字节安全返回空串')

csf_path = os.path.join(r'E:\YURI', 'ra2md.csf')
if os.path.isfile(csf_path):
    c = csf.Csf(csf_path)
    ck(len(c.keys) > 5000, 'CSF 解析条数 %d（>5000）' % len(c.keys))
    ck(c.keys.get('name:cafarm01') == '農莊',
       'name:cafarm01 实解 = %r' % c.keys.get('name:cafarm01'))
    ck(c.keys.get('name:spy') == '間諜',
       'name:spy 实解 = %r（修复前是 lj#u）' % c.keys.get('name:spy'))
else:
    print('  [SKIP] 无 %s' % csf_path)

print('\n== B: GameTypes 中文名接口 ==')
if os.path.isdir(r'E:\YURI'):
    g = game_ini.get_types(r'E:\YURI', r'E:\YURI', None)
    ck(bool(g.csf_label('MTNK')) and g.csf_label('MTNK') != 'MTNK',
       'MTNK 的 csf_label = %r' % g.csf_label('MTNK'))
    ck(g.label_cn('MTNK') == '灰熊坦克', 'label_cn(MTNK) = %r' % g.label_cn('MTNK'))
    ck(g.label('MTNK') == 'Grizzly Battle Tank',
       '旧 label() 行为不变（向后兼容）= %r' % g.label('MTNK'))
    # 合成 map_sec 验证「地图 UIName → CSF」优先于英文 Name=
    gm = game_ini.GameTypes.__new__(game_ini.GameTypes)
    gm.map_sec = {'myunit': {'kv': {'uiname': 'Name:MYUNIT', 'name': 'My Custom Unit'}}}
    gm.rules = gm.art = {}
    gm._csf_map = {'name:myunit': '我的定制坦克'}
    ck(gm.csf_label('MYUNIT') == '我的定制坦克' and gm.label_cn('myunit') == '我的定制坦克',
       '地图 INI 的 UIName 也优先走 CSF')
else:
    print('  [SKIP] 无 E:\\YURI')

print('\n== C: 手动输入解析与过滤 ==')
entries = [
    ('MTNK', '灰熊坦克'),
    ('HTNK', '犀牛坦克'),
    ('ATESLA', '光棱塔'),
    ('AMCV', '盟军机动基地车'),
    ('DUP1', '同名单位'),
    ('DUP2', '同名单位'),
]
ck(format_type_entry('MTNK', '灰熊坦克') == 'MTNK（灰熊坦克）', '标签格式 ID（名字）')
ck(format_type_entry('MTNK', 'mtnk') == 'MTNK', '显示名等于 ID 时不重复写括号')
ck(resolve_type_choice('mtnk', entries) == ('MTNK', []), '小写 ID 精确识别')
ck(resolve_type_choice('MTNK（灰熊坦克）', entries) == ('MTNK', []), '完整下拉串识别')
ck(resolve_type_choice('灰熊坦克', entries) == ('MTNK', []), '完整中文名精确识别')
ck(resolve_type_choice('灰熊', entries) == ('MTNK', []), '唯一中文片段自动选定')
ck(resolve_type_choice('光棱', entries) == ('ATESLA', []), '光棱 → ATESLA')

tid, cands = resolve_type_choice('坦克', entries)
ck(tid is None and len(cands) == 2, '模糊多匹配（坦克）拒绝乱猜并给出候选')

tid, cands = resolve_type_choice('同名单位', entries)
ck(tid is None and len(cands) == 2, '重名中文（同名单位）要求补 ID')

tid, cands = resolve_type_choice('不存在的名字XYZ', entries)
ck(tid is None and cands == [], '完全找不到返回 None')

vals = filter_type_entries('灰熊', entries)
ck(vals == ['MTNK（灰熊坦克）'], '下拉动态过滤：%s' % vals)
ck(len(filter_type_entries('', entries)) == len(entries), '清空输入恢复全部候选')

print('\n自检结果：PASS %d / FAIL %d' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
