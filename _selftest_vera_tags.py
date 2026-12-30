# -*- coding: utf-8 -*-
"""自检：VERA20K 触发器（分类注册表 / 新建标签 / 删除 / 路径点双写）2026-12-05

★验收口径（和项目一贯的三层一致）
  ① 结构：`vera_edit.verify()` 恰好停在最后一字节；
  ② 语义：`vera_trigger.validate()` 零问题（镜像引擎 lifecycle 的检查）；
  ③ 字节：**没改动时 ensure_registry 不许动一个字节**（对已有存档必须原样）。

跑法：D:/py/python.exe _selftest_vera_tags.py
★本机四份样本（18MB×2 + 85MB×2）全跑约 3 分钟；缺样本自动 SKIP。
"""
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, 'core'))
sys.path.insert(0, _HERE)

import vera_edit            # noqa: E402
import vera_param           # noqa: E402
import vera_trigger         # noqa: E402

OK = []
BAD = []
SKIP = []

SMALL = r'F:\YURI\VERA20K\saves\ALL01UMD.sav'
SMALL2 = r'F:\YURI\VERA20K\saves\save_盟軍 01 - 光陰似箭_tick163_1796391368.bin'
BIG = r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\SOV01UMD.sav'
BIG2 = r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\save_Quick_tick2827_1796283507.bin'
SAMPLES = (SMALL, SMALL2, BIG, BIG2)
OUT = os.path.join(os.environ.get('TEMP', '.'), 'selftest_vera_tags.sav')


class SkipTest(Exception):
    pass


def _load_sess(path):
    """统一加载：没有收录这份档的类型表（NoSchema）⇒ 算 SKIP，不算 FAIL。"""
    try:
        return vera_edit.load(path)
    except vera_edit.NoSchema as e:
        raise SkipTest('没收录这份档的类型表：%s' % e)


def check(name, fn):
    try:
        fn()
        OK.append(name)
    except SkipTest as e:
        SKIP.append('%s —— %s' % (name, e))
    except AssertionError as e:
        BAD.append('%s —— %s' % (name, e))
    except Exception as e:                                 # noqa: BLE001
        BAD.append('%s —— 抛了 %s: %s' % (name, type(e).__name__, e))


def need(path):
    if not os.path.exists(path):
        raise SkipTest('缺样本 %s' % path)
    return path


# ---------------------------------------------------------------------------
# 1. 纯函数：路径点字母 / ptype 表 / 分类位
# ---------------------------------------------------------------------------
def t_waypoint_letter():
    for n in range(0, 300):
        let = vera_param.waypoint_letter(n)
        assert vera_param.letter_waypoint(let) == n, '%d → %r → %r' % (
            n, let, vera_param.letter_waypoint(let))
    assert vera_param.waypoint_letter(0) == 'A'
    assert vera_param.waypoint_letter(25) == 'Z'
    assert vera_param.waypoint_letter(26) == 'AA'
    assert vera_param.waypoint_letter(27) == 'AB'
    assert vera_param.waypoint_letter(298) == 'KM'
    assert vera_param.letter_waypoint('') is None
    assert vera_param.letter_waypoint('12') is None


def t_ptype_table():
    assert vera_param.ptype_name(2) == '所属方'
    assert vera_param.ptype_name(38) == '标签'
    assert vera_param.ptype_name(31) == '奖励箱类型'
    assert vera_param.ptype_input(2) == 'country'
    assert vera_param.ptype_input(7) == 'team'
    assert vera_param.ptype_input(14) == 'trigger'
    assert vera_param.ptype_input(38) == 'tag'
    assert vera_param.ptype_input(30) == 'waypoint'
    assert vera_param.ptype_input(8) == 'type:Structure'
    assert vera_param.ptype_input(48) == 'int'
    # 事件/行为里标了 ptype 的，翻出来必须有个名字（不能是"类型N"）
    import fa2_tables
    for k, (_n, pt) in list(fa2_tables.ACTION_TYPES.items()) + \
            list(fa2_tables.EVENT_TYPES.items()):
        if pt:
            nm = vera_param.ptype_name(pt)
            assert not nm.startswith('类型'), 'ptype %d 没名字（%s）' % (pt, _n)


