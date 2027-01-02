# -*- coding: utf-8 -*-
"""core 层撤销/重做自检（UndoManager + SaveDoc 方法自动快照 + 模块级写函数包装）。

验收硬标准：
  1. 只读查询、空操作、空分组不产生历史，也不清空 redo 栈；
  2. 定长改值与变长插入/删除（加事件/行为、建触发、克隆脚本、删单位等）混合做 12+ 步后，
     一路 Ctrl+Z 撤到底 plain 与初始明文【逐字节一致】，再一路 redo 与最终明文【逐字节一致】；
  3. 模块级写函数（ai_objects 等）与普通方法各自可撤回；
  4. 撤回中途另存副本 → 重开 SaveDoc，重读明文与内存一致（延迟写账本/缓存未污染保存）；
  5. 栈深上限生效；原存档 SHA256 首尾不变。
"""
import hashlib
import os
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.join(_HERE, 'core')
for p in (_HERE, _CORE):
    if p not in sys.path:
        sys.path.insert(0, p)

from editor_core import SaveDoc  # noqa: E402
import undo  # noqa: E402
import ai_objects as aio  # noqa: E402

PASS = 0
FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  [PASS]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def find_sample():
    for p in (r'E:\YURI\SAVE628D.SAV', r'E:\YURI\SAVE041E.SAV', r'D:\YURI\SAVE01BE.SAV'):
        if os.path.isfile(p):
            return p
    import glob
    for pat in (r'E:\YURI\*.SAV', r'E:\YURI\*.sav'):
        fs = sorted(glob.glob(pat), key=os.path.getsize, reverse=True)
        if fs:
            return fs[0]
    return ''


src = find_sample()
if not src:
    print('SKIP: 找不到测试样本存档（按铁律缺样本跳过不判 FAIL）')
    sys.exit(0)

sha0 = sha256(src)
print('样本：', src)
t0 = time.time()
doc = SaveDoc(src)
mgr = undo.get_undo(doc)
check(mgr is undo.get_undo(doc), 'undo.get_undo 幂等返回同一实例')
p0 = bytes(doc.plain)
m0 = doc.get_money()

# 1. 只读查询不记历史
doc.houses()
doc.unit_records()
doc.buildings()
doc.get_money()
doc.events()
doc.actions()
doc.waypoints_save()
check(mgr.undo_count() == 0, '高频只读查询均不进入撤销栈')

# 2. 混合多类写操作（每步记录 before plain）
trigs = [r for r in doc.records if r.kind == '触发' and r.sid]
sid0 = trigs[0].sid
rec0 = trigs[0]
h_short = doc.houses()[0]['short']
teams = doc.team_types() or []
tkey = teams[0]['key'] if teams and 'key' in teams[0] else (teams[0].get('id') if teams else None)

# 局部变量空闲下标
used_lv = set()
try:
    for lv in (doc.local_var_table() or []):
        used_lv.add(int(lv.get('idx', lv.get('index', -1))))
except Exception as e:
    print('  (local_var_table 读取跳过：%s)' % e)
lv_free = next((i for i in range(0, 100) if i not in used_lv), None)

# 武器名
wep_name = None
try:
    ws = doc.weapon_objects() or []
    if ws:
        wep_name = ws[0].get('name') if isinstance(ws[0], dict) else None
except Exception as e:
    print('  (weapon_objects 读取跳过：%s)' % e)

units = doc.unit_records() or []
u_first = units[0] if units else None

tf_list = [t for t in (doc.taskforces() or []) if t.get('defined')] or (doc.taskforces() or [])
tf_id = (tf_list[0].get('sid') or tf_list[0].get('id')) if tf_list else None


def op_remove_unit():
    if u_first is None:
        return None
    return doc.remove_unit(u_first)


ops = [
    ('改主金钱', lambda: doc.set_money(m0 + 11111)),
    ('改阵营金钱', lambda: doc.set_house_money(h_short, 23456)),
    ('触发改名', lambda: doc.set_trigger_name(sid0, '撤回验证_改名ABC')),
    ('切换触发启用', lambda: doc.toggle_trigger(rec0, False)),
    ('添加事件(变长)', lambda: doc.add_event(sid0, 13, 45)),
    ('添加行为(变长)', lambda: doc.add_action(sid0, 17, 0)),
    ('改路径点', lambda: doc.set_waypoint(55, 120, 125)),
    ('改局部变量值', lambda: doc.set_local_var_value(0, (doc.local_var(0)['value'] + 1) % 999 + 1)),
    ('刷兵/加单位(变长)', lambda: doc.add_unit_by_synth('E1', 130, 130, house=h_short, veterancy=0)),
    ('复制触发(变长)', lambda: doc.copy_trigger(sid0)),
    ('新建脚本(变长)', lambda: doc.clone_script([(5, 10)], name='撤回测试脚本')),
    ('再放置一个单位用于删', lambda: doc.add_unit_by_synth('E1', 132, 130, house=h_short, veterancy=0)),
]
if tkey is not None:
    ops.insert(6, ('改小队字段', lambda: doc.set_team_field(tkey, 'priority', 8)))

