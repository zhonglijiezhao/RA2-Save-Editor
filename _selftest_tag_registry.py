# -*- coding: utf-8 -*-
"""标签启动登记表（LogicTags / MapTags / HouseTags）自检 —— 2026-12-31

根因：源码（saveload.cpp Load_Misc_Values + logic.cpp LogicClass::AI + house.cpp
HouseClass::AI + tevent.cpp Attaches_To）读档时**直接读三张表**，不按事件重算：
  · LogicTags  —— 每帧遍历，Spring(TEVENT_TIME)         ← 一般启动（事件 8 / 13 …）
  · MapTags    —— 地图格子/区域事件                     ← 事件 8 / 24
  · HouseTags  —— 每 House 一份，每 8 帧 Spring(ANY)     ← 事件 8 / 12 / 9 …
旧代码只往一张「定时表」写（还可能在 LogicTags/MapTags 之间选错）⇒ 新建「8 任何事件」
触发只进 MapTags、没进 LogicTags ⇒ 引擎不轮询 ⇒ 永不触发（玩家「写入此触发无效」）。

样本：E:\\YURI\\地编写入.sav（地编写入的对照，有效）
      E:\\YURI\\存档编辑器.SAV（工具写入，缺 LogicTags/HouseTags 登记，无效）
"""
import os
import sys
import tempfile

sys.path.insert(0, 'core')
import editor_core as ec

OK = FAIL = 0


def chk(cond, msg, extra=''):
    global OK, FAIL
    if cond:
        OK += 1
        print('  PASS  %s' % msg)
    else:
        FAIL += 1
        print('  FAIL  %s   %r' % (msg, extra))


S_GOOD = r'E:\YURI\地编写入.sav'
S_BAD = r'E:\YURI\存档编辑器.SAV'
for _p in (S_GOOD, S_BAD):
    if not os.path.exists(_p):
        print('SKIP 样本不存在：%s' % _p)
        raise SystemExit(0)

print('[1] 地编写入.sav（有效对照）：三表定位与体检')
A = ec.SaveDoc(S_GOOD)
tabs = A.tag_registry_tables()
ck6 = A.trigger_objects('01000006')['cell_key']
chk(tabs['logic'] is not None and tabs['map'] is not None, 'LogicTags / MapTags 都定位到')
chk(ck6 in tabs['logic']['keys'], 'LogicTags 含 01000006 的标签键', tabs['logic']['keys'])
chk(ck6 in tabs['map']['keys'], 'MapTags 含 01000006 的标签键', tabs['map']['keys'])
ht = A.house_tags_tables()
chk('Neutral' in ht and ck6 in ht['Neutral']['keys'], 'HouseTags(Neutral) 含 01000006',
    ht)
chk(not A.tag_registry_audit()['missing'], 'audit：无缺登记', A.tag_registry_audit())
chk(not A.tag_registry_audit()['extra'], 'audit：无多登记', A.tag_registry_audit())
# 事件 13 的触发只在 LogicTags（不进 MapTags/HouseTags）
ck4 = A.trigger_objects('01000004')['cell_key']
chk(ck4 in tabs['logic']['keys'] and ck4 not in tabs['map']['keys'],
    '事件 13 的标签只在 LogicTags（不进 MapTags）')
# 事件 7（对象启动）不在任何表
ck2 = A.trigger_objects('01000002')['cell_key']
chk(ck2 not in tabs['logic']['keys'] and ck2 not in tabs['map']['keys'],
    '事件 7 的标签不在 LogicTags/MapTags')

print('\n[2] 存档编辑器.SAV（坏档）：体检应报 01000006 缺 LogicTags + HouseTags')
B = ec.SaveDoc(S_BAD)
aud = B.tag_registry_audit()
ck6b = B.trigger_objects('01000006')['cell_key']
wh = sorted((m['sid'], m['where']) for m in aud['missing'])
chk(('01000006', 'logic') in wh, '缺 LogicTags 登记', wh)
chk(('01000006', 'house') in wh, '缺 HouseTags 登记', wh)
chk(len(wh) == 2, '只缺这两处（MapTags 已有）', wh)
bt = B.tag_registry_tables()
chk(ck6b in bt['map']['keys'] and ck6b not in bt['logic']['keys'],
    '旧工具只写进了 MapTags', (bt['map']['keys'], bt['logic']['keys']))

print('\n[3] repair_tag_registries() 修复 + 保存重载')
n0 = len(B.plain)
r = B.repair_tag_registries()
chk(r['fixed'] and r['fixed'][0]['sid'] == '01000006', 'repair 补了 01000006', r)
chk(sorted(r['fixed'][0]['where']) == ['house', 'logic'], '补的是 logic + house',
    r['fixed'][0]['where'])