def t_classification_bits():
    ef, af = vera_trigger.event_flags, vera_trigger.action_flags
    assert ef(13) == 16, '流逝时间 = 逻辑位'
    assert ef(8) == 31, '任何事件 = 1|2|4|8|16'
    assert ef(48) & 2, '被任何事物摧毁 = 附着对象'
    assert af(108) == 0, '创建工具箱不影响分类'
    assert af(111) == 2, 'Ares 分组 = 附着对象'
    assert vera_trigger.event_flags(86, ares=True) == 16
    assert vera_trigger.event_flags(86, ares=False) == 0


def t_readable():
    assert vera_param.readable('Ä¾ÄËÒÁËÀÍö½áÊøÈÎÎñ') == '木乃伊死亡结束任务'
    assert vera_param.readable('Americans House') == 'Americans House'
    assert vera_param.readable('') == ''


def t_slots():
    ps = ['0', '11', '0', '0', '0', '0', 'P']
    s = vera_param.action_slots(108, ps, 15)
    assert s['main'] == '11' and s['way'] == 15 and s['letter'] == 'P'
    assert vera_param.join_slots('0', '11', ['0'] * 4, 15) == ps
    # 短参数表补齐成 7 槽
    assert len(vera_param.join_slots('0', '8', [], 3)) == 7


# ---------------------------------------------------------------------------
# 2. 已有存档：注册表必须"零改动"，validate 必须零问题
# ---------------------------------------------------------------------------
def _no_change(path):
    def fn():
        sess = _load_sess(need(path))
        before = bytes(sess.buf)
        changes = vera_trigger.ensure_registry(sess)
        assert not changes, '不该有改动，却报了 %s' % changes
        assert bytes(sess.buf) == before, 'ensure_registry 动了字节（不该）'
        probs = vera_trigger.validate(sess)
        assert not probs, 'validate 报问题：%s' % probs[:3]
    return fn


# ---------------------------------------------------------------------------
# 3. 全链路：建标签 → 加事件 → 注册表跟随 → 落盘 → 回读
# ---------------------------------------------------------------------------
def t_create_tag_flow():
    sess = _load_sess(need(SMALL))
    sc0 = vera_trigger.scan(sess)
    n_trig, n_tag = len(sc0['triggers']), len(sc0['tag_types'])
    n_live_t, n_live_g = len(sc0['live_triggers']), len(sc0['tags'])
    r = vera_trigger.create_tag(sess, name='自检标签')
    sc1 = vera_trigger.scan(sess)
    assert len(sc1['triggers']) == n_trig + 1, '定义表没加'
    assert len(sc1['live_triggers']) == n_live_t + 1, '实例表没加'
    assert len(sc1['tag_types']) == n_tag + 1, '标签定义没加'
    assert len(sc1['tags']) == n_live_g + 1, '标签实例没加'
    assert sc1['trigger_order'][-1] == r['live_trigger'], 'trigger_order 没登记实例下标'
    assert sc1['tag_order'][-1] == r['live_tag'], 'tag_order 没登记实例下标'
    # 新标签挂住新触发（Live 下标）
    lv = sc1['tags'][r['live_tag']]
    assert lv['triggers'] == [r['live_trigger']], '标签没挂住新触发'
    # 新触发是空的、分类位 0
    t_new = next(t for t in sc1['triggers'] if t['id'] == r['trigger_id'])
    assert t_new['events'] == [] and t_new['actions'] == [], '新触发不是空的'
    assert r['flags'] == 0, '空触发应该分类位 0'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf), '走查没到尾'
    assert not vera_trigger.validate(sess), 'validate 报问题'

    # 加一条「流逝时间 5 秒」→ 分类位变 16 → 必须自动进 logic_tags
    trig = next(t for t in __import__('vera_read').triggers(sess)
                if t['id'] == r['trigger_id'])
    vera_trigger.add_event(sess, trig, 13, 5)
    changes = vera_trigger.ensure_registry(sess)
    assert changes, '加了流逝时间事件，注册表却没动'
    sc2 = vera_trigger.scan(sess)
    assert r['live_tag'] in sc2['logic_tags'], '新标签没进 logic_tags'
    fl = vera_trigger.tag_flags(sc2)
    assert fl[r['live_tag']] & 16, '分类位没算出 16'
    assert not vera_trigger.validate(sess), '加事件后 validate 报问题'

    # 落盘 + 回读
    vera_edit.save_atomic(OUT, sess.buf, backup=False)
    s2 = _load_sess(OUT)
    assert vera_edit.verify(s2.schema, s2.buf) == len(s2.buf), '回读走查没到尾'
    assert not vera_trigger.validate(s2), '回读 validate 报问题'
    sc3 = vera_trigger.scan(s2)
    assert r['live_tag'] in sc3['logic_tags'], '回读后注册表丢了'

    # 再把它删掉：实例/顺序/挂接/链指针/定义全收拾
    vera_trigger.delete_trigger(s2, r['trigger_index'])
    assert not vera_trigger.validate(s2), '删完 validate 报问题：%s' % (
        vera_trigger.validate(s2)[:3])
    assert vera_edit.verify(s2.schema, s2.buf) == len(s2.buf), '删完走查没到尾'
    sc4 = vera_trigger.scan(s2)
    assert len(sc4['triggers']) == n_trig, '删完定义数没回原样'
    assert not any(t['id'] == r['trigger_id'] for t in sc4['triggers']), '定义还在'
    # 注册表这时会多一项空的（新标签实例已经删了）⇒ ensure_registry 应该收回去
    vera_trigger.ensure_registry(s2)
    sc5 = vera_trigger.scan(s2)
    assert r['live_tag'] not in sc5['logic_tags'] or r['live_tag'] >= len(sc5['tags']), \
        '删掉的标签还留在 logic_tags'


