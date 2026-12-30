# -*- coding: utf-8 -*-
"""自检：VERA20K 类型武器槽（读 / 改名 / 变长 / 清空 / 落盘）2026-12-07

★验收口径（沿用项目三层）
  ① 结构：每次改完 `vera_edit.verify()` 必须恰好停在最后一字节；
  ② 语义：缓存里的绝对偏移**平移后仍与重新 scan 一致**（这是变长编辑最容易错的地方）；
  ③ 字节：没改动时 `set_many` 返回 0 且一个字节都不许动。

★为什么要专门测「平移」：一份 85MB 的档重扫一次要 4.5 秒，所以改名后靠 `_shift_cache()`
  把缓存偏移整体平移；一旦平移错，下一次改就会写到别的字段里（不报错、进游戏才崩）。

跑法：D:/py/python.exe _selftest_vera_weapon.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, 'core'))
sys.path.insert(0, _HERE)

import vera_edit            # noqa: E402
import vera_weapon          # noqa: E402

OK = []
BAD = []
SKIP = []

SMALL = r'F:\YURI\VERA20K\saves\ALL01UMD.sav'
BIG = r'F:\YURI\VERA20K\saves\SOV01UMD.sav'
OUT = os.path.join(os.environ.get('TEMP', '.'), 'selftest_vera_weapon.sav')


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


def need(p):
    if not os.path.exists(p):
        raise SkipTest('缺样本 %s' % os.path.basename(p))
    return p


def _fresh(path):
    """每次都要一份新 Session（缓存挂在 walker 上）。"""
    return _load_sess(need(path))


def _walk_end(sess):
    return vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


# ---------------------------------------------------------------------------
# 1. 只读：结构自洽
# ---------------------------------------------------------------------------
def t_slot_count():
    sess = _fresh(SMALL)
    d = vera_weapon.scan(sess)
    assert d['types'], '一个 TechnoType 都没读到'
    for r in d['types']:
        assert len(r['base']) == vera_weapon.SLOT_COUNT, '%s base 只有 %d 槽' % (
            r['name'], len(r['base']))
        assert len(r['elite']) == vera_weapon.SLOT_COUNT, '%s elite 槽数不对' % r['name']


def t_e1_known():
    sess = _fresh(SMALL)
    e1 = vera_weapon.by_name(sess, 'E1')
    assert e1 is not None, '找不到 E1'
    b = {s['idx']: s['name'] for s in e1['base'] if s['name']}
    assert b.get(0) == 'M60', 'E1 主武器应是 M60，读到 %r' % (b.get(0),)
    assert b.get(1) == 'Para', 'E1 副武器应是 Para，读到 %r' % (b.get(1),)


def t_weapon_names_exist():
    sess = _fresh(SMALL)
    d = vera_weapon.scan(sess)
    known = set(w.upper() for w in d['weapons'])
    assert len(known) > 50, '武器类型只有 %d 种，明显不对' % len(known)
    miss = set()
    for r in d['types']:
        for s in r['base'] + r['elite'] + r['extra_base'] + r['extra_elite']:
            if s['name'] and s['name'].upper() not in known:
                miss.add(s['name'])
    # 允许极少数（有的 mod 引用没进 Weapon 家族的条目），但不能成片
    assert len(miss) <= max(3, len(known) // 20), '有 %d 个武器名在 Weapon 家族里不存在：%s' % (
        len(miss), sorted(miss)[:8])


def t_families():
    sess = _fresh(SMALL)
    c = vera_weapon.scan(sess)['counts']
    for f in ('Building', 'Vehicle', 'Infantry', 'Aircraft', 'Weapon'):
        assert c.get(f, 0) > 0, '%s 家族是空的' % f
    assert c.get('Infantry', 0) >= 20, '步兵只有 %d 个，可疑' % c.get('Infantry', 0)


def t_rows_view():
    sess = _fresh(SMALL)
    rs = vera_weapon.rows(sess, 'Infantry', 'E')
    assert rs, '筛 Infantry + "E" 一条都没有'
    for r in rs:
        assert r['n_base'] >= 0
    e1 = [r for r in rs if r['name'] == 'E1']
    assert e1 and e1[0]['primary'] == 'M60'
    assert vera_weapon.rows(sess, '全部', 'E1'), '不筛家族应能查到 E1'


# ---------------------------------------------------------------------------
# 2. 写入：等长 / 变长 / 清空 / 填空
# ---------------------------------------------------------------------------
def t_same_len():
    sess = _fresh(SMALL)
    n = vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'MP5')
    assert n == 1, '应该改了 1 个槽，返回 %r' % n
    assert _walk_end(sess), '改完结构走不到底'
    b = {s['idx']: s['name'] for s in vera_weapon.by_name(sess, 'E1')['base'] if s['name']}
    assert b.get(0) == 'MP5', '回读是 %r' % (b.get(0),)
    assert b.get(1) == 'Para', '副武器被动了：%r' % (b.get(1),)
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M60')
    assert _walk_end(sess)


def t_longer_name():
    """M60(3) → M1Carbine(9)：变长，后续所有偏移必须跟着走。"""
    sess = _fresh(SMALL)
    d = vera_weapon.scan(sess)
    names_before = [r['name'] for r in d['types']]
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M1Carbine')
    assert _walk_end(sess), '变长改名后结构走不到底'
    # 缓存平移必须与真实位置一致：用平移后的 row 再改一次，仍要正确
    e1 = vera_weapon.by_name(sess, 'E1')
    assert e1 is not None, 'E1 丢了'
    b = {s['idx']: s['name'] for s in e1['base'] if s['name']}
    assert b.get(0) == 'M1Carbine', '回读是 %r' % (b.get(0),)
    # 改名不该影响别的类型
    names_after = [r['name'] for r in vera_weapon.scan(sess)['types']]
    assert names_before == names_after, '类型列表被改坏了'


def t_shift_equals_rescan():
    """★核心：平移后的偏移 == 重新扫描得到的偏移。"""
    sess = _fresh(SMALL)
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M1Carbine')
    shifted = {r['name']: r['slots_off'] for r in vera_weapon.scan(sess)['types']}
    vera_weapon._CACHE.clear()                     # 逼它真走一遍
    fresh = {r['name']: r['slots_off'] for r in vera_weapon.scan(sess)['types']}
    bad = [k for k in shifted if shifted[k] != fresh.get(k)]
    assert not bad, '平移与重扫不一致：%s' % bad[:5]


def t_clear_slot():
    sess = _fresh(SMALL)
    vera_weapon.set_weapon(sess, 'E1', 'base', 1, None)
    assert _walk_end(sess), '清空后结构走不到底'
    b = {s['idx']: s['name'] for s in vera_weapon.by_name(sess, 'E1')['base'] if s['name']}
    assert 1 not in b, '副武器没清掉：%r' % (b,)
    assert b.get(0) == 'M60', '主武器被动了'


def t_fill_empty():
    sess = _fresh(SMALL)
    slot = None
    for r in vera_weapon.scan(sess)['types']:
        for s in r['base']:
            if s['name'] is None:
                slot = (r, s['idx'])
                break
        if slot:
            break
    assert slot, '没有一个空槽可用'
    row, idx = slot
    vera_weapon.set_weapon(sess, row['name'], 'base', idx, 'Vulcan')
    assert _walk_end(sess), '填空后结构走不到底'
    got = {s['idx']: s['name'] for s in vera_weapon.by_name(sess, row['name'])['base']
           if s['name']}
    assert got.get(idx) == 'Vulcan', '回读是 %r' % (got.get(idx),)


def t_noop():
    sess = _fresh(SMALL)
    before = bytes(sess.buf)
    row = vera_weapon.by_name(sess, 'E1')
    n = vera_weapon.set_many(sess, [(row, 'base', 0, 'M60')])
    assert n == 0, '同名也报了改动 %r' % n
    assert bytes(sess.buf) == before, '没改动却动了字节'


def t_batch_cross_family():
    sess = _fresh(SMALL)
    a = vera_weapon.by_name(sess, 'E1')
    b = vera_weapon.by_name(sess, 'HTNK')
    if b is None:
        raise SkipTest('这份地图没有 HTNK')
    n = vera_weapon.set_many(sess, [(a, 'base', 0, 'MP5'),
                                    (b, 'elite', 0, 'M1Carbine')])
    assert n == 2, '应该改 2 处，返回 %r' % n
    assert _walk_end(sess), '跨家族批量后结构走不到底'
    got = {s['idx']: s['name'] for s in vera_weapon.by_name(sess, 'E1')['base'] if s['name']}
    assert got.get(0) == 'MP5', 'E1 没改成 MP5：%r' % (got,)
    hb = vera_weapon.by_name(sess, 'HTNK')
    eg = {s['idx']: s['name'] for s in hb['elite'] if s['name']}
    assert eg.get(0) == 'M1Carbine', 'HTNK 精英主武器没写进去：%r' % (eg,)


def t_bad_args():
    sess = _fresh(SMALL)
    for args in (('E1', 'nope', 0, 'M60'),
                 ('E1', 'base', 99, 'M60'),
                 ('E1', 'base', 0, 'a\nb'),
                 ('NO_SUCH_TYPE', 'base', 0, 'M60')):
        try:
            vera_weapon.set_weapon(sess, *args)
        except ValueError:
            continue
        raise AssertionError('应该拒绝的参数没被拒：%r' % (args,))


def t_known_weapon():
    sess = _fresh(SMALL)
    assert vera_weapon.known_weapon(sess, 'M60'), 'M60 应该存在'
    assert not vera_weapon.known_weapon(sess, 'NO_SUCH_WEAPON_XYZ'), '假名字被判存在'


def t_rules_hash_zeroed():
    """改过类型表必须把信封 `rules_hash` 置 0 —— 否则引擎报 RulesMismatch。

    引擎把「精英槽是不是 Some」折进了 `simulation_config_hash`（`art-weapon-flh-v2` 段），
    而 `CONVERTED_RULES_HASH = 0` 是它认可的"跳过摘要比对"标志。
    """
    sess = _fresh(SMALL)
    old = sess.env['rules_hash']
    assert old != 0, '样本的 rules_hash 本来就是 0，测不出东西'
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M1Carbine')
    assert sess.env['rules_hash'] == 0, 'rules_hash 没置 0（还是 0x%016X）' % sess.env['rules_hash']
    off = sess.env['rules_off']
    import struct as _s
    assert _s.unpack_from('<Q', sess.buf, off)[0] == 0, '文件里的 rules_hash 不是 0'
    assert _walk_end(sess), '置 0 之后走不到底'


def t_rules_hash_kept_on_noop():
    """没改动时不许动 rules_hash（别让玩家莫名其妙变成"转换过的存档"）。"""
    sess = _fresh(SMALL)
    old = sess.env['rules_hash']
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M60')
    assert sess.env['rules_hash'] == old, '没有实际改动也把 rules_hash 清零了'


def t_stale_row_after_splice():
    """真实场景：别处发生了一次拼接，但**没告诉**武器表缓存 —— 旧 row 必须被拒。

    `_shift_cache()` 是给"自己这次改动"用的；别人（挪位/克隆/建标签）改了长度时，
    我们的偏移就全废了，这时候宁可报错让人重开，也不能按旧偏移把武器名写到别处。
    """
    sess = _fresh(SMALL)
    d = vera_weapon.scan(sess)
    stale = vera_weapon.by_name(sess, 'E1')
    first = d['types'][0]
    slot = next((s for s in first['base'] if s['name'] is None), None)
    if slot is None:
        raise SkipTest('第一个类型没有空槽可用')
    c, old_len, body = vera_weapon._slot_edit(slot, 'AB')
    import vera_occupancy as vo
    vo.apply_batch(sess, [(0, c, old_len, body, 0)])     # 故意不调 _shift_cache
    try:
        vera_weapon.set_many(sess, [(stale, 'base', 0, 'MP5')])
    except ValueError:
        return
    raise AssertionError('过期 row 没被拦住 —— 会写到别的字段里')


# ---------------------------------------------------------------------------
# 3. 落盘 → 重新载入
# ---------------------------------------------------------------------------
def t_save_reload():
    sess = _fresh(SMALL)
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M1Carbine')
    with open(OUT, 'wb') as f:
        f.write(sess.buf)
    s2 = _load_sess(OUT)
    assert vera_edit.verify(s2.schema, s2.buf) == len(s2.buf), '落盘后走不到底'
    b = {s['idx']: s['name'] for s in vera_weapon.by_name(s2, 'E1')['base'] if s['name']}
    assert b.get(0) == 'M1Carbine', '落盘回读是 %r' % (b.get(0),)
    # 落盘后 E1 之外的类型也不能被顶掉
    assert vera_weapon.by_name(s2, 'E2') is not None, 'E2 丢了'


def t_big_read():
    sess = _load_sess(need(BIG))
    d = vera_weapon.scan(sess)
    assert len(d['types']) >= 500, '大档只有 %d 个类型' % len(d['types'])
    e1 = vera_weapon.by_name(sess, 'E1')
    assert e1 and any(s['name'] == 'M60' for s in e1['base']), '大档 E1 没主武器'


def t_big_edit():
    """85MB 上改一个：必须走到尾，且平移与重扫一致。

    ★不能拿 E1 自己的 `slots_off` 比 —— 武器名在 `weapon_slots` **内部**，
      E1 自己的起点根本没动；要看**排在它后面**的类型有没有跟着 +6。
    """
    sess = _load_sess(need(BIG))
    d = vera_weapon.scan(sess)
    names = [r['name'] for r in d['types']]
    if 'E1' not in names or names.index('E1') + 1 >= len(names):
        raise SkipTest('大档里 E1 排在最后')
    i = names.index('E1')
    nxt = d['types'][i + 1]['name']
    off0 = d['types'][i + 1]['slots_off']
    vera_weapon.set_weapon(sess, 'E1', 'base', 0, 'M1Carbine')
    assert _walk_end(sess), '大档变长改名后走不到底'
    e1 = vera_weapon.by_name(sess, 'E1')
    assert any(s['name'] == 'M1Carbine' for s in e1['base']), 'E1 没改成 M1Carbine'
    off1 = vera_weapon.by_name(sess, nxt)['slots_off']
    assert off1 == off0 + 6, '%s 的偏移没跟着平移（%+d，应为 +6）' % (nxt, off1 - off0)
    vera_weapon._CACHE.clear()                     # 逼它真走一遍
    fresh = vera_weapon.by_name(sess, nxt)
    assert fresh['slots_off'] == off1, '大档平移与重扫不一致'


# ---------------------------------------------------------------------------
def main():
    print('VERA 武器槽自检  %s' % __file__)
    check('槽数恒 18', t_slot_count)
    check('E1 = M60 / Para', t_e1_known)
    check('武器名都能在 Weapon 家族里找到', t_weapon_names_exist)
    check('五个家族都有东西', t_families)
    check('表格视图（家族筛选 + 搜索）', t_rows_view)

    check('等长改名', t_same_len)
    check('变长改名', t_longer_name)
    check('平移偏移 == 重扫偏移', t_shift_equals_rescan)
    check('清空槽位', t_clear_slot)
    check('给空槽填值', t_fill_empty)
    check('同名不写盘', t_noop)
    check('跨家族批量', t_batch_cross_family)
    check('坏参数要拒绝', t_bad_args)
    check('武器名存在性校验', t_known_weapon)
    check('改完 rules_hash 置 0', t_rules_hash_zeroed)
    check('无改动不动 rules_hash', t_rules_hash_kept_on_noop)
    check('拼接后旧 row 必须被拒', t_stale_row_after_splice)
    check('落盘后重新载入', t_save_reload)

    check('大档只读', t_big_read)
    check('大档变长改名', t_big_edit)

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