chk(not r['missing'], 'repair 后无缺登记', r['missing'])
chk(len(B.plain) == n0 + 8, '明文 +8 字节（LogicTags +4、HouseTags +4）', len(B.plain) - n0)
out = os.path.join(tempfile.gettempdir(), '_selftest_tagreg_fixed.SAV')
B.save(out, backup=False)
C = ec.SaveDoc(out)
ct = C.tag_registry_tables()
chk(ck6b in ct['logic']['keys'], '重载后 LogicTags 含 01000006', ct['logic']['keys'])
chk(ck6b in C.house_tags_tables()['Neutral']['keys'], '重载后 HouseTags(Neutral) 含 01000006',
    C.house_tags_tables())
chk(not C.tag_registry_audit()['missing'], '重载后 audit 无缺登记', C.tag_registry_audit())
chk(C.trigger_detail('01000006')['ticks'] == 15, '触发本体未被破坏（ticks 仍 15）')
try:
    os.remove(out)
except OSError:
    pass

print('\n[4] create_trigger 新建「8 任何事件」：三张表都要登记')
D = ec.SaveDoc(S_GOOD)
n0 = len(D.plain)
info = D.create_trigger('T8', 8, 0, None, owner='Neutral')
sid8 = info['trigger_id']
ck8 = D.trigger_objects(sid8)['cell_key']
t2 = D.tag_registry_tables()
chk(ck8 in t2['logic']['keys'], 'LogicTags 含新标签键', t2['logic']['keys'])
chk(ck8 in t2['map']['keys'], 'MapTags 含新标签键', t2['map']['keys'])
chk(ck8 in D.house_tags_tables().get(info.get('owner') or 'Neutral', {}).get('keys', []),
    'HouseTags 含新标签键', (info.get('owner'), D.house_tags_tables()))
chk(not D.tag_registry_audit()['missing'], 'audit 无缺登记', D.tag_registry_audit())
chk(len(D.plain) == n0 + 200 + 184 + 108 + 76 + 92 + 12,
    '明文增量 = 六件套 660 + 三表登记 12', len(D.plain) - n0)
out2 = os.path.join(tempfile.gettempdir(), '_selftest_tagreg_t8.SAV')
D.save(out2, backup=False)
E = ec.SaveDoc(out2)
chk(not E.tag_registry_audit()['missing'], '保存重载后 audit 仍无缺登记',
    E.tag_registry_audit())
E.remove_trigger(sid8)
chk(not E.tag_registry_audit()['missing'], '删除新触发后 audit 无缺登记')
chk(ck8 not in E.tag_registry_tables()['logic']['keys'], '删除后 LogicTags 不含它')
chk(ck8 not in E.tag_registry_tables()['map']['keys'], '删除后 MapTags 不含它')
try:
    os.remove(out2)
except OSError:
    pass

print('\n[5] create_trigger 事件 13 / 事件 7：按分类位只进对应表')
F = ec.SaveDoc(S_GOOD)
i13 = F.create_trigger('T13', 13, 5, None)
ck13 = F.trigger_objects(i13['trigger_id'])['cell_key']
ft = F.tag_registry_tables()
chk(ck13 in ft['logic']['keys'], '事件 13 → 进 LogicTags')
chk(ck13 not in ft['map']['keys'], '事件 13 → 不进 MapTags')
i7 = F.create_trigger('T7', 7, 0, None)
ck7 = F.trigger_objects(i7['trigger_id'])['cell_key']
ft = F.tag_registry_tables()
chk(ck7 not in ft['logic']['keys'] and ck7 not in ft['map']['keys'],
    '事件 7 → 不进 LogicTags/MapTags')
chk(not F.tag_registry_audit()['missing'], 'audit 无缺登记', F.tag_registry_audit())

print('\n[6] set_event：把事件 7 改成 13 → 自动补进 LogicTags')
ev7 = F.trigger_detail(i7['trigger_id'])['event']
F.set_event(ev7, etype=13, arg=5)
ft = F.tag_registry_tables()
chk(ck7 in ft['logic']['keys'], '改成 13 后自动进 LogicTags', ft['logic']['keys'])
chk(not F.tag_registry_audit()['missing'], 'audit 无缺登记', F.tag_registry_audit())

print('\n结果：PASS %d / FAIL %d' % (OK, FAIL))
raise SystemExit(1 if FAIL else 0)