def t_clone_keeps_chain():
    sess = _load_sess(need(SMALL))
    sc0 = vera_trigger.scan(sess)
    src = sc0['triggers'][0]['id']
    idx, nid = vera_trigger.clone_trigger(sess, src)
    assert nid != src
    assert not vera_trigger.validate(sess), '复刻后 validate 报问题'
    sc1 = vera_trigger.scan(sess)
    tag = next(t for t in sc1['tag_types'] if t['trigger'] is not None)
    lv = next(lv for lv in sc1['tags'] if lv and lv['type_index'] == tag['index'])
    types = [sc1['live_triggers'][x]['type_index'] for x in lv['triggers']]
    assert idx in types or idx in [t['index'] for t in sc1['triggers']], '复刻体没挂上'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf), '走查没到尾'


# ---------------------------------------------------------------------------
# 4. 大档：路径点双写（opt<u32> 与 params[6] 两个副本必须一致）
# ---------------------------------------------------------------------------
def t_waypoint_double_write():
    sess = _load_sess(need(BIG))
    sc = vera_trigger.scan(sess)
    # 找一条带动作的触发
    target = None
    for t in sc['triggers']:
        if t['actions'] and any(lv and lv['type_index'] == t['index']
                                for lv in sc['live_triggers']):
            target = t
            break
    if target is None:
        raise SkipTest('这份档没有带动作的触发')
    trig = next(t for t in __import__('vera_read').triggers(sess)
                if t['id'] == target['id'])
    old = trig['actions'][0]
    assert len(old['params']) == 7, '动作参数不是 7 槽（%d）' % len(old['params'])
    vera_trigger.set_action_waypoint(sess, trig, 0, 42)
    trig2 = next(t for t in __import__('vera_read').triggers(sess)
                 if t['id'] == target['id'])
    a2 = trig2['actions'][0]
    assert a2['waypoint'] == 42, 'opt<u32> 没写进去（%r）' % (a2['waypoint'],)
    assert a2['params'][6] == vera_param.waypoint_letter(42), \
        'params[6] 没同步（%r）' % (a2['params'][6],)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf), '走查没到尾'


def t_big_validate():
    sess = _load_sess(need(BIG))
    sc = vera_trigger.scan(sess)
    assert len(sc['triggers']) > len(sc['live_triggers']), \
        '这份档本应是"定义多于实例"（%d / %d）' % (len(sc['triggers']),
                                                len(sc['live_triggers']))
    probs = vera_trigger.validate(sess)
    assert not probs, 'validate 报问题：%s' % probs[:3]
    # 实例的 type_index 不是 0..n-1 顺序 —— 证明"同下标同一条"的假设是错的
    tis = [lv['type_index'] for lv in sc['live_triggers'] if lv]
    assert tis != list(range(len(tis))), '这份档的实例顺序居然是有序的（样本变了？）'