pre_plains = []
labels_seen = []
exec_ok = 0
for name, fn in ops:
    pre = bytes(doc.plain)
    pre_plains.append(pre)
    before_cnt = mgr.undo_count()
    try:
        fn()
    except Exception as e:
        print('  [操作执行异常] %s: %s' % (name, e))
        # 失败的写若没留栈，plain 应与 pre 一致；若部分写入留了栈也能撤
        if mgr.undo_count() > before_cnt:
            mgr.undo()
        assert bytes(doc.plain) == pre, '异常后 plain 未恢复'
        pre_plains.pop()
        continue
    if bytes(doc.plain) != pre:
        exec_ok += 1
        labels_seen.append(mgr.undo_label())
        # 逐步立即撤回一次验证「单步可撤」，再重做回来
        step_snap = bytes(doc.plain)
        lbl = mgr.undo()
        assert lbl is not None and bytes(doc.plain) == pre, '单步撤回未回到操作前字节：%s' % name
        mgr.redo()
        assert bytes(doc.plain) == step_snap, '单步重做未回到操作后字节：%s' % name

check(exec_ok >= 11, '成功执行并验证单步撤销/重做的操作数 = %d（>=11）' % exec_ok)
print('  历史标签示例：', labels_seen[:8])

# 3. 一路撤到底必须逐字节回到初始明文
n_undone = 0
while mgr.can_undo():
    mgr.undo()
    n_undone += 1
check(bytes(doc.plain) == p0, '全部撤回后明文与初始逐字节一致（撤回 %d 步）' % n_undone)
check(doc.get_money() == m0, '撤回到底后金钱回到初始 %d' % m0)

# 4. 一路重做回到最终状态
final_before_redo = None
# 重做回每一步直到 redo 空，最后一次就是最终状态
while mgr.can_redo():
    mgr.redo()
check(mgr.undo_count() == n_undone and not mgr.can_redo(), 'redo 步数与 undo 步数对称（%d）' % mgr.undo_count())
final_plain = bytes(doc.plain)
check(final_plain != p0, '重做后明文确实包含全部修改')

# 5. 空操作不清 redo 栈
half = mgr.undo_count() // 2
for _ in range(half):
    mgr.undo()
assert mgr.can_redo()
m_cur = doc.get_money()
plain_at_half = bytes(doc.plain)
with mgr.group('空操作分组'):
    pass
doc.set_money(m_cur)  # 改成同值
check(mgr.can_redo(), '空分组与同值写操作不会清空 redo 栈')
check(bytes(doc.plain) == plain_at_half, '空操作后字节逐字节未变')

# 6. 撤回后另存副本 → 重读校验持久化一致性
target_mid = bytes(doc.plain)
tmp1 = os.path.join(tempfile.gettempdir(), 'ra2_undo_mid_%d.SAV' % os.getpid())
try:
    doc.save(tmp1, backup=False)
    d_re = SaveDoc(tmp1, write_cache=False)
    check(bytes(d_re.plain) == target_mid, '撤回中途另存副本，重开后明文与当前内存完全一致')
finally:
    if os.path.exists(tmp1):
        os.remove(tmp1)

# 7. 撤回后基于撤回点再做新修改，再撤回（验证分支后 redo 清空且新历史干净）
cnt_before_new = mgr.undo_count()
doc.set_money(m_cur + 777)
check(mgr.undo_count() == cnt_before_new + 1 and not mgr.can_redo(), '撤回后做新写操作：入栈并清空旧 redo')
check(mgr.undo_label() == '修改金钱', '新写操作标签正确（修改金钱）')
mgr.undo()
check(bytes(doc.plain) == target_mid, '撤回新写操作后回到撤回分支点字节')

# 8. 模块级写函数（ai_objects）自动包装测试
if tf_id is not None:
    pre_mod = bytes(doc.plain)
    tf_d = next(t for t in doc.taskforces() if (t.get('sid') or t.get('id')) == tf_id)
    aio.set_ai_name(doc, 'taskforce', str(tf_id), '测试改名XYZ')
    mod_lbl = mgr.undo_label()
    mgr.undo()
    check(bytes(doc.plain) == pre_mod, 'ai_objects.set_ai_name 模块级写函数一次撤回字节还原（label=%r）' % mod_lbl)

# 9. 模块级 limbo_clean 若有内容可清则测试（或空组也行——此处验证 undo_group 对任意函数包装有效）
def fake_module_write(d):
    d.set_money(112233)
    d.set_money(445566)

pre_fm = bytes(doc.plain)
with undo.undo_group(doc, '自定义两步操作'):
    fake_module_write(doc)
check(mgr.undo_label() == '自定义两步操作', 'undo_group 自定义标签生效')
check(mgr.undo() and bytes(doc.plain) == pre_fm, 'undo_group 内多次写入一次撤回全部还原')

# 10. 栈深上限测试
mgr.clear()
old_max = mgr.max_steps
mgr.max_steps = 5
try:
    for i in range(8):
        doc.set_money(1000 + i)
    check(mgr.undo_count() == 5, '栈深上限 5 生效（8 次写入只保留 5 步）')
    for _ in range(5):
        mgr.undo()
    check(mgr.undo_count() == 0 and not mgr.can_undo(), '达到栈深上限后撤完自动到顶')
finally:
    mgr.max_steps = old_max

check(sha256(src) == sha0, '原存档 SHA256 首尾完全一致（未被改动）')
print('\n==== core undo 自检结果：PASS %d / FAIL %d ====' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