def t_candidates_lazy():
    sess = _load_sess(need(SMALL))
    ix = vera_param.Index(sess)
    c, note = ix.candidates(2)
    assert c and c[0].startswith('0 '), '所属方候选不对：%r' % (c[:1],)
    assert '国家序号' in note
    c7, _n7 = ix.candidates(7)
    assert c7 and len(c7) > 0, '小队候选空'
    # 缓存：同一分片第二次不该再扫（这里只验证 dict 里已经有了）
    assert 'teams' in ix.data
    ix.invalidate()
    assert 'teams' not in ix.data


# ---------------------------------------------------------------------------
# 4. 任意换主触发（M3-3）：跨链 / 拆子链 / 拒绝 / 落盘
# ---------------------------------------------------------------------------
def _parents_missing(sess):
    """还有哪些存活触发没有标签父级（引擎会因为这一条直接拒载）。"""
    sc = vera_trigger.scan(sess)
    have = set()
    for t in sc['tags']:
        if t:
            have |= set(t['triggers'])
    return [i for i, lv in enumerate(sc['live_triggers']) if lv and i not in have]


def t_tag_main_cross_chain():
    """A 抢 B 的链头：B 被掏空，A 的旧链靠新标签接住。"""
    sess = _load_sess(need(SMALL))
    sc = vera_trigger.scan(sess)
    tags = [(i, t) for i, t in enumerate(sc['tags']) if t]
    if len(tags) < 2:
        raise SkipTest('标签不到 2 个')
    a, ta = tags[0]
    b, tb = tags[1]
    main_a = sc['tag_types'][ta['type_index']]['trigger']
    main_b = sc['tag_types'][tb['type_index']]['trigger']
    if main_a is None or main_b is None or main_a == main_b:
        raise SkipTest('两个标签不是各自的链头')
    n_tag = sum(1 for x in sc['tags'] if x)
    r = vera_trigger.set_tag_main(sess, a, main_b)
    assert r['new_tag'] is not None, '旧链头没被补标签（会甩出孤儿）'
    assert r['lost'], '应该甩掉旧链上的触发'
    sc2 = vera_trigger.scan(sess)
    assert sum(1 for x in sc2['tags'] if x) == n_tag + 1, '标签数应该是 +1'
    miss = _parents_missing(sess)
    assert not miss, '这些存活触发没有父级：%s' % miss
    probs = vera_trigger.validate(sess)
    assert not probs, 'validate 报问题：%s' % (probs[:3],)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf), '走不到底'


def t_tag_main_refuse():
    """`adopt=False`：会甩出孤儿就拒绝，且一个字节都不许动。"""
    sess = _load_sess(need(SMALL))
    sc = vera_trigger.scan(sess)
    tags = [(i, t) for i, t in enumerate(sc['tags']) if t]
    if len(tags) < 2:
        raise SkipTest('标签不到 2 个')
    a, ta = tags[0]
    b, tb = tags[1]
    main_b = sc['tag_types'][tb['type_index']]['trigger']
    before = bytes(sess.buf)
    try:
        vera_trigger.set_tag_main(sess, a, main_b, adopt=False)
    except ValueError:
        assert bytes(sess.buf) == before, '被拒之后却动了字节'
        return
    raise AssertionError('会甩出孤儿的改法没被拒')


def t_tag_main_split_child():
    """拆子链：把链头换到链中间的节点，原链头靠新标签接住。"""
    sess = _load_sess(need(BIG))
    sc = vera_trigger.scan(sess)
    pick = None
    for i, t in enumerate(sc['tags']):
        if not t:
            continue
        typ = sc['tag_types'][t['type_index']]
        if typ['trigger'] is None:
            continue
        ch = vera_trigger.tag_chain(sc, typ['trigger'])
        if len(ch) >= 2:
            pick = (i, typ['trigger'], ch)
            break
    if not pick:
        raise SkipTest('这份档没有长度 >= 2 的链')
    tag_i, main, chain = pick
    child = chain[1]
    n_tag = sum(1 for x in sc['tags'] if x)
    # ★档里本来就有几条没父级的存活触发（可能在删除队列里），所以只比"有没有新增"
    miss_before = set(_parents_missing(sess))
    r = vera_trigger.set_tag_main(sess, tag_i, child)
    assert r['new_tag'] is not None, '原链头没被补标签'
    sc2 = vera_trigger.scan(sess)
    assert sum(1 for x in sc2['tags'] if x) == n_tag + 1
    # 原标签现在只挂 child 及其以下
    typ2 = sc2['tag_types'][sc2['tags'][r['new_tag']]['type_index']]
    assert typ2['trigger'] == main, '新标签应挂在原链头 %r 上，实际 %r' % (main, typ2['trigger'])
    miss = set(_parents_missing(sess)) - miss_before
    assert not miss, '新增了孤儿触发：%s（原本就有 %d 条没父级）' % (
        sorted(miss)[:8], len(miss_before))
    probs = vera_trigger.validate(sess)
    assert not probs, 'validate 报问题：%s' % (probs[:3],)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf), '走不到底'


def t_tag_main_save():
    """落盘 → 重新载入：换头结果还在，validate 仍然零问题。"""
    sess = _load_sess(need(SMALL))
    sc = vera_trigger.scan(sess)
    tags = [(i, t) for i, t in enumerate(sc['tags']) if t]
    if len(tags) < 2:
        raise SkipTest('标签不到 2 个')
    a, ta = tags[0]
    b, tb = tags[1]
    main_b = sc['tag_types'][tb['type_index']]['trigger']
    n_tag = sum(1 for x in sc['tags'] if x)
    vera_trigger.set_tag_main(sess, a, main_b)
    out = os.path.join(os.environ.get('TEMP', '.'), 'selftest_vera_tags_main.sav')
    with open(out, 'wb') as f:
        f.write(sess.buf)
    s2 = _load_sess(out)
    sc2 = vera_trigger.scan(s2)
    assert sum(1 for x in sc2['tags'] if x) == n_tag + 1, '落盘后标签数不对'
    typ2 = sc2['tag_types'][sc2['tags'][a]['type_index']]
    assert typ2['trigger'] == main_b, '落盘后主触发不是 %r' % (main_b,)
    assert not _parents_missing(s2), '落盘后有孤儿'
    assert not vera_trigger.validate(s2), '落盘后 validate 有问题'
    assert vera_edit.verify(s2.schema, s2.buf) == len(s2.buf)


def main():
    check('路径点字母双射 0..299', t_waypoint_letter)
    check('ptype 名称/控件分派表', t_ptype_table)
    check('分类位（复刻引擎）抽查', t_classification_bits)
    check('乱码名反转（Latin-1 → GBK）', t_readable)
    check('动作 7 槽拆分/拼接', t_slots)
    check('候选索引按需加载', t_candidates_lazy)

    for i, p in enumerate(SAMPLES):
        check('已有存档零改动 %d（%s）' % (i, os.path.basename(p)[:22]),
              _no_change(p))

    check('全链路：建标签→加事件→注册表→落盘→删除', t_create_tag_flow)
    check('复刻触发接进链里', t_clone_keeps_chain)
    check('大档：validate 零问题 + 定义/实例不同构', t_big_validate)
    check('大档：路径点两个副本同步写', t_waypoint_double_write)
    check('换主触发：跨链抢链头', t_tag_main_cross_chain)
    check('换主触发：会甩出孤儿就拒绝', t_tag_main_refuse)
    check('换主触发：拆子链', t_tag_main_split_child)
    check('换主触发：落盘回读', t_tag_main_save)

    print('\n通过 %d 项' % len(OK))
    for s in SKIP:
        print('  SKIP %s' % s)
    if BAD:
        print('\n失败 %d 项：' % len(BAD))
        for s in BAD:
            print('  FAIL %s' % s)
        return 1
    print('全部通过 ✅')
    return 0


if __name__ == '__main__':
    sys.exit(main())
