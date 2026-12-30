# -*- coding: utf-8 -*-
"""自检：VERA20K 存档的「信封级只读」链路（2026-12-04）

跑法：
    python _selftest_vera_snapshot.py

★样本策略（按项目铁律）：真实存档只当**可选**样本 —— 游戏目录里的 `.sav` 随时会被
  同名默认档顶替（`E:/YURI` 那次教训），样本不在就**跳过**，不算 FAIL。
  结构性断言（乱码/截断/版本不符/非 VERA 档）用合成字节，任何机器上都能跑。
"""
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, 'core'))
sys.path.insert(0, _HERE)

import vera_snapshot as vs            # noqa: E402

OK = []
BAD = []
SKIP = []


class SkipTest(Exception):
    """样本不在就跳过（不是失败）。"""


def check(name, fn):
    try:
        fn()
        OK.append(name)
    except SkipTest as e:
        SKIP.append('%s —— %s' % (name, e))
    except AssertionError as e:
        BAD.append('%s —— %s' % (name, e))
    except Exception as e:
        BAD.append('%s —— 抛了 %s: %s' % (name, type(e).__name__, e))


def skip(name, why):
    SKIP.append('%s —— %s' % (name, why))


# ---------------- 合成样本 ----------------

def make_env(desc='测试档', map_name='TEST.MAP', layout=0xB3B99F82,
             env_ver=2, tick=123, ts=1796283507, compat=0, body=b'\x00' * 32):
    def s(x):
        b = x.encode('utf-8')
        return struct.pack('<Q', len(b)) + b
    head = (vs.MAGIC + struct.pack('<II', env_ver, layout) + s(desc)
            + struct.pack('<QQQQ', 0xFFB0631D8A98F584, 0x3E6FAE00B2C2CDBC, tick, ts)
            + s(map_name) + struct.pack('<I', compat))
    return head + body


def t_synthetic_roundtrip():
    raw = make_env()
    env = vs.envelope(raw)
    assert env['envelope_version'] == 2, env['envelope_version']
    assert env['layout'] == 0xB3B99F82, hex(env['layout'])
    assert env['description'] == '测试档', env['description']
    assert env['map_name'] == 'TEST.MAP', env['map_name']
    assert env['tick'] == 123 and env['save_timestamp'] == 1796283507, env
    assert env['header_len'] == len(raw) - 32, (env['header_len'], len(raw))
    assert env['body_len'] == 32, env['body_len']


def t_bad_magic():
    try:
        vs.envelope(b'NOTVERA\x00' + b'\x00' * 64)
    except vs.VeraFormatError as e:
        assert 'VERA20K' in str(e), str(e)
        return
    raise AssertionError('非 VERA 存档居然解析成功了')


def t_truncated():
    raw = make_env(desc='很长的描述' * 40)
    for cut in (4, 12, 20, len(raw) - 40):
        try:
            vs.envelope(raw[:cut])
        except vs.VeraFormatError:
            continue
        except Exception as e:                 # struct.error / IndexError 都算不合格
            raise AssertionError('截断到 %d 字节时抛了 %s（应统一是 VeraFormatError）'
                                 % (cut, type(e).__name__))
        raise AssertionError('截断到 %d 字节居然解析成功' % cut)


def t_wrong_version():
    try:
        vs.envelope(make_env(env_ver=1))
    except vs.VeraFormatError as e:
        assert '信封版本' in str(e), str(e)
        return
    raise AssertionError('信封版本 1 应被拒绝（字段与 v2 不同，硬解会错位）')


def t_huge_string_rejected():
    raw = bytearray(make_env())
    struct.pack_into('<Q', raw, 16, 10 ** 9)     # description 长度写成 1GB
    try:
        vs.envelope(bytes(raw))
    except vs.VeraFormatError as e:
        assert '长度异常' in str(e), str(e)
        return
    raise AssertionError('离谱的字符串长度应被拒绝')


def t_info_and_report():
    env = vs.envelope(make_env())
    info = vs.info_dict(env)
    for k in ('格式', '任务名', '存档名', '地图', '时间', 'layout', '规则', '大小'):
        assert k in info, k
    assert info['layout'] == '0xB3B99F82', info['layout']
    assert '0xB3B99F82' in vs.layout_note(env['layout'])
    txt = vs.report(env, 'x.sav')
    for k in ('存档名', '地图', '模拟帧号', '地图哈希', '规则哈希'):
        assert k in txt, k
    # 收录了类型表就说"能改什么"，没收录就说"只能看" —— 两种措辞都算过
    assert ('能改' in txt) or ('只能看' in txt), txt[-200:]


def t_compat_names():
    assert vs.compat_name(0) == 'Retail'
    assert vs.compat_name(1) == 'Ares'
    assert vs.compat_text(0).startswith('原版规则')
    assert vs.compat_name(999).startswith('未知')


def t_probe_non_vera_is_none():
    # 任意非 VERA 文件 → None（不抛异常），列表扫描才不会被一堆报错打断
    tmp = os.path.join(_HERE, '_selftest_vera_tmp.bin')
    try:
        with open(tmp, 'wb') as f:
            f.write(b'RIFFxxxx' + b'\x00' * 100)
        assert vs.probe(tmp) is None
        assert vs.is_vera(tmp) is False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------- 真实样本（可选） ----------------
REAL = [
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\SOV01UMD.sav',
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\ALL01UMD.sav',
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\save_Quick_tick2827_1796283507.bin',
]


def t_real_files():
    here = [p for p in REAL if os.path.exists(p)]
    if not here:
        raise SkipTest('三个 VERA20K 样本都不在')
    for p in here:
        env = vs.probe(p)
        assert env is not None, p
        assert env['envelope_version'] == 2, (p, env['envelope_version'])
        assert env['layout'] & 0x80000000, 'layout 最高位应为 1：%s' % hex(env['layout'])
        assert 0 < env['header_len'] < 4096, (p, env['header_len'])
        assert env['body_len'] == os.path.getsize(p) - env['header_len'], p
        assert env['description'], p
        assert env['map_name'].upper().endswith('.MAP'), (p, env['map_name'])


def t_savedoc_integration():
    here = [p for p in REAL if os.path.exists(p)]
    if not here:
        raise SkipTest('三个 VERA20K 样本都不在')
    from editor_core import SaveDoc
    d = SaveDoc(here[0])
    assert d.is_vera is True
    assert d.records == []
    assert d.info.get('layout', '').startswith('0x')
    assert d.info.get('地图'), d.info
    # 写盘必须被挡住：本工具没解析正文，放过去就是写一份打不开的空壳
    tmp = os.path.join(_HERE, '_selftest_vera_should_not_exist.SAV')
    try:
        try:
            d.save(tmp)
        except RuntimeError as e:
            assert 'VERA20K' in str(e), str(e)
        else:
            raise AssertionError('VERA20K 档居然被允许写盘了')
        assert not os.path.exists(tmp), '写盘被拒了但目标文件还是建出来了'
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def t_westwood_regression():
    cands = []
    bk = os.path.join(_HERE, '_备份存档')
    if os.path.isdir(bk):
        cands = [os.path.join(bk, n) for n in sorted(os.listdir(bk))[:3]]
    cands = [p for p in cands if os.path.isfile(p)]
    if not cands:
        raise SkipTest('没有可用的西木存档样本')
    from editor_core import SaveDoc
    d = SaveDoc(cands[0])
    assert d.is_vera is False, '西木档被误判成 VERA20K'
    assert d.records, '西木档解析不出记录（回归失败）'


def t_schema_fingerprint():
    """类型表指纹公式：sha256(文本)[0:4] LE | 0x80000000。"""
    import vera_schema as vsc
    # 固定输入 → 固定指纹（公式本身回归，不依赖任何外部文件）
    text = b'GameSnapshot\nFoo struct{a:u32}\n'
    fp = vsc.fingerprint(text)
    import hashlib
    import struct as _s
    want = _s.unpack('<I', hashlib.sha256(text).digest()[:4])[0] | 0x80000000
    assert fp == want, (hex(fp), hex(want))
    assert fp & 0x80000000, '最高位必须置 1'
    # 差一个字节就必须变（否则"验真"没意义）
    assert vsc.fingerprint(text + b' ') != fp


def t_schema_registry():
    """已收录的类型表：能列出来，且每个文件的指纹与 load() 算的一致。"""
    import vera_schema as vsc
    txt = vsc.list_text()
    assert '类型表' in txt
    files = vsc.schema_files()
    for p in files[:3]:
        fp, text = vsc.load(p)
        assert vsc.fingerprint(text.encode('utf-8')) == fp, p
        assert text.strip(), p


def t_schema_official_v044():
    """官方 v0.4.4 的类型表（若已收录）指纹必须是 0xD7451610。

    这是"编译出来的类型表 + 公式"的端到端回归：0xD7451610 是 2026-12-04
    用 v0.4.4 源码编 `snapshot-layout --describe` 得到、并与二进制自报值核对过的。
    """
    import vera_schema as vsc
    hit = vsc.find(0xD7451610)
    if not hit:
        raise SkipTest('本机没收录官方 v0.4.4 类型表（可选样本）')
    p, text = hit
    assert vsc.fingerprint(text.encode('utf-8')) == 0xD7451610, p


def t_schema_pack():
    """那个「空气墙修复」本地包（0xB3B99F82）的类型表：收录了就必须能读它的档。

    这条是端到端：源码 `_vera_pr/YuriPlanet-vera20k-1efc8ff` 编 `snapshot-layout
    --describe` ⇒ 文本的 sha256 前 4 字节 = 保存文件里的 layout ⇒ 才能解析正文。
    """
    import vera_schema as vsc
    hit = vsc.find(0xB3B99F82)
    if not hit:
        raise SkipTest('本机没收录这个包的类型表（可选样本）')
    p, text = hit
    assert vsc.fingerprint(text.encode('utf-8')) == 0xB3B99F82, p
    here = [q for q in REAL if os.path.exists(q)]
    if not here:
        raise SkipTest('样本存档不在')
    from editor_core import SaveDoc
    d = SaveDoc(here[0])
    assert d.vera['layout'] == 0xB3B99F82, hex(d.vera['layout'])
    assert '已找到' in vs._schema_status(0xB3B99F82), vs._schema_status(0xB3B99F82)


# ---------------- 类型表 / 走查（有类型表才跑） ----------------
def _schema_for(layout):
    import vera_schema
    import vera_layout
    hit = vera_schema.find(layout)
    if not hit:
        return None
    return vera_layout.Schema(hit[1])


def _schema_for_save(path):
    """按**这份档自己的 layout** 取类型表。

    ★以前这里硬编码 0xD7451610（官方 0.4.4），玩家把引擎升到 0.4.7 后重新存了一份
      ALL01UMD，layout 变成 0x9F613D16 —— 拿旧表去走就对不上了。
      走查类断言本来就该"用什么表走什么档"，所以这里现查。
    """
    import vera_snapshot
    try:
        env = vera_snapshot.probe(path)
    except Exception:                                     # noqa: BLE001
        return None
    if not env:
        return None
    return _schema_for(env['layout'])


def t_layout_parse():
    """两份已收录的类型表都要能解析，且根类型/字段对得上。"""
    import vera_layout
    try:
        import vera_schema
    except Exception:
        raise SkipTest('vera_schema 不可用')
    if not vera_schema.schema_files():
        raise SkipTest('本机没收录任何类型表')
    for layout in (0xD7451610, 0xB3B99F82):
        s = _schema_for(layout)
        if s is None:
            continue
        assert s.root == 'GameSnapshot', s.root
        assert 'sim' in [f for f, _t in s.structs['GameSnapshot'][1]], '根缺 sim'
        assert 'Simulation' in s.structs, '缺 Simulation'
        assert len(s.enums) > 50, len(s.enums)
        # 信封字段顺序必须与 vera_snapshot 的解码一致
        names = [f for f, _t in s.structs['GameSnapshot'][1]][:9]
        assert names == ['product_magic', 'envelope_version', 'layout', 'description',
                         'map_hash', 'rules_hash', 'tick', 'save_timestamp', 'map_name'], names
        # 语法覆盖：newtype（InternedId）/ 枚举 / 元组 都解析出来了
        assert s.structs['InternedId'][0] == 'newtype', s.structs.get('InternedId')
        assert 'RulesCompatibility' in s.enums, '缺枚举 RulesCompatibility'



def _pack_save():
    """→ 一份"有标签挂接"的样本（木乃伊之咒那份 80MB）。"""
    cand = r'F:/YURI/VERA20K/saves/SOV01UMD.sav'
    return cand if os.path.exists(cand) else None


def _free_spot(sess, rel=((0, 0),), lo=30, hi=140):
    """找一个"空 + 图内"的落点。★必须过 `check_placement`：等距菱形外的格子
    虽然空，但 FA2 会报「无效坐标」、游戏也进不去（玩家实测踩过 20,20）。"""
    import vera_occupancy as oc
    occ, _n = oc.occupancy(sess)
    rawg, _r = oc.raw(sess)
    bd = oc.placement_bounds(sess)
    for y in range(lo, hi):
        for x in range(lo, hi):
            if any((x + dx, y + dy) in occ or (x + dx, y + dy) in rawg
                   for dx, dy in rel):
                continue
            if oc.iso_to_cell(x, y, bd['W']) is None:
                continue                        # 锚点必须是整数格（FA2 才认）
            if not oc.cell_ok(bd, [(x + dx, y + dy) for dx, dy in rel], anchor=(x, y)):
                continue
            try:
                oc.check_terrain(sess, [(x + dx, y + dy) for dx, dy in rel])
            except Exception:                          # noqa: BLE001
                continue
            return (x, y)
    return None

def _air_save():
    """带飞行单位的样本（玩家 2026-12-05 那份）；不在就跳过相关用例。"""
    d = os.path.join('F:', os.sep, 'YURI', 'VERA20K', 'saves')
    if not os.path.isdir(d):
        return None
    # ★按修改时间取最新的那份 —— 目录里还留着更早的 tick163（那次没有飞行单位）
    #   ★但玩家换引擎版本后，最新的那份可能是**还没收录类型表**的新 layout
    #     （2026-12-08 就冒出 0xECEBF24E），所以按时间往下找第一份有表的。
    import vera_schema
    import vera_snapshot
    cands = [os.path.join(d, n) for n in os.listdir(d)
             if n.startswith('save_') and n.endswith('.bin')]
    cands.sort(key=os.path.getmtime, reverse=True)
    for p in cands[:12]:
        try:
            env = vera_snapshot.probe(p)
        except Exception:                                 # noqa: BLE001
            continue
        if env and vera_schema.find(env['layout']):
            return p
    return None


def _official_save():
    for p in (r'F:\YURI\VERA20K\saves\ALL01UMD.sav',):
        if os.path.exists(p):
            return p
    return None


def t_walk_official_eof():
    """官方存档：整份走完必须**恰好停在最后一个字节**。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    end = w.walk()
    assert end == len(buf), '走查停在 %d / %d' % (end, len(buf))
    assert w.stats.leaves > 100000, w.stats.leaves


def t_walk_wrong_schema_fails():
    """拿包的类型表去走官方档 → 必须报错（证明"走到尾"不是随便就能过）。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for(0xB3B99F82)
    if s is None:
        raise SkipTest('没收录包的类型表')
    buf = open(p, 'rb').read()
    try:
        vera_walk.Walker(s, buf).walk()
    except vera_walk.Desync:
        return
    raise AssertionError('用错类型表居然也走到了尾 —— 校验无效')


def t_read_header_tick():
    """信封里的 tick 与正文 session.tick 必须是同一个数（引擎载入时会比对）。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    assert w.read_int(['tick']) == 0, w.read_int(['tick'])
    assert w.read_str(['map_name']) == 'ALL01UMD.MAP'
    assert w.read_int(['envelope_version']) == 2


def t_patch_roundtrip():
    """改一个 i32 → 长度不变、重走仍然恰好到尾、值读得回来。"""
    import tempfile
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    path = ['sim', 'houses', 'states', 0, 'economy', 'credits']
    old, off, end, t = w.read_any(path)
    assert t.a == 'i32' and end - off == 4, (t, end - off)
    patched = bytearray(buf)
    patched[off:end] = (123456).to_bytes(4, 'little', signed=True)
    w2 = vera_walk.Walker(s, bytes(patched))
    assert w2.walk() == len(patched), '改完走不到尾'
    assert w2.read_any(path)[0] == 123456
    assert len(patched) == len(buf), '改值不该改变长度'
    diff = sum(1 for i in range(off, end) if patched[i] != buf[i])
    assert 0 < diff <= 4, '改动字节数异常：%d' % diff


def t_money_triple():
    """钱包 / 基准 / 已花 三个字段互洽：改完只剩这几处字节变化，score 不动。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    base = ['sim', 'houses', 'states', 0, 'economy']
    before = {}
    for f in ('credits', 'scenario_credits', 'spent_credits', 'score'):
        before[f] = w.read_any(base + [f])[:1]
    patched = bytearray(buf)
    touched = []
    for f, val in (('credits', 3000000), ('scenario_credits', 3000000), ('spent_credits', 0)):
        _old, a, b, t = w.read_any(base + [f])
        assert t.a == 'i32', (f, t)
        patched[a:b] = val.to_bytes(4, 'little', signed=True)
        touched.append((a, b))
    w2 = vera_walk.Walker(s, bytes(patched))
    assert w2.walk() == len(patched), '改完走不到尾'
    assert w2.read_any(base + ['credits'])[0] == 3000000
    assert w2.read_any(base + ['scenario_credits'])[0] == 3000000
    assert w2.read_any(base + ['spent_credits'])[0] == 0
    assert w2.read_any(base + ['score'])[0] == before['score'][0], 'score 不该被动到'
    # 只允许改这三段
    diff = [i for i in range(len(buf)) if buf[i] != patched[i]]
    for i in diff:
        assert any(a <= i < b for a, b in touched), '改到了范围外的字节 0x%X' % i


def t_edit_houses():
    """vera_edit 的读改链路：12 个阵营 → 改一个 → 只动那几处 → 走查到位。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    items = vera_edit.houses(sess)
    assert len(items) >= 8, len(items)
    assert all('credits_off' in it for it in items)
    target = vera_edit.find_house(items, 'Americans')
    assert target is not None, '没找到 Americans'
    old = target['credits']
    buf, changes = vera_edit.patch_money(sess, target, old + 1000)
    assert target['credits'] == old + 1000, '缓存值没跟着更新'
    assert all(c[0] != 'score' for c in changes)
    end = vera_edit.verify(sess.schema, buf)
    assert end == len(buf), (end, len(buf))
    items2 = vera_edit.houses(sess)
    assert vera_edit.find_house(items2, 'Americans')['credits'] == old + 1000


def t_read_objects():
    """对象表：类型名/阵营名都来自存档里的 interner，位置与血量读得出来。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, cats = vera_read.objects(sess)
    assert len(objs) > 10, len(objs)
    assert set(cats) <= {'Unit', 'Infantry', 'Structure', 'Aircraft'}, cats
    assert sum(cats.values()) == len(objs)
    for o in objs[:20]:
        assert o['type'] and not o['type'].startswith('#'), o
        assert o['owner'] and not o['owner'].startswith('#'), o
        assert 0 <= o['rx'] < 512 and 0 <= o['ry'] < 512, o
        assert o['health'] > 0, o


def t_read_triggers():
    """触发表：有定义就必须有 id；事件/动作的编号能翻成名字。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    for t in trs:
        assert t['id'], t
        assert isinstance(t['events'], list) and isinstance(t['actions'], list)
        assert isinstance(t['enabled'], bool)


def t_edit_trigger_toggle():
    """启用/禁用一条触发：定义期与运行期两个位都要变，且整份仍走到尾。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    if not trs:
        raise SkipTest('这份档没有触发')
    t = trs[0]
    before = t['enabled']
    vera_edit.set_trigger_enabled(sess, t, not before)
    t2 = vera_read.triggers(sess)[0]
    assert t2['def_enabled'] is (not before), t2['def_enabled']
    assert t2['enabled'] is (not before), t2['enabled']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_edit_object():
    """对象血量与所属方：改完回读一致，长度不变，整份仍走到尾。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    assert objs, '没有对象'
    o = objs[0]
    old_hp, old_owner = o['health'], o['owner']
    houses = vera_edit.houses(sess)
    other = next((h for h in houses if h['name'] != old_owner), None)
    if other is None:
        raise SkipTest('只有一个阵营，改不了所属')
    n = len(sess.buf)
    vera_edit.set_object_health(sess, o, old_hp + 1)
    vera_edit.set_object_owner(sess, o, other['name_id'])
    assert len(sess.buf) == n, '长度不该变'
    o2 = vera_read.objects(sess)[0][0]
    assert o2['health'] == old_hp + 1, o2['health']
    assert o2['owner'] == other['name'], o2['owner']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_splice_string():
    """改字符串（变长）：长度跟着变、走查仍到最后、回读一致。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    old = sess.walker.read_str(['description'])
    n0 = len(sess.buf)
    vera_edit.set_description(sess, '[测试-更长一点的存档名]')
    assert len(sess.buf) != n0, '长度该变'
    assert sess.walker.read_str(['description']) == '[测试-更长一点的存档名]'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    vera_edit.set_description(sess, old)
    assert len(sess.buf) == n0, '改回原长度时字节数应复原'
    assert sess.walker.read_str(['description']) == old


def t_splice_seq():
    """seq 末尾插一条再删掉：计数复原、旧元素不变、整份仍到尾。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    n0 = len(sess.buf)
    cnt0 = sess.walker.locate(['sim', 'interner'])['count']
    first = sess.walker.read_str(['sim', 'interner', 0])
    raw = b'\x03' + b'\x00' * 7 + b'abc'          # u64 长度 3 + "abc"
    vera_edit.insert_element(sess, ['sim', 'interner'], cnt0, raw)
    assert sess.walker.locate(['sim', 'interner'])['count'] == cnt0 + 1
    assert sess.walker.read_str(['sim', 'interner', cnt0]) == 'abc'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    vera_edit.remove_element(sess, ['sim', 'interner'], cnt0)
    assert sess.walker.locate(['sim', 'interner'])['count'] == cnt0
    assert len(sess.buf) == n0, '删回去应复原字节数'
    assert sess.walker.read_str(['sim', 'interner', 0]) == first, '旧 id 不该移位'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_batch():
    """批量改所属/血量：整批改完只重走一次校验，读回来数量对得上。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    houses = vera_edit.houses(sess)
    if len(houses) < 2:
        raise SkipTest('阵营太少')
    ref = objs[0]
    group = vera_edit.same_type(objs, ref)
    target = next(h for h in houses if h['name'] != ref['owner'])
    vera_edit.batch_owner(sess, group, target['name_id'], target['name'])
    vera_edit.batch_health(sess, group, 4321)
    got, _c2 = vera_read.objects(sess)
    same = [o for o in got if o['type'] == ref['type']]
    assert len(same) == len(group), (len(same), len(group))
    assert all(o['owner'] == target['name'] and o['health'] == 4321 for o in same)
    assert len(sess.buf) == os.path.getsize(p), '批量改不该改变长度'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_edit_trigger_parts():
    """改事件参数与动作参数（动作参数是变长 seq<str>）。

    ★回归点：以前把"祖先计数"也一起 ±1，导致在 params 里插入/删除后
      `trigger_types` 的条数被改成 0 —— 整条触发凭空消失。这里专门断言触发条数不变。
    """
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    if not trs or not trs[0]['actions']:
        raise SkipTest('这份档没有带动作的触发')
    n_trig = len(trs)
    t = trs[0]
    ev0 = t['events'][0] if t['events'] else None
    if ev0 is not None:
        # ★先把期望值取出来：set_event 会就地更新同一个 dict，事后 ev0['value'] 已经变了
        want = ev0['value'] + 1
        vera_edit.set_event(sess, t, 0, value=want)
        ev = vera_read.triggers(sess)[0]['events'][0]
        assert ev['value'] == want, ev
    old_params = list(t['actions'][0]['params'])
    vera_edit.set_action(sess, t, 0, params=['1', '2', '3'])
    after = vera_read.triggers(sess)
    assert len(after) == n_trig, '触发条数变了：%d → %d（祖先计数被误改）' % (n_trig, len(after))
    assert after[0]['actions'][0]['params'] == ['1', '2', '3'], after[0]['actions'][0]['params']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 参数改回原样，字节数应当复原
    n_now = len(sess.buf)
    vera_edit.set_action(sess, after[0], 0, params=old_params)
    assert after[0]['actions'][0]['params'] == old_params
    assert len(sess.buf) != n_now, '改回原参数应该改变字节数'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_occupancy_check():
    """占用格体检：真实档必须 0 处不一致（位掩码与占位列表自洽）。"""
    import vera_edit
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    prob, st = oc.check(sess)
    assert st['objects'] > 0, st
    assert not prob, '体检发现 %d 处不一致：%s' % (len(prob), prob[:3])


def t_move_unit():
    """挪一个 1×1 载具：占位/位掩码/坐标三处同步，体检仍自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    unit = next((o for o in objs if o['cat'] == 'Unit'), None)
    if unit is None:
        raise SkipTest('没有载具')
    occ, _n = oc.occupancy(sess)
    free = None
    for rx, ry in ((unit['rx'] + 5, unit['ry'] + 5), (10, 10), (120, 120), (200, 200)):
        if (rx, ry) not in occ:
            free = (rx, ry)
            break
    if free is None:
        raise SkipTest('找不到空格')
    n0 = len(sess.buf)
    oc.move_unit(sess, unit, free[0], free[1])
    assert (unit['rx'], unit['ry']) == free, unit
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert len(sess.buf) != n0, '占位表变了，字节数该变'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 目标格现在必须登记了这个对象
    occ2, _n2 = oc.occupancy(sess)
    assert any(eid == unit['id'] for eid, _l in occ2.get(free, [])), occ2.get(free)


def t_clone_unit():
    """克隆 1×1 载具：对象数 +1、新格登记、体检自洽、克隆出来还能再挪。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    unit = next((o for o in objs if o['cat'] == 'Unit'), None)
    if unit is None:
        raise SkipTest('没有载具')
    occ, _n = oc.occupancy(sess)
    free = next(((x, y) for x, y in ((106, 115), (10, 10), (200, 200), (120, 120))
                 if (x, y) not in occ), None)
    if free is None:
        raise SkipTest('找不到空格')
    new_id = oc.clone_unit(sess, unit, free[0], free[1])
    objs2, _c2 = vera_read.objects(sess)
    assert len(objs2) == len(objs) + 1, (len(objs), len(objs2))
    clone = next((o for o in objs2 if o['id'] == new_id), None)
    assert clone is not None, '没找到克隆出来的实体'
    assert (clone['rx'], clone['ry']) == free, clone
    assert clone['type'] == unit['type'] and clone['owner'] == unit['owner']
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 克隆出来的应当和普通对象一样能挪
    occ2, _n2 = oc.occupancy(sess)
    near = next(((x, y) for x, y in ((free[0] + 2, free[1] + 1), (free[0] + 1, free[1]))
                 if (x, y) not in occ2), None)
    if near:
        oc.move_unit(sess, clone, near[0], near[1])
        prob2, _s2 = oc.check(sess)
        assert not prob2, prob2[:3]


def t_move_building():
    """整座建筑挪位：地基整体平移、0x80 跟着走、体检自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    b = next((o for o in objs if o['cat'] == 'Structure'), None)
    if b is None:
        raise SkipTest('没有建筑')
    cells = oc._cells_of(sess, b['id'])
    rel = [(c[0] - b['rx'], c[1] - b['ry']) for c, _l in cells]
    spot = _free_spot(sess, rel)
    if spot is None:
        raise SkipTest('找不到整块空地')
    old = (b['rx'], b['ry'])
    anims = [aid for (bid, _sl), aid in oc.building_anim_refs(sess).items()
             if bid == b['id']]
    before = {a: oc.anim_world_coord(sess, a)[:2] for a in anims}
    oc.move_object(sess, b, spot[0], spot[1])
    assert (b['rx'], b['ry']) == spot and old != spot
    # ★动画是独立对象、坐标绝对：必须跟着一起搬，否则旧位置还在转
    for a in anims:
        now = oc.anim_world_coord(sess, a)[:2]
        assert now[0] - before[a][0] == (spot[0] - old[0]) * 256, (a, now, before[a])
        assert now[1] - before[a][1] == (spot[1] - old[1]) * 256, (a, now, before[a])
    assert len(oc._cells_of(sess, b['id'])) == len(cells), '地基格数变了'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_building():
    """克隆建筑：按模板地基占多格、每格置 0x80、体检自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    b = next((o for o in objs if o['cat'] == 'Structure'), None)
    if b is None:
        raise SkipTest('没有建筑')
    cells = oc._cells_of(sess, b['id'])
    rel = [(c[0] - b['rx'], c[1] - b['ry']) for c, _l in cells]
    spot = _free_spot(sess, rel)
    if spot is None:
        raise SkipTest('找不到能放整块地基的空地')
    new_id = oc.clone_object(sess, b, spot[0], spot[1])
    got, _c2 = vera_read.objects(sess)
    assert len(got) == len(objs) + 1, (len(objs), len(got))
    clone = next(o for o in got if o['id'] == new_id)
    assert clone['cat'] == 'Structure' and clone['type'] == b['type'], clone
    assert len(oc._cells_of(sess, new_id)) == len(cells), '地基格数对不上'
    # ★动画必须**复制**出来，不能共用：引擎"一个动画只能属于一座建筑"，
    #   照抄引用会直接拒载（实测日志：animation 154 belongs to both ...）。
    #   现在做法：每个槽克隆一份动画（新 id / owner 指新建筑 / 坐标按建筑位移平移）。
    src_refs = {k[1]: v for k, v in oc.building_anim_refs(sess).items() if k[0] == b['id']}
    new_refs = {k[1]: v for k, v in oc.building_anim_refs(sess).items() if k[0] == new_id}
    assert set(new_refs) == set(src_refs), '克隆体的槽位数量/编号不一致'
    for slot, aid in new_refs.items():
        assert aid != src_refs[slot], '槽 %d 还在用原建筑的动画 %d' % (slot, aid)
        sx, sy, _a, _b = oc.anim_world_coord(sess, aid)
        ox, oy, _c, _d = oc.anim_world_coord(sess, src_refs[slot])
        assert sx - ox == (spot[0] - b['rx']) * 256, '动画 X 没按建筑位移平移'
        assert sy - oy == (spot[1] - b['ry']) * 256, '动画 Y 没按建筑位移平移'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_infantry():
    """克隆步兵：位面里写子格掩码 + 业主，不占 0x20。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    inf = next((o for o in objs if o['cat'] == 'Infantry'), None)
    if inf is None:
        raise SkipTest('这份档没有步兵')
    spot = _free_spot(sess, ((0, 0),))
    if spot is None:
        raise SkipTest('找不到干净格子')
    new_id = oc.clone_object(sess, inf, spot[0], spot[1])
    got, _c2 = vera_read.objects(sess)
    clone = next(o for o in got if o['id'] == new_id)
    assert clone['cat'] == 'Infantry' and (clone['rx'], clone['ry']) == spot, clone
    raw2, _r2 = oc.raw(sess)
    cell = raw2.get(spot)
    assert cell is not None, '没写原始位记录'
    plane = cell['ground'] if cell['ground'] else cell['deck']
    assert plane & 0x0F, '没写步兵子格掩码'
    assert not (plane & 0xE0), '步兵不该占类别位'
    assert (cell['ground_owner'] if cell['ground'] else cell['deck_owner']) is not None, '没写业主'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]


def t_delete_object():
    """删对象：实体/占位/logic/display 都不再引用它，体检仍自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    victim = next((o for o in objs if o['cat'] == 'Unit'), None)
    if victim is None:
        raise SkipTest('没有可删的载具')
    eid = victim['id']
    oc.delete_object(sess, victim)
    after, _c2 = vera_read.objects(sess)
    assert len(after) == len(objs) - 1, (len(objs), len(after))
    assert all(o['id'] != eid for o in after)
    assert eid not in oc._seq_values(sess, ['sim', 'substrate', 'logic']), 'logic 还留着它'
    assert eid not in oc._seq_values(sess, ['sim', 'substrate', 'display', 2]), 'display 还留着它'
    occ, _n = oc.occupancy(sess)
    assert not any(eid == i for items in occ.values() for i, _l in items), '占位格还留着它'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_trigger():
    """复刻触发：五处账（定义/状态/顺序/挂接/主触发）+ 默认禁用 + 事件动作原样。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    ids = vt.trigger_ids(sess)
    if not ids:
        raise SkipTest('这份档没有触发')
    src_idx, src_id = ids[0]
    src = vera_read.triggers(sess)[src_idx]
    n_before = len(vera_read.triggers(sess))
    idx, nid = vt.clone_trigger(sess, src_id)
    trs = vera_read.triggers(sess)
    assert len(trs) == n_before + 1, (n_before, len(trs))
    new = trs[idx]
    assert new['id'] == nid and new['enabled'] is False, new
    assert len(new['events']) == len(src['events']), '事件没复制全'
    assert len(new['actions']) == len(src['actions']), '动作没复制全'
    # 状态表与定义表必须仍然按下标对齐
    n_def = sess.walker.locate(['sim', 'trigger_runtime', 'definitions',
                                'trigger_types'])['count']
    n_live = sess.walker.locate(['sim', 'trigger_runtime', 'triggers'])['count']
    assert n_def == n_live == len(trs), (n_def, n_live, len(trs))
    # 挂接：原标签现在挂着两条（★走 scan：注册表/挂接里放的是 **Live** 下标，
    #   不是定义下标 —— 2026-12-05 定案，别再拿定义下标去比）
    sc = vt.scan(sess)
    def _types(lv):
        return [sc['live_triggers'][x]['type_index'] for x in lv['triggers']]
    hooked = [lv for lv in sc['tags'] if lv and idx in _types(lv)]
    assert hooked, '新触发没挂到任何标签'
    # ★★回归：光挂进标签列表还不够，必须接进 `linked` 链，否则引擎拒载
    #   （Tag 0 has a Trigger outside its retained linked-type order）
    bad = vt.validate(sess)
    assert not bad, bad
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_edit_parts():
    """事件的增删、动作的增删（都是变长拼接）。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    t = vera_read.triggers(sess)[0]
    n_ev, n_ac = len(t['events']), len(t['actions'])
    vt.add_event(sess, t, 9, 123)
    t = vera_read.triggers(sess)[0]
    assert len(t['events']) == n_ev + 1 and t['events'][-1]['kind'] == 9
    assert t['events'][-1]['value'] == 123
    # ★2026-12-05：add_action 现在会把参数补齐成**7 槽**（存档里 685/685 都是这个形状），
    #   并把第 7 槽写成路径点字母 ⇒ 断言改成看槽位语义，不再逐字比 params。
    vt.add_action(sess, t, 53, ['2', '01000004'], 7)
    t = vera_read.triggers(sess)[0]
    assert len(t['actions']) == n_ac + 1
    _a = t['actions'][-1]
    assert _a['kind'] == 53, _a
    assert len(_a['params']) == 7, '参数没补齐成 7 槽：%r' % (_a['params'],)
    assert _a['params'][0] == '2' and _a['params'][1] == '01000004', _a['params']
    assert _a['params'][6] == 'H', '路径点字母没写（7 → H）：%r' % (_a['params'][6],)
    assert _a['waypoint'] == 7, _a['waypoint']
    vt.remove_event(sess, t, n_ev)
    vt.remove_action(sess, t, n_ac)
    t = vera_read.triggers(sess)[0]
    assert len(t['events']) == n_ev and len(t['actions']) == n_ac
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_delete():
    """删除触发：下标移位后 linked / 标签 / 顺序 全部要对。

    ★不假设样本里有几条触发（玩家的档会变）：只断言"相对关系"。
    """
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    before = [t['id'] for t in vera_read.triggers(sess)]
    if not before:
        raise SkipTest('这份档没有触发')
    n0 = len(before)
    src = before[0]
    _idx, nid = vt.clone_trigger(sess, src)
    assert len(vera_read.triggers(sess)) == n0 + 1
    vt.delete_trigger(sess, 0)                     # 删链头（原触发）
    ids = [t['id'] for t in vera_read.triggers(sess)]
    assert len(ids) == n0, (n0, len(ids))
    assert src not in ids, '被删的还在'
    assert nid in ids, '复刻的那条被连累了'
    assert not vt.validate(sess), vt.validate(sess)
    # 一路删空
    while vera_read.triggers(sess):
        vt.delete_trigger(sess, 0)
        assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_rename():
    """改触发 ID / 所属方：都是变长字符串，改完链与语义仍自洽。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    ids = vt.trigger_ids(sess)
    if not ids:
        raise SkipTest('没有触发')
    t = vera_read.triggers(sess)[ids[0][0]]
    old_id, old_owner = t['id'], t['owner']
    vt.set_trigger_id(sess, t, 'ZZTEST')
    assert vera_read.triggers(sess)[ids[0][0]]['id'] == 'ZZTEST'
    vt.set_trigger_owner(sess, t, 'Russians')
    assert vera_read.triggers(sess)[ids[0][0]]['owner'] == 'Russians'
    vt.set_trigger_owner(sess, t, None)
    assert vera_read.triggers(sess)[ids[0][0]]['owner'] is None
    vt.set_trigger_owner(sess, t, old_owner)
    vt.set_trigger_id(sess, t, old_id)
    assert vera_read.triggers(sess)[ids[0][0]]['id'] == old_id
    assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_vars():
    """全局/局部变量（BTreeSet<u32> 已置位编号）的增删改 + 范围/去重校验（P2-1）。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    g0 = vt.variables(sess, 'globals')
    l0 = vt.variables(sess, 'locals')
    g_new = next((i for i in range(50) if i not in g0), None)
    l_new = next((i for i in range(100) if i not in l0), None)
    if g_new is None or l_new is None:
        raise SkipTest('样本里集合已满')
    vt.add_variable(sess, 'globals', g_new)
    vt.add_variable(sess, 'locals', l_new)
    assert vt.variables(sess, 'globals') == sorted(g0 + [g_new]), vt.variables(sess, 'globals')
    assert vt.variables(sess, 'locals') == sorted(l0 + [l_new])
    # 范围 / 去重校验：越界编号与重复编号必须拒绝
    for bad in (50, -1):
        try:
            vt.add_variable(sess, 'globals', bad)
            raise AssertionError('越界编号 %d 应被拒绝' % bad)
        except ValueError:
            pass
    try:
        vt.add_variable(sess, 'globals', g_new)
        raise AssertionError('重复编号应被拒绝')
    except ValueError:
        pass
    # 改编号：换成另一个未占用的合法编号；撞已有编号要被拒
    g_idx = vt.variables(sess, 'globals').index(g_new)
    other = next(i for i in range(50) if i not in vt.variables(sess, 'globals'))
    vt.set_variable(sess, 'globals', g_idx, other)
    assert vt.variables(sess, 'globals') == sorted(g0 + [other])
    if g0:
        try:
            vt.set_variable(sess, 'globals', g_idx, g0[0])
            raise AssertionError('撞已有编号应被拒绝')
        except ValueError:
            pass
    vt.remove_variable(sess, 'globals', vt.variables(sess, 'globals').index(other))
    vt.remove_variable(sess, 'locals', vt.variables(sess, 'locals').index(l_new))
    assert vt.variables(sess, 'globals') == sorted(g0)
    assert vt.variables(sess, 'locals') == sorted(l0)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_tag_edit():
    """标签改名 / 改 repeat（主触发不动，避免牵动 linked 链）。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    rows = vt.tag_ids(sess)
    if not rows:
        raise SkipTest('没有标签')
    idx, tid, name, rep, main = rows[0]
    new_name = '测试标签名字'
    vt.set_tag_name(sess, idx, new_name)
    got = vt.tag_ids(sess)[0]
    assert got[2] == new_name, got
    assert got[4] == main, '改名字不该动主触发'
    vt.set_tag_repeat(sess, idx, 7)
    assert vt.tag_ids(sess)[0][3] == 7
    vt.set_tag_repeat(sess, idx, rep)
    vt.set_tag_name(sess, idx, name)
    assert vt.tag_ids(sess)[0][2] == name and vt.tag_ids(sess)[0][3] == rep
    assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_aircraft():
    """飞行单位：离地判定、空中挪位、克隆、删除（`air_slots` 是每格一个 AltObject）。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _air_save()
    if not p:
        raise SkipTest('没有带飞行单位的样本')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, cats = vera_read.objects(sess)
    air = [o for o in objs if o['cat'] == 'Aircraft']
    hover = [o for o in objs if o.get('airborne')]
    if not air or not hover:
        raise SkipTest('这份样本里没有飞机或离地单位')
    prob, st = oc.check(sess)
    assert not prob, prob[:3]

    # ① 离地判定：air_spatial_bucket 有值
    assert all(o['airborne'] for o in hover)

    # ② 空中挪位：只改坐标与跟踪格，不加占位登记
    h = hover[0]
    cells0 = len(oc._cells_of(sess, h['id']))
    oc.move_object(sess, h, h['rx'] + 1, h['ry'] + 1)
    assert len(oc._cells_of(sess, h['id'])) == cells0, '空中单位不该被塞进占位列表'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]

    # ③ 克隆一架落地的飞机（在占位列表里、带 0x40）
    plane = air[0]
    spot = _free_spot(sess, ((0, 0),))
    assert spot, '找不到空格'
    nid = oc.clone_object(sess, plane, spot[0], spot[1])
    clone = next(o for o in vera_read.objects(sess)[0] if o['id'] == nid)
    assert clone['cat'] == 'Aircraft' and (clone['rx'], clone['ry']) == spot
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]

    # ④ 删除一个带空中槽位的单位 → 槽位必须跟着消失
    holder = next((o for o in vera_read.objects(sess)[0]
                   if oc.air(sess)[0].get((o['rx'], o['ry'])) == o['id']), None)
    if holder is not None:
        hid = holder['id']
        oc.delete_object(sess, holder)
        assert hid not in set(oc.air(sess)[0].values()), '槽位没清掉'
        # ★离地单位在 display[4]，普通单位在 [2]：删除必须把**五个层**都清
        import struct as _st
        w = sess.walker
        for L in range(5):
            info = w.locate(['sim', 'substrate', 'display', L])
            n = _st.unpack_from('<Q', sess.buf, info['start'])[0]
            o = info['start'] + 8
            ids = [_st.unpack_from('<Q', sess.buf, o + 8 * k)[0] for k in range(n)]
            assert hid not in ids, '对象 %d 还留在显示层 [%d]' % (hid, L)
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_tag_delete():
    """删标签**不删触发**：按原版做法把下级触发挂到主触发的链上，再删它的标签。

    知识库 `c14-触发系统运行机制` §基本结构/坑3：
      链是 `pTag->FirstTrigger->NextTrigger->…`，**整条链共用一个标签**；
      链上只保留最上级那一个标签、其余全删（否则同一触发两个实例互相干扰）。
    """
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    tags0 = vt.tag_ids(sess)
    trig0 = [t[1] for t in vt.trigger_ids(sess)]
    if len(tags0) < 2 or len(trig0) < 2:
        raise SkipTest('样本里标签/触发不够做这个用例')

    # ① 新建标签再删掉：回到原状，触发一条不少
    r = vt.create_tag(sess, name='自检标签')
    assert r['tag_id'] in [t[1] for t in vt.tag_ids(sess)]
    vt.delete_tag(sess, len(tags0))
    assert [t[1] for t in vt.tag_ids(sess)] == [t[1] for t in tags0], '标签没删干净'
    assert [t[1] for t in vt.trigger_ids(sess)] == trig0, '删标签把触发也删了（不该）'
    assert not vt.validate(sess), vt.validate(sess)

    # ② 把第二条触发设为第一条的下级 → 删掉第二条的标签 → 两条触发都还在
    vt.set_trigger_linked(sess, 1, 0)
    assert not vt.validate(sess), vt.validate(sess)
    r = vt.delete_tag(sess, 1)
    ids = [t[1] for t in vt.trigger_ids(sess)]
    assert len(ids) == len(trig0), ('删标签后触发数目不对：%r → %r' % (trig0, ids))
    assert not vt.validate(sess), vt.validate(sess)
    # 剩下的那个标签应当同时挂着两条
    hooked = [t[3] for t in vt.tag_live_triggers(sess) if t[3]]
    assert hooked and len(hooked[0]) == len(trig0), hooked
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


# -*- coding: utf-8 -*-
"""自检：VERA20K 存档的「信封级只读」链路（2026-12-04）

跑法：
    python _selftest_vera_snapshot.py

★样本策略（按项目铁律）：真实存档只当**可选**样本 —— 游戏目录里的 `.sav` 随时会被
  同名默认档顶替（`E:/YURI` 那次教训），样本不在就**跳过**，不算 FAIL。
  结构性断言（乱码/截断/版本不符/非 VERA 档）用合成字节，任何机器上都能跑。
"""
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, 'core'))
sys.path.insert(0, _HERE)

import vera_snapshot as vs            # noqa: E402

OK = []
BAD = []
SKIP = []


class SkipTest(Exception):
    """样本不在就跳过（不是失败）。"""


def check(name, fn):
    try:
        fn()
        OK.append(name)
    except SkipTest as e:
        SKIP.append('%s —— %s' % (name, e))
    except AssertionError as e:
        BAD.append('%s —— %s' % (name, e))
    except Exception as e:
        BAD.append('%s —— 抛了 %s: %s' % (name, type(e).__name__, e))


def skip(name, why):
    SKIP.append('%s —— %s' % (name, why))


# ---------------- 合成样本 ----------------

def make_env(desc='测试档', map_name='TEST.MAP', layout=0xB3B99F82,
             env_ver=2, tick=123, ts=1796283507, compat=0, body=b'\x00' * 32):
    def s(x):
        b = x.encode('utf-8')
        return struct.pack('<Q', len(b)) + b
    head = (vs.MAGIC + struct.pack('<II', env_ver, layout) + s(desc)
            + struct.pack('<QQQQ', 0xFFB0631D8A98F584, 0x3E6FAE00B2C2CDBC, tick, ts)
            + s(map_name) + struct.pack('<I', compat))
    return head + body


def t_synthetic_roundtrip():
    raw = make_env()
    env = vs.envelope(raw)
    assert env['envelope_version'] == 2, env['envelope_version']
    assert env['layout'] == 0xB3B99F82, hex(env['layout'])
    assert env['description'] == '测试档', env['description']
    assert env['map_name'] == 'TEST.MAP', env['map_name']
    assert env['tick'] == 123 and env['save_timestamp'] == 1796283507, env
    assert env['header_len'] == len(raw) - 32, (env['header_len'], len(raw))
    assert env['body_len'] == 32, env['body_len']


def t_bad_magic():
    try:
        vs.envelope(b'NOTVERA\x00' + b'\x00' * 64)
    except vs.VeraFormatError as e:
        assert 'VERA20K' in str(e), str(e)
        return
    raise AssertionError('非 VERA 存档居然解析成功了')


def t_truncated():
    raw = make_env(desc='很长的描述' * 40)
    for cut in (4, 12, 20, len(raw) - 40):
        try:
            vs.envelope(raw[:cut])
        except vs.VeraFormatError:
            continue
        except Exception as e:                 # struct.error / IndexError 都算不合格
            raise AssertionError('截断到 %d 字节时抛了 %s（应统一是 VeraFormatError）'
                                 % (cut, type(e).__name__))
        raise AssertionError('截断到 %d 字节居然解析成功' % cut)


def t_wrong_version():
    try:
        vs.envelope(make_env(env_ver=1))
    except vs.VeraFormatError as e:
        assert '信封版本' in str(e), str(e)
        return
    raise AssertionError('信封版本 1 应被拒绝（字段与 v2 不同，硬解会错位）')


def t_huge_string_rejected():
    raw = bytearray(make_env())
    struct.pack_into('<Q', raw, 16, 10 ** 9)     # description 长度写成 1GB
    try:
        vs.envelope(bytes(raw))
    except vs.VeraFormatError as e:
        assert '长度异常' in str(e), str(e)
        return
    raise AssertionError('离谱的字符串长度应被拒绝')


def t_info_and_report():
    env = vs.envelope(make_env())
    info = vs.info_dict(env)
    for k in ('格式', '任务名', '存档名', '地图', '时间', 'layout', '规则', '大小'):
        assert k in info, k
    assert info['layout'] == '0xB3B99F82', info['layout']
    assert '0xB3B99F82' in vs.layout_note(env['layout'])
    txt = vs.report(env, 'x.sav')
    for k in ('存档名', '地图', '模拟帧号', '地图哈希', '规则哈希'):
        assert k in txt, k
    # 收录了类型表就说"能改什么"，没收录就说"只能看" —— 两种措辞都算过
    assert ('能改' in txt) or ('只能看' in txt), txt[-200:]


def t_compat_names():
    assert vs.compat_name(0) == 'Retail'
    assert vs.compat_name(1) == 'Ares'
    assert vs.compat_text(0).startswith('原版规则')
    assert vs.compat_name(999).startswith('未知')


def t_probe_non_vera_is_none():
    # 任意非 VERA 文件 → None（不抛异常），列表扫描才不会被一堆报错打断
    tmp = os.path.join(_HERE, '_selftest_vera_tmp.bin')
    try:
        with open(tmp, 'wb') as f:
            f.write(b'RIFFxxxx' + b'\x00' * 100)
        assert vs.probe(tmp) is None
        assert vs.is_vera(tmp) is False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------- 真实样本（可选） ----------------
REAL = [
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\SOV01UMD.sav',
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\ALL01UMD.sav',
    r'C:\Users\zhao5\Desktop\VERA20K-20261202\saves\save_Quick_tick2827_1796283507.bin',
]


def t_real_files():
    here = [p for p in REAL if os.path.exists(p)]
    if not here:
        raise SkipTest('三个 VERA20K 样本都不在')
    for p in here:
        env = vs.probe(p)
        assert env is not None, p
        assert env['envelope_version'] == 2, (p, env['envelope_version'])
        assert env['layout'] & 0x80000000, 'layout 最高位应为 1：%s' % hex(env['layout'])
        assert 0 < env['header_len'] < 4096, (p, env['header_len'])
        assert env['body_len'] == os.path.getsize(p) - env['header_len'], p
        assert env['description'], p
        assert env['map_name'].upper().endswith('.MAP'), (p, env['map_name'])


def t_savedoc_integration():
    here = [p for p in REAL if os.path.exists(p)]
    if not here:
        raise SkipTest('三个 VERA20K 样本都不在')
    from editor_core import SaveDoc
    d = SaveDoc(here[0])
    assert d.is_vera is True
    assert d.records == []
    assert d.info.get('layout', '').startswith('0x')
    assert d.info.get('地图'), d.info
    # 写盘必须被挡住：本工具没解析正文，放过去就是写一份打不开的空壳
    tmp = os.path.join(_HERE, '_selftest_vera_should_not_exist.SAV')
    try:
        try:
            d.save(tmp)
        except RuntimeError as e:
            assert 'VERA20K' in str(e), str(e)
        else:
            raise AssertionError('VERA20K 档居然被允许写盘了')
        assert not os.path.exists(tmp), '写盘被拒了但目标文件还是建出来了'
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def t_westwood_regression():
    cands = []
    bk = os.path.join(_HERE, '_备份存档')
    if os.path.isdir(bk):
        cands = [os.path.join(bk, n) for n in sorted(os.listdir(bk))[:3]]
    cands = [p for p in cands if os.path.isfile(p)]
    if not cands:
        raise SkipTest('没有可用的西木存档样本')
    from editor_core import SaveDoc
    d = SaveDoc(cands[0])
    assert d.is_vera is False, '西木档被误判成 VERA20K'
    assert d.records, '西木档解析不出记录（回归失败）'


def t_schema_fingerprint():
    """类型表指纹公式：sha256(文本)[0:4] LE | 0x80000000。"""
    import vera_schema as vsc
    # 固定输入 → 固定指纹（公式本身回归，不依赖任何外部文件）
    text = b'GameSnapshot\nFoo struct{a:u32}\n'
    fp = vsc.fingerprint(text)
    import hashlib
    import struct as _s
    want = _s.unpack('<I', hashlib.sha256(text).digest()[:4])[0] | 0x80000000
    assert fp == want, (hex(fp), hex(want))
    assert fp & 0x80000000, '最高位必须置 1'
    # 差一个字节就必须变（否则"验真"没意义）
    assert vsc.fingerprint(text + b' ') != fp


def t_schema_registry():
    """已收录的类型表：能列出来，且每个文件的指纹与 load() 算的一致。"""
    import vera_schema as vsc
    txt = vsc.list_text()
    assert '类型表' in txt
    files = vsc.schema_files()
    for p in files[:3]:
        fp, text = vsc.load(p)
        assert vsc.fingerprint(text.encode('utf-8')) == fp, p
        assert text.strip(), p


def t_schema_official_v044():
    """官方 v0.4.4 的类型表（若已收录）指纹必须是 0xD7451610。

    这是"编译出来的类型表 + 公式"的端到端回归：0xD7451610 是 2026-12-04
    用 v0.4.4 源码编 `snapshot-layout --describe` 得到、并与二进制自报值核对过的。
    """
    import vera_schema as vsc
    hit = vsc.find(0xD7451610)
    if not hit:
        raise SkipTest('本机没收录官方 v0.4.4 类型表（可选样本）')
    p, text = hit
    assert vsc.fingerprint(text.encode('utf-8')) == 0xD7451610, p


def t_schema_pack():
    """那个「空气墙修复」本地包（0xB3B99F82）的类型表：收录了就必须能读它的档。

    这条是端到端：源码 `_vera_pr/YuriPlanet-vera20k-1efc8ff` 编 `snapshot-layout
    --describe` ⇒ 文本的 sha256 前 4 字节 = 保存文件里的 layout ⇒ 才能解析正文。
    """
    import vera_schema as vsc
    hit = vsc.find(0xB3B99F82)
    if not hit:
        raise SkipTest('本机没收录这个包的类型表（可选样本）')
    p, text = hit
    assert vsc.fingerprint(text.encode('utf-8')) == 0xB3B99F82, p
    here = [q for q in REAL if os.path.exists(q)]
    if not here:
        raise SkipTest('样本存档不在')
    from editor_core import SaveDoc
    d = SaveDoc(here[0])
    assert d.vera['layout'] == 0xB3B99F82, hex(d.vera['layout'])
    assert '已找到' in vs._schema_status(0xB3B99F82), vs._schema_status(0xB3B99F82)


# ---------------- 类型表 / 走查（有类型表才跑） ----------------
def _schema_for(layout):
    import vera_schema
    import vera_layout
    hit = vera_schema.find(layout)
    if not hit:
        return None
    return vera_layout.Schema(hit[1])


def t_layout_parse():
    """两份已收录的类型表都要能解析，且根类型/字段对得上。"""
    import vera_layout
    try:
        import vera_schema
    except Exception:
        raise SkipTest('vera_schema 不可用')
    if not vera_schema.schema_files():
        raise SkipTest('本机没收录任何类型表')
    for layout in (0xD7451610, 0xB3B99F82):
        s = _schema_for(layout)
        if s is None:
            continue
        assert s.root == 'GameSnapshot', s.root
        assert 'sim' in [f for f, _t in s.structs['GameSnapshot'][1]], '根缺 sim'
        assert 'Simulation' in s.structs, '缺 Simulation'
        assert len(s.enums) > 50, len(s.enums)
        # 信封字段顺序必须与 vera_snapshot 的解码一致
        names = [f for f, _t in s.structs['GameSnapshot'][1]][:9]
        assert names == ['product_magic', 'envelope_version', 'layout', 'description',
                         'map_hash', 'rules_hash', 'tick', 'save_timestamp', 'map_name'], names
        # 语法覆盖：newtype（InternedId）/ 枚举 / 元组 都解析出来了
        assert s.structs['InternedId'][0] == 'newtype', s.structs.get('InternedId')
        assert 'RulesCompatibility' in s.enums, '缺枚举 RulesCompatibility'


def _air_save():
    """带飞行单位的样本（玩家 2026-12-05 那份）；不在就跳过相关用例。"""
    d = os.path.join('F:', os.sep, 'YURI', 'VERA20K', 'saves')
    if not os.path.isdir(d):
        return None
    # ★按修改时间取最新的那份 —— 目录里还留着更早的 tick163（那次没有飞行单位）
    #   ★但玩家换引擎版本后，最新的那份可能是**还没收录类型表**的新 layout
    #     （2026-12-08 就冒出 0xECEBF24E），所以按时间往下找第一份有表的。
    import vera_schema
    import vera_snapshot
    cands = [os.path.join(d, n) for n in os.listdir(d)
             if n.startswith('save_') and n.endswith('.bin')]
    cands.sort(key=os.path.getmtime, reverse=True)
    for p in cands[:12]:
        try:
            env = vera_snapshot.probe(p)
        except Exception:                                 # noqa: BLE001
            continue
        if env and vera_schema.find(env['layout']):
            return p
    return None


def _official_save():
    for p in (r'F:\YURI\VERA20K\saves\ALL01UMD.sav',):
        if os.path.exists(p):
            return p
    return None


def t_walk_official_eof():
    """官方存档：整份走完必须**恰好停在最后一个字节**。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    end = w.walk()
    assert end == len(buf), '走查停在 %d / %d' % (end, len(buf))
    assert w.stats.leaves > 100000, w.stats.leaves


def t_walk_wrong_schema_fails():
    """拿包的类型表去走官方档 → 必须报错（证明"走到尾"不是随便就能过）。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for(0xB3B99F82)
    if s is None:
        raise SkipTest('没收录包的类型表')
    buf = open(p, 'rb').read()
    try:
        vera_walk.Walker(s, buf).walk()
    except vera_walk.Desync:
        return
    raise AssertionError('用错类型表居然也走到了尾 —— 校验无效')


def t_read_header_tick():
    """信封里的 tick 与正文 session.tick 必须是同一个数（引擎载入时会比对）。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    assert w.read_int(['tick']) == 0, w.read_int(['tick'])
    assert w.read_str(['map_name']) == 'ALL01UMD.MAP'
    assert w.read_int(['envelope_version']) == 2


def t_patch_roundtrip():
    """改一个 i32 → 长度不变、重走仍然恰好到尾、值读得回来。"""
    import tempfile
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    path = ['sim', 'houses', 'states', 0, 'economy', 'credits']
    old, off, end, t = w.read_any(path)
    assert t.a == 'i32' and end - off == 4, (t, end - off)
    patched = bytearray(buf)
    patched[off:end] = (123456).to_bytes(4, 'little', signed=True)
    w2 = vera_walk.Walker(s, bytes(patched))
    assert w2.walk() == len(patched), '改完走不到尾'
    assert w2.read_any(path)[0] == 123456
    assert len(patched) == len(buf), '改值不该改变长度'
    diff = sum(1 for i in range(off, end) if patched[i] != buf[i])
    assert 0 < diff <= 4, '改动字节数异常：%d' % diff


def t_money_triple():
    """钱包 / 基准 / 已花 三个字段互洽：改完只剩这几处字节变化，score 不动。"""
    import vera_walk
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    s = _schema_for_save(p)
    if s is None:
        raise SkipTest('没收录这份档的类型表')
    buf = open(p, 'rb').read()
    w = vera_walk.Walker(s, buf)
    base = ['sim', 'houses', 'states', 0, 'economy']
    before = {}
    for f in ('credits', 'scenario_credits', 'spent_credits', 'score'):
        before[f] = w.read_any(base + [f])[:1]
    patched = bytearray(buf)
    touched = []
    for f, val in (('credits', 3000000), ('scenario_credits', 3000000), ('spent_credits', 0)):
        _old, a, b, t = w.read_any(base + [f])
        assert t.a == 'i32', (f, t)
        patched[a:b] = val.to_bytes(4, 'little', signed=True)
        touched.append((a, b))
    w2 = vera_walk.Walker(s, bytes(patched))
    assert w2.walk() == len(patched), '改完走不到尾'
    assert w2.read_any(base + ['credits'])[0] == 3000000
    assert w2.read_any(base + ['scenario_credits'])[0] == 3000000
    assert w2.read_any(base + ['spent_credits'])[0] == 0
    assert w2.read_any(base + ['score'])[0] == before['score'][0], 'score 不该被动到'
    # 只允许改这三段
    diff = [i for i in range(len(buf)) if buf[i] != patched[i]]
    for i in diff:
        assert any(a <= i < b for a, b in touched), '改到了范围外的字节 0x%X' % i


def t_edit_houses():
    """vera_edit 的读改链路：12 个阵营 → 改一个 → 只动那几处 → 走查到位。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    items = vera_edit.houses(sess)
    assert len(items) >= 8, len(items)
    assert all('credits_off' in it for it in items)
    target = vera_edit.find_house(items, 'Americans')
    assert target is not None, '没找到 Americans'
    old = target['credits']
    buf, changes = vera_edit.patch_money(sess, target, old + 1000)
    assert target['credits'] == old + 1000, '缓存值没跟着更新'
    assert all(c[0] != 'score' for c in changes)
    end = vera_edit.verify(sess.schema, buf)
    assert end == len(buf), (end, len(buf))
    items2 = vera_edit.houses(sess)
    assert vera_edit.find_house(items2, 'Americans')['credits'] == old + 1000


def t_read_objects():
    """对象表：类型名/阵营名都来自存档里的 interner，位置与血量读得出来。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, cats = vera_read.objects(sess)
    assert len(objs) > 10, len(objs)
    assert set(cats) <= {'Unit', 'Infantry', 'Structure', 'Aircraft'}, cats
    assert sum(cats.values()) == len(objs)
    for o in objs[:20]:
        assert o['type'] and not o['type'].startswith('#'), o
        assert o['owner'] and not o['owner'].startswith('#'), o
        assert 0 <= o['rx'] < 512 and 0 <= o['ry'] < 512, o
        assert o['health'] > 0, o


def t_read_triggers():
    """触发表：有定义就必须有 id；事件/动作的编号能翻成名字。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    for t in trs:
        assert t['id'], t
        assert isinstance(t['events'], list) and isinstance(t['actions'], list)
        assert isinstance(t['enabled'], bool)


def t_edit_trigger_toggle():
    """启用/禁用一条触发：定义期与运行期两个位都要变，且整份仍走到尾。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    if not trs:
        raise SkipTest('这份档没有触发')
    t = trs[0]
    before = t['enabled']
    vera_edit.set_trigger_enabled(sess, t, not before)
    t2 = vera_read.triggers(sess)[0]
    assert t2['def_enabled'] is (not before), t2['def_enabled']
    assert t2['enabled'] is (not before), t2['enabled']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_edit_object():
    """对象血量与所属方：改完回读一致，长度不变，整份仍走到尾。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    assert objs, '没有对象'
    o = objs[0]
    old_hp, old_owner = o['health'], o['owner']
    houses = vera_edit.houses(sess)
    other = next((h for h in houses if h['name'] != old_owner), None)
    if other is None:
        raise SkipTest('只有一个阵营，改不了所属')
    n = len(sess.buf)
    vera_edit.set_object_health(sess, o, old_hp + 1)
    vera_edit.set_object_owner(sess, o, other['name_id'])
    assert len(sess.buf) == n, '长度不该变'
    o2 = vera_read.objects(sess)[0][0]
    assert o2['health'] == old_hp + 1, o2['health']
    assert o2['owner'] == other['name'], o2['owner']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_splice_string():
    """改字符串（变长）：长度跟着变、走查仍到最后、回读一致。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    old = sess.walker.read_str(['description'])
    n0 = len(sess.buf)
    vera_edit.set_description(sess, '[测试-更长一点的存档名]')
    assert len(sess.buf) != n0, '长度该变'
    assert sess.walker.read_str(['description']) == '[测试-更长一点的存档名]'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    vera_edit.set_description(sess, old)
    assert len(sess.buf) == n0, '改回原长度时字节数应复原'
    assert sess.walker.read_str(['description']) == old


def t_splice_seq():
    """seq 末尾插一条再删掉：计数复原、旧元素不变、整份仍到尾。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    n0 = len(sess.buf)
    cnt0 = sess.walker.locate(['sim', 'interner'])['count']
    first = sess.walker.read_str(['sim', 'interner', 0])
    raw = b'\x03' + b'\x00' * 7 + b'abc'          # u64 长度 3 + "abc"
    vera_edit.insert_element(sess, ['sim', 'interner'], cnt0, raw)
    assert sess.walker.locate(['sim', 'interner'])['count'] == cnt0 + 1
    assert sess.walker.read_str(['sim', 'interner', cnt0]) == 'abc'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    vera_edit.remove_element(sess, ['sim', 'interner'], cnt0)
    assert sess.walker.locate(['sim', 'interner'])['count'] == cnt0
    assert len(sess.buf) == n0, '删回去应复原字节数'
    assert sess.walker.read_str(['sim', 'interner', 0]) == first, '旧 id 不该移位'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_batch():
    """批量改所属/血量：整批改完只重走一次校验，读回来数量对得上。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    houses = vera_edit.houses(sess)
    if len(houses) < 2:
        raise SkipTest('阵营太少')
    ref = objs[0]
    group = vera_edit.same_type(objs, ref)
    target = next(h for h in houses if h['name'] != ref['owner'])
    vera_edit.batch_owner(sess, group, target['name_id'], target['name'])
    vera_edit.batch_health(sess, group, 4321)
    got, _c2 = vera_read.objects(sess)
    same = [o for o in got if o['type'] == ref['type']]
    assert len(same) == len(group), (len(same), len(group))
    assert all(o['owner'] == target['name'] and o['health'] == 4321 for o in same)
    assert len(sess.buf) == os.path.getsize(p), '批量改不该改变长度'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_edit_trigger_parts():
    """改事件参数与动作参数（动作参数是变长 seq<str>）。

    ★回归点：以前把"祖先计数"也一起 ±1，导致在 params 里插入/删除后
      `trigger_types` 的条数被改成 0 —— 整条触发凭空消失。这里专门断言触发条数不变。
    """
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    trs = vera_read.triggers(sess)
    if not trs or not trs[0]['actions']:
        raise SkipTest('这份档没有带动作的触发')
    n_trig = len(trs)
    t = trs[0]
    ev0 = t['events'][0] if t['events'] else None
    if ev0 is not None:
        # ★先把期望值取出来：set_event 会就地更新同一个 dict，事后 ev0['value'] 已经变了
        want = ev0['value'] + 1
        vera_edit.set_event(sess, t, 0, value=want)
        ev = vera_read.triggers(sess)[0]['events'][0]
        assert ev['value'] == want, ev
    old_params = list(t['actions'][0]['params'])
    vera_edit.set_action(sess, t, 0, params=['1', '2', '3'])
    after = vera_read.triggers(sess)
    assert len(after) == n_trig, '触发条数变了：%d → %d（祖先计数被误改）' % (n_trig, len(after))
    assert after[0]['actions'][0]['params'] == ['1', '2', '3'], after[0]['actions'][0]['params']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 参数改回原样，字节数应当复原
    n_now = len(sess.buf)
    vera_edit.set_action(sess, after[0], 0, params=old_params)
    assert after[0]['actions'][0]['params'] == old_params
    assert len(sess.buf) != n_now, '改回原参数应该改变字节数'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_occupancy_check():
    """占用格体检：真实档必须 0 处不一致（位掩码与占位列表自洽）。"""
    import vera_edit
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    prob, st = oc.check(sess)
    assert st['objects'] > 0, st
    assert not prob, '体检发现 %d 处不一致：%s' % (len(prob), prob[:3])


def t_move_unit():
    """挪一个 1×1 载具：占位/位掩码/坐标三处同步，体检仍自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    unit = next((o for o in objs if o['cat'] == 'Unit'), None)
    if unit is None:
        raise SkipTest('没有载具')
    occ, _n = oc.occupancy(sess)
    free = None
    for rx, ry in ((unit['rx'] + 5, unit['ry'] + 5), (10, 10), (120, 120), (200, 200)):
        if (rx, ry) not in occ:
            free = (rx, ry)
            break
    if free is None:
        raise SkipTest('找不到空格')
    n0 = len(sess.buf)
    oc.move_unit(sess, unit, free[0], free[1])
    assert (unit['rx'], unit['ry']) == free, unit
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert len(sess.buf) != n0, '占位表变了，字节数该变'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 目标格现在必须登记了这个对象
    occ2, _n2 = oc.occupancy(sess)
    assert any(eid == unit['id'] for eid, _l in occ2.get(free, [])), occ2.get(free)


def t_clone_unit():
    """克隆 1×1 载具：对象数 +1、新格登记、体检自洽、克隆出来还能再挪。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    unit = next((o for o in objs if o['cat'] == 'Unit'), None)
    if unit is None:
        raise SkipTest('没有载具')
    occ, _n = oc.occupancy(sess)
    free = next(((x, y) for x, y in ((106, 115), (10, 10), (200, 200), (120, 120))
                 if (x, y) not in occ), None)
    if free is None:
        raise SkipTest('找不到空格')
    new_id = oc.clone_unit(sess, unit, free[0], free[1])
    objs2, _c2 = vera_read.objects(sess)
    assert len(objs2) == len(objs) + 1, (len(objs), len(objs2))
    clone = next((o for o in objs2 if o['id'] == new_id), None)
    assert clone is not None, '没找到克隆出来的实体'
    assert (clone['rx'], clone['ry']) == free, clone
    assert clone['type'] == unit['type'] and clone['owner'] == unit['owner']
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)
    # 克隆出来的应当和普通对象一样能挪
    occ2, _n2 = oc.occupancy(sess)
    near = next(((x, y) for x, y in ((free[0] + 2, free[1] + 1), (free[0] + 1, free[1]))
                 if (x, y) not in occ2), None)
    if near:
        oc.move_unit(sess, clone, near[0], near[1])
        prob2, _s2 = oc.check(sess)
        assert not prob2, prob2[:3]


def t_move_building():
    """整座建筑挪位：地基整体平移、0x80 跟着走、体检自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    b = next((o for o in objs if o['cat'] == 'Structure'), None)
    if b is None:
        raise SkipTest('没有建筑')
    cells = oc._cells_of(sess, b['id'])
    rel = [(c[0] - b['rx'], c[1] - b['ry']) for c, _l in cells]
    spot = _free_spot(sess, rel)
    if spot is None:
        raise SkipTest('找不到整块空地')
    old = (b['rx'], b['ry'])
    anims = [aid for (bid, _sl), aid in oc.building_anim_refs(sess).items()
             if bid == b['id']]
    before = {a: oc.anim_world_coord(sess, a)[:2] for a in anims}
    oc.move_object(sess, b, spot[0], spot[1])
    assert (b['rx'], b['ry']) == spot and old != spot
    # ★动画是独立对象、坐标绝对：必须跟着一起搬，否则旧位置还在转
    for a in anims:
        now = oc.anim_world_coord(sess, a)[:2]
        assert now[0] - before[a][0] == (spot[0] - old[0]) * 256, (a, now, before[a])
        assert now[1] - before[a][1] == (spot[1] - old[1]) * 256, (a, now, before[a])
    assert len(oc._cells_of(sess, b['id'])) == len(cells), '地基格数变了'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_building():
    """克隆建筑：按模板地基占多格、每格置 0x80、体检自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    b = next((o for o in objs if o['cat'] == 'Structure'), None)
    if b is None:
        raise SkipTest('没有建筑')
    cells = oc._cells_of(sess, b['id'])
    rel = [(c[0] - b['rx'], c[1] - b['ry']) for c, _l in cells]
    spot = _free_spot(sess, rel)
    if spot is None:
        raise SkipTest('找不到能放整块地基的空地')
    new_id = oc.clone_object(sess, b, spot[0], spot[1])
    got, _c2 = vera_read.objects(sess)
    assert len(got) == len(objs) + 1, (len(objs), len(got))
    clone = next(o for o in got if o['id'] == new_id)
    assert clone['cat'] == 'Structure' and clone['type'] == b['type'], clone
    assert len(oc._cells_of(sess, new_id)) == len(cells), '地基格数对不上'
    # ★动画必须**复制**出来，不能共用：引擎"一个动画只能属于一座建筑"，
    #   照抄引用会直接拒载（实测日志：animation 154 belongs to both ...）。
    #   现在做法：每个槽克隆一份动画（新 id / owner 指新建筑 / 坐标按建筑位移平移）。
    src_refs = {k[1]: v for k, v in oc.building_anim_refs(sess).items() if k[0] == b['id']}
    new_refs = {k[1]: v for k, v in oc.building_anim_refs(sess).items() if k[0] == new_id}
    assert set(new_refs) == set(src_refs), '克隆体的槽位数量/编号不一致'
    for slot, aid in new_refs.items():
        assert aid != src_refs[slot], '槽 %d 还在用原建筑的动画 %d' % (slot, aid)
        sx, sy, _a, _b = oc.anim_world_coord(sess, aid)
        ox, oy, _c, _d = oc.anim_world_coord(sess, src_refs[slot])
        assert sx - ox == (spot[0] - b['rx']) * 256, '动画 X 没按建筑位移平移'
        assert sy - oy == (spot[1] - b['ry']) * 256, '动画 Y 没按建筑位移平移'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_infantry():
    """克隆步兵：位面里写子格掩码 + 业主，不占 0x20。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    inf = next((o for o in objs if o['cat'] == 'Infantry'), None)
    if inf is None:
        raise SkipTest('这份档没有步兵')
    spot = _free_spot(sess, ((0, 0),))
    if spot is None:
        raise SkipTest('找不到干净格子')
    new_id = oc.clone_object(sess, inf, spot[0], spot[1])
    got, _c2 = vera_read.objects(sess)
    clone = next(o for o in got if o['id'] == new_id)
    assert clone['cat'] == 'Infantry' and (clone['rx'], clone['ry']) == spot, clone
    raw2, _r2 = oc.raw(sess)
    cell = raw2.get(spot)
    assert cell is not None, '没写原始位记录'
    plane = cell['ground'] if cell['ground'] else cell['deck']
    assert plane & 0x0F, '没写步兵子格掩码'
    assert not (plane & 0xE0), '步兵不该占类别位'
    assert (cell['ground_owner'] if cell['ground'] else cell['deck_owner']) is not None, '没写业主'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]


def t_delete_object():
    """删对象：实体/占位/logic/display 都不再引用它，体检仍自洽。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    victim = next((o for o in objs if o['cat'] == 'Unit'), None)
    if victim is None:
        raise SkipTest('没有可删的载具')
    eid = victim['id']
    oc.delete_object(sess, victim)
    after, _c2 = vera_read.objects(sess)
    assert len(after) == len(objs) - 1, (len(objs), len(after))
    assert all(o['id'] != eid for o in after)
    assert eid not in oc._seq_values(sess, ['sim', 'substrate', 'logic']), 'logic 还留着它'
    assert eid not in oc._seq_values(sess, ['sim', 'substrate', 'display', 2]), 'display 还留着它'
    occ, _n = oc.occupancy(sess)
    assert not any(eid == i for items in occ.values() for i, _l in items), '占位格还留着它'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_clone_trigger():
    """复刻触发：五处账（定义/状态/顺序/挂接/主触发）+ 默认禁用 + 事件动作原样。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    ids = vt.trigger_ids(sess)
    if not ids:
        raise SkipTest('这份档没有触发')
    src_idx, src_id = ids[0]
    src = vera_read.triggers(sess)[src_idx]
    n_before = len(vera_read.triggers(sess))
    idx, nid = vt.clone_trigger(sess, src_id)
    trs = vera_read.triggers(sess)
    assert len(trs) == n_before + 1, (n_before, len(trs))
    new = trs[idx]
    assert new['id'] == nid and new['enabled'] is False, new
    assert len(new['events']) == len(src['events']), '事件没复制全'
    assert len(new['actions']) == len(src['actions']), '动作没复制全'
    # 状态表与定义表必须仍然按下标对齐
    n_def = sess.walker.locate(['sim', 'trigger_runtime', 'definitions',
                                'trigger_types'])['count']
    n_live = sess.walker.locate(['sim', 'trigger_runtime', 'triggers'])['count']
    assert n_def == n_live == len(trs), (n_def, n_live, len(trs))
    # 挂接：原标签现在挂着两条（★走 scan：注册表/挂接里放的是 **Live** 下标，
    #   不是定义下标 —— 2026-12-05 定案，别再拿定义下标去比）
    sc = vt.scan(sess)
    def _types(lv):
        return [sc['live_triggers'][x]['type_index'] for x in lv['triggers']]
    hooked = [lv for lv in sc['tags'] if lv and idx in _types(lv)]
    assert hooked, '新触发没挂到任何标签'
    # ★★回归：光挂进标签列表还不够，必须接进 `linked` 链，否则引擎拒载
    #   （Tag 0 has a Trigger outside its retained linked-type order）
    bad = vt.validate(sess)
    assert not bad, bad
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_edit_parts():
    """事件的增删、动作的增删（都是变长拼接）。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    t = vera_read.triggers(sess)[0]
    n_ev, n_ac = len(t['events']), len(t['actions'])
    vt.add_event(sess, t, 9, 123)
    t = vera_read.triggers(sess)[0]
    assert len(t['events']) == n_ev + 1 and t['events'][-1]['kind'] == 9
    assert t['events'][-1]['value'] == 123
    # ★2026-12-05：add_action 现在会把参数补齐成**7 槽**（存档里 685/685 都是这个形状），
    #   并把第 7 槽写成路径点字母 ⇒ 断言改成看槽位语义，不再逐字比 params。
    vt.add_action(sess, t, 53, ['2', '01000004'], 7)
    t = vera_read.triggers(sess)[0]
    assert len(t['actions']) == n_ac + 1
    _a = t['actions'][-1]
    assert _a['kind'] == 53, _a
    assert len(_a['params']) == 7, '参数没补齐成 7 槽：%r' % (_a['params'],)
    assert _a['params'][0] == '2' and _a['params'][1] == '01000004', _a['params']
    assert _a['params'][6] == 'H', '路径点字母没写（7 → H）：%r' % (_a['params'][6],)
    assert _a['waypoint'] == 7, _a['waypoint']
    vt.remove_event(sess, t, n_ev)
    vt.remove_action(sess, t, n_ac)
    t = vera_read.triggers(sess)[0]
    assert len(t['events']) == n_ev and len(t['actions']) == n_ac
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_delete():
    """删除触发：下标移位后 linked / 标签 / 顺序 全部要对。

    ★不假设样本里有几条触发（玩家的档会变）：只断言"相对关系"。
    """
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    before = [t['id'] for t in vera_read.triggers(sess)]
    if not before:
        raise SkipTest('这份档没有触发')
    n0 = len(before)
    src = before[0]
    _idx, nid = vt.clone_trigger(sess, src)
    assert len(vera_read.triggers(sess)) == n0 + 1
    vt.delete_trigger(sess, 0)                     # 删链头（原触发）
    ids = [t['id'] for t in vera_read.triggers(sess)]
    assert len(ids) == n0, (n0, len(ids))
    assert src not in ids, '被删的还在'
    assert nid in ids, '复刻的那条被连累了'
    assert not vt.validate(sess), vt.validate(sess)
    # 一路删空
    while vera_read.triggers(sess):
        vt.delete_trigger(sess, 0)
        assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_rename():
    """改触发 ID / 所属方：都是变长字符串，改完链与语义仍自洽。"""
    import vera_edit
    import vera_read
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    ids = vt.trigger_ids(sess)
    if not ids:
        raise SkipTest('没有触发')
    t = vera_read.triggers(sess)[ids[0][0]]
    old_id, old_owner = t['id'], t['owner']
    vt.set_trigger_id(sess, t, 'ZZTEST')
    assert vera_read.triggers(sess)[ids[0][0]]['id'] == 'ZZTEST'
    vt.set_trigger_owner(sess, t, 'Russians')
    assert vera_read.triggers(sess)[ids[0][0]]['owner'] == 'Russians'
    vt.set_trigger_owner(sess, t, None)
    assert vera_read.triggers(sess)[ids[0][0]]['owner'] is None
    vt.set_trigger_owner(sess, t, old_owner)
    vt.set_trigger_id(sess, t, old_id)
    assert vera_read.triggers(sess)[ids[0][0]]['id'] == old_id
    assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_trigger_vars():
    """全局/局部变量（BTreeSet<u32> 已置位编号）的增删改 + 范围/去重校验（P2-1）。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    g0 = vt.variables(sess, 'globals')
    l0 = vt.variables(sess, 'locals')
    g_new = next((i for i in range(50) if i not in g0), None)
    l_new = next((i for i in range(100) if i not in l0), None)
    if g_new is None or l_new is None:
        raise SkipTest('样本里集合已满')
    vt.add_variable(sess, 'globals', g_new)
    vt.add_variable(sess, 'locals', l_new)
    assert vt.variables(sess, 'globals') == sorted(g0 + [g_new]), vt.variables(sess, 'globals')
    assert vt.variables(sess, 'locals') == sorted(l0 + [l_new])
    # 范围 / 去重校验：越界编号与重复编号必须拒绝
    for bad in (50, -1):
        try:
            vt.add_variable(sess, 'globals', bad)
            raise AssertionError('越界编号 %d 应被拒绝' % bad)
        except ValueError:
            pass
    try:
        vt.add_variable(sess, 'globals', g_new)
        raise AssertionError('重复编号应被拒绝')
    except ValueError:
        pass
    # 改编号：换成另一个未占用的合法编号；撞已有编号要被拒
    g_idx = vt.variables(sess, 'globals').index(g_new)
    other = next(i for i in range(50) if i not in vt.variables(sess, 'globals'))
    vt.set_variable(sess, 'globals', g_idx, other)
    assert vt.variables(sess, 'globals') == sorted(g0 + [other])
    if g0:
        try:
            vt.set_variable(sess, 'globals', g_idx, g0[0])
            raise AssertionError('撞已有编号应被拒绝')
        except ValueError:
            pass
    vt.remove_variable(sess, 'globals', vt.variables(sess, 'globals').index(other))
    vt.remove_variable(sess, 'locals', vt.variables(sess, 'locals').index(l_new))
    assert vt.variables(sess, 'globals') == sorted(g0)
    assert vt.variables(sess, 'locals') == sorted(l0)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_tag_edit():
    """标签改名 / 改 repeat（主触发不动，避免牵动 linked 链）。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    rows = vt.tag_ids(sess)
    if not rows:
        raise SkipTest('没有标签')
    idx, tid, name, rep, main = rows[0]
    new_name = '测试标签名字'
    vt.set_tag_name(sess, idx, new_name)
    got = vt.tag_ids(sess)[0]
    assert got[2] == new_name, got
    assert got[4] == main, '改名字不该动主触发'
    vt.set_tag_repeat(sess, idx, 7)
    assert vt.tag_ids(sess)[0][3] == 7
    vt.set_tag_repeat(sess, idx, rep)
    vt.set_tag_name(sess, idx, name)
    assert vt.tag_ids(sess)[0][2] == name and vt.tag_ids(sess)[0][3] == rep
    assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_aircraft():
    """飞行单位：离地判定、空中挪位、克隆、删除（`air_slots` 是每格一个 AltObject）。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _air_save()
    if not p:
        raise SkipTest('没有带飞行单位的样本')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, cats = vera_read.objects(sess)
    air = [o for o in objs if o['cat'] == 'Aircraft']
    hover = [o for o in objs if o.get('airborne')]
    if not air or not hover:
        raise SkipTest('这份样本里没有飞机或离地单位')
    prob, st = oc.check(sess)
    assert not prob, prob[:3]

    # ① 离地判定：air_spatial_bucket 有值
    assert all(o['airborne'] for o in hover)

    # ② 空中挪位：只改坐标与跟踪格，不加占位登记
    h = hover[0]
    cells0 = len(oc._cells_of(sess, h['id']))
    oc.move_object(sess, h, h['rx'] + 1, h['ry'] + 1)
    assert len(oc._cells_of(sess, h['id'])) == cells0, '空中单位不该被塞进占位列表'
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]

    # ③ 克隆一架落地的飞机（在占位列表里、带 0x40）
    plane = air[0]
    spot = _free_spot(sess, ((0, 0),))
    assert spot, '找不到空格'
    nid = oc.clone_object(sess, plane, spot[0], spot[1])
    clone = next(o for o in vera_read.objects(sess)[0] if o['id'] == nid)
    assert clone['cat'] == 'Aircraft' and (clone['rx'], clone['ry']) == spot
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]

    # ④ 删除一个带空中槽位的单位 → 槽位必须跟着消失
    holder = next((o for o in vera_read.objects(sess)[0]
                   if oc.air(sess)[0].get((o['rx'], o['ry'])) == o['id']), None)
    if holder is not None:
        hid = holder['id']
        oc.delete_object(sess, holder)
        assert hid not in set(oc.air(sess)[0].values()), '槽位没清掉'
        # ★离地单位在 display[4]，普通单位在 [2]：删除必须把**五个层**都清
        import struct as _st
        w = sess.walker
        for L in range(5):
            info = w.locate(['sim', 'substrate', 'display', L])
            n = _st.unpack_from('<Q', sess.buf, info['start'])[0]
            o = info['start'] + 8
            ids = [_st.unpack_from('<Q', sess.buf, o + 8 * k)[0] for k in range(n)]
            assert hid not in ids, '对象 %d 还留在显示层 [%d]' % (hid, L)
    prob, _st = oc.check(sess)
    assert not prob, prob[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_tag_delete():
    """新建标签再删掉：回到原状；并且"改主触发"必须拒绝会让触发没爹的改法。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    tags0 = [t[1] for t in vt.tag_ids(sess)]
    trig0 = [t[1] for t in vt.trigger_ids(sess)]
    r = vt.create_tag(sess, name='自检标签')
    assert r['tag_id'] in [t[1] for t in vt.tag_ids(sess)]
    assert r['trigger_id'] in [t[1] for t in vt.trigger_ids(sess)]
    assert not vt.validate(sess), vt.validate(sess)
    # 新标签的实例下标 = 原来的数目（追加）
    vt.delete_tag(sess, len(tags0))
    assert [t[1] for t in vt.tag_ids(sess)] == tags0, '标签没删干净'
    assert [t[1] for t in vt.trigger_ids(sess)] == trig0, '触发没删干净'
    assert not vt.validate(sess), vt.validate(sess)
    # 改主触发（M3-3 起允许跨链）：默认 adopt 会给旧链补标签 ⇒ 不许甩出孤儿；
    # adopt=False 时则必须拒绝（一个字节都不许动）。
    if len(vt.tag_ids(sess)) >= 1 and len(vt.trigger_ids(sess)) >= 2:
        sc = vt.scan(sess)
        pick = None
        for i, t in enumerate(sc['tags']):
            if t:
                typ = sc['tag_types'][t['type_index']]
                if typ['trigger'] is not None:
                    pick = (i, typ['trigger'])
                    break
        if pick and pick[1] != 0:
            before = bytes(sess.buf)
            try:
                vt.set_tag_main(sess, pick[0], 0, adopt=False)
            except ValueError:
                assert bytes(sess.buf) == before, '被拒却动了字节'
            else:
                raise AssertionError('会甩出孤儿的改法没被拒（adopt=False）')
            vt.set_tag_main(sess, pick[0], 0)          # adopt=True 应该成功
            sc2 = vt.scan(sess)
            have = set()
            for t in sc2['tags']:
                if t:
                    have |= set(t['triggers'])
            miss = [i for i, lv in enumerate(sc2['live_triggers'])
                    if lv and i not in have]
            assert not miss, '换主触发后这些存活触发没父级：%s' % miss
            assert not vt.validate(sess), vt.validate(sess)[:3]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_chain_detach():
    """关联链：设为下级 → 链变长；从链中摘出 → 自动补标签、两条都在、校验通过。"""
    import vera_edit
    import vera_trigger as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    ids = [i for i, _t in vt.trigger_ids(sess)]
    if len(ids) < 2:
        raise SkipTest('触发少于两条')
    a, b = ids[0], ids[1]
    vt.set_trigger_linked(sess, a, b)                  # a 变成 b 的下级
    _tag, _head, chain = vt.chain_of(sess, a)
    assert a in chain and b in chain, chain
    assert not vt.validate(sess), vt.validate(sess)
    r = vt.detach_trigger(sess, a)
    assert r['new_tag'] is not None
    _tag2, head2, chain2 = vt.chain_of(sess, a)
    assert chain2 == [a], ('摘出后应当自成一条链', chain2)
    assert len(vt.trigger_ids(sess)) == len(ids), '摘出不该增删触发'
    assert not vt.validate(sess), vt.validate(sess)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_waypoints():
    """路径点表（`session.waypoints`）：读、改坐标、增、删。

    ★存档自足：路径点在存档里，删掉 .map 巡逻小队照样按点走（玩家实测）。
    """
    import vera_edit
    import vera_waypoints as vw
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    wps = vw.waypoints(sess)
    if not wps:
        raise SkipTest('这份档没有路径点')
    wid = sorted(wps)[0]
    x0, y0 = wps[wid]
    vw.set_waypoint(sess, wid, x0 + 1, y0 + 1)
    assert vw.waypoints(sess)[wid] == (x0 + 1, y0 + 1)
    vw.set_waypoint(sess, wid, x0, y0)
    new_id = vw.add_waypoint(sess, 120, 100)
    assert new_id in vw.waypoints(sess)
    assert len(vw.waypoints(sess)) == len(wps) + 1
    vw.remove_waypoint(sess, new_id)
    assert len(vw.waypoints(sess)) == len(wps)
    assert vw.waypoints(sess)[wid] == (x0, y0)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_house_fields():
    """阵营：科技等级 / IQ / 玩家控制 / 人机 + 可见区域（都是定长原地改）。"""
    import vera_edit
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    hs = vera_edit.houses(sess)
    if not hs:
        raise SkipTest('没有阵营')
    h = hs[0]
    tech0, iq0 = h.get('tech_level'), h.get('current_iq')
    ctrl0, human0 = h.get('player_control'), h.get('is_human')
    vera_edit.set_house_fields(sess, h, tech_level=9, iq=2500,
                               player_control=True, is_human=True)
    got = next(it for it in vera_edit.houses(sess) if it['idx'] == h['idx'])
    assert got['tech_level'] == 9 and got['current_iq'] == 2500
    assert got['authored_iq'] == 2500, 'IQ 两个副本要一起改'
    assert got['player_control'] and got['is_human']
    vera_edit.set_house_fields(sess, got, tech_level=tech0, iq=iq0,
                               player_control=ctrl0, is_human=human0)
    back = next(it for it in vera_edit.houses(sess) if it['idx'] == h['idx'])
    assert (back['tech_level'], back['current_iq']) == (tech0, iq0)

    va0 = vera_edit.visible_area(sess)
    assert va0, '读不到可见区域'
    vera_edit.set_visible_area(sess, width=va0['width'] + 1)
    va1 = vera_edit.visible_area(sess)
    assert va1['width'] == va0['width'] + 1 and va1['left'] == va0['left']
    vera_edit.set_visible_area(sess, width=va0['width'])
    assert vera_edit.visible_area(sess)['width'] == va0['width']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_obj_fields():
    """对象属性：朝向 / 任务 / 精英 / 冻结（都是定长原地改）。"""
    import vera_edit
    import vera_read
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    if not objs:
        raise SkipTest('没有对象')
    o = objs[0]
    f0, m0, v0, d0 = o['facing'], o['mission'], o['veterancy'], o['deactivated']
    vera_edit.set_object_field(sess, o, facing=49152, mission=16,
                               veterancy=2.0, deactivated=True)
    got = next(x for x in vera_read.objects(sess)[0] if x['id'] == o['id'])
    assert got['facing'] == 49152, got['facing']
    assert got['mission'] == 16
    assert abs(got['veterancy'] - 2.0) < 1e-6
    assert got['deactivated'] is True
    vera_edit.set_object_field(sess, got, facing=f0, mission=m0,
                               veterancy=v0, deactivated=d0)
    back = next(x for x in vera_read.objects(sess)[0] if x['id'] == o['id'])
    assert (back['facing'], back['mission'], abs(back['veterancy'] - v0) < 1e-6,
            back['deactivated']) == (f0, m0, True, d0)
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_delete_many():
    """批量删除：一次拼接删 N 个（不是循环调单删）。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    vs = [o for o in objs if o['cat'] == 'Unit' and not o.get('airborne')
          and not o.get('slave_owner')][:4]
    if len(vs) < 2:
        raise SkipTest('样本里可删的载具不够')
    n0 = len(objs)
    ids = oc.delete_many(sess, vs, verify_after=False)
    assert all(o['id'] in ids for o in vs)
    assert len(vera_read.objects(sess)[0]) == n0 - len(vs)
    assert not oc.check(sess)[0], oc.check(sess)[0][:2]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_move_many():
    """批量平移：一批 1×1 对象整体挪 (0,2)，一次拼接。"""
    import vera_edit
    import vera_read
    import vera_occupancy as oc
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    vs = [o for o in vera_read.objects(sess)[0]
          if o['cat'] == 'Unit' and not o.get('airborne')][:5]
    if len(vs) < 2:
        raise SkipTest('载具不够')
    before = [(o['rx'], o['ry']) for o in vs]
    # ★整批平移要求"目标格是空的，或占着它的也是本批成员"——样本里阵型紧凑，
    #   固定偏移很容易撞车，这里逐个试，全不行就跳过。
    ok = None
    for dxy in ((0, 2), (0, -2), (2, 0), (-2, 0), (0, 4), (0, -4)):
        try:
            n = oc.move_many(sess, vs, dxy[0], dxy[1], verify_after=False)
            ok = (dxy, n)
            break
        except ValueError:
            continue
    if ok is None:
        raise SkipTest('这批对象怎么平移都会撞车')
    dxy, n = ok
    assert n == len(vs)
    after = [(o['rx'], o['ry']) for o in vera_read.objects(sess)[0]
             if o['id'] in {v['id'] for v in vs}]
    assert all((x - dxy[0], y - dxy[1]) == (ox, oy) for (x, y), (ox, oy) in
               zip(after, before)), (before, after)
    assert not oc.check(sess)[0], oc.check(sess)[0][:2]
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_teams():
    """作战小队只读视图：能列出小队 / 特遣成员 / 动作脚本。"""
    import vera_edit
    import vera_teams as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    rows = vt.team_types(sess)
    if not rows:
        raise SkipTest('这份档没有作战小队')
    t, tf, sc = vt.summary(sess)
    assert len(rows) == t, (len(rows), t)
    r = rows[0]
    assert r['name'] and r['script'] is not None
    # 至少有一支小队的特遣能解出成员
    ok = False
    for rr in rows[:40]:
        members = vt.task_force(sess, rr['task_force_id'])
        if members:
            assert all(isinstance(m[2], int) for m in members)
            ok = True
            break
    assert ok, '特遣队一个都解不出来'
    acts = vt.script_actions(sess, r['script_id'])
    assert acts is None or all(len(a) == 2 for a in acts)


def t_team_edit():
    """小队编辑：改四项 + 复制一支（interner 追加 + 两张同键表各追加一条）。"""
    import vera_edit
    import vera_teams as vt
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    rows = vt.team_types(sess)
    if not rows:
        raise SkipTest('没有作战小队')
    r = rows[0]
    p0, v0, w0, m0 = r['priority'], r['veteran'], r['waypoint'], r['max_teams']
    vt.set_team_fields(sess, r, priority=77, veteran=2, waypoint=3, max_teams=9)
    got = next(x for x in vt.team_types(sess) if x['id'] == r['id'])
    assert (got['priority'], got['veteran'], got['waypoint'], got['max_teams']) \
        == (77, 2, 3, 9), got
    vt.set_team_fields(sess, got, priority=p0, veteran=v0, waypoint=w0, max_teams=m0)
    back = next(x for x in vt.team_types(sess) if x['id'] == r['id'])
    assert (back['priority'], back['veteran'], back['waypoint'], back['max_teams']) \
        == (p0, v0, w0, m0)

    n0 = vt.summary(sess)[0]
    new = vt.clone_team(sess, back)
    assert vt.summary(sess)[0] == n0 + 1, '复制后小队数没加一'
    rows2 = vt.team_types(sess)
    assert any(x['id'] == new['id'] for x in rows2), '新小队读不出来'
    nr = next(x for x in rows2 if x['id'] == new['id'])
    assert nr['script'] == back['script'] and nr['task_force'] == back['task_force']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_links():
    """挂接往返：把步兵装进载具（造数据）→ 再放出来，两端都要干净。"""
    import vera_edit
    import vera_read
    import vera_links as vl
    p = _official_save()
    if not p:
        raise SkipTest('官方存档不在')
    try:
        sess = vera_edit.load(p)
    except vera_edit.NoSchema:
        raise SkipTest('没收录官方 v0.4.4 类型表')
    objs, _c = vera_read.objects(sess)
    carrier = next((o for o in objs if o['cat'] == 'Unit'), None)
    pax = next((o for o in objs if o['cat'] == 'Infantry'), None)
    if not carrier or not pax:
        raise SkipTest('缺载具或步兵')
    assert vl.role_of(sess, pax['id'])[0] == 'none'
    vl.attach(sess, pax, carrier)
    kind, info = vl.role_of(sess, pax['id'])
    assert kind == 'inside' and info['transport'] == carrier['id']
    ck, cinfo = vl.role_of(sess, carrier['id'])
    assert ck == 'transport' and pax['id'] in cinfo['passengers']
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)

    r = vl.detach(sess, pax)
    assert vl.role_of(sess, pax['id'])[0] == 'none'
    ck2, cinfo2 = vl.role_of(sess, carrier['id'])
    assert pax['id'] not in cinfo2.get('passengers', [])
    got = next(o for o in vera_read.objects(sess)[0] if o['id'] == pax['id'])
    assert (got['rx'], got['ry']) == r['cell'], '落点没写进坐标'
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def t_tag_attach():
    """标签挂接：读 对象/小队 → 标签，并能解除一条。"""
    import vera_edit
    import vera_tag_attach as vta
    p = _pack_save()
    if not p:
        raise SkipTest('带挂接的样本不在')
    try:
        sess = vera_edit.load(p)
    except (vera_edit.NoSchema, FileNotFoundError):
        raise SkipTest('读不了这个样本')
    rows = vta.attachments(sess)
    if not rows:
        raise SkipTest('这份档没有标签挂接')
    n0 = len(rows)
    ok = vta.detach(sess, rows[0])
    assert ok, '解挂失败'
    assert len(vta.attachments(sess)) == n0 - 1
    assert vera_edit.verify(sess.schema, sess.buf) == len(sess.buf)


def run():
    tests = [
        ('合成信封往返', t_synthetic_roundtrip),
        ('非 VERA 文件被拒', t_bad_magic),
        ('截断统一报 VeraFormatError', t_truncated),
        ('信封版本不符被拒', t_wrong_version),
        ('离谱长度被拒', t_huge_string_rejected),
        ('info / report 字段齐全', t_info_and_report),
        ('兼容标记名表', t_compat_names),
        ('probe 对非 VERA 返回 None', t_probe_non_vera_is_none),
        ('真实 VERA20K 样本（可选）', t_real_files),
        ('SaveDoc 集成（可选）', t_savedoc_integration),
        ('西木存档回归（可选）', t_westwood_regression),
        ('类型表指纹公式', t_schema_fingerprint),
        ('类型表收录/列表', t_schema_registry),
        ('官方 v0.4.4 类型表（可选）', t_schema_official_v044),
        ('本地包类型表 + 真实档（可选）', t_schema_pack),
        ('类型表解析', t_layout_parse),
        ('官方档走查到最后字节（可选）', t_walk_official_eof),
        ('错类型表必须走不通（可选）', t_walk_wrong_schema_fails),
        ('读信封 tick / 地图名（可选）', t_read_header_tick),
        ('改值往返（可选）', t_patch_roundtrip),
        ('金钱三字段互洽（可选）', t_money_triple),
        ('vera_edit 读改链路（可选）', t_edit_houses),
        ('对象只读浏览（可选）', t_read_objects),
        ('触发只读浏览（可选）', t_read_triggers),
        ('触发启用位改值（可选）', t_edit_trigger_toggle),
        ('对象血量/所属改值（可选）', t_edit_object),
        ('变长：改字符串（可选）', t_splice_string),
        ('变长：seq 增删（可选）', t_splice_seq),
        ('批量改所属/血量（可选）', t_batch),
        ('触发事件/动作改造（可选）', t_edit_trigger_parts),
        ('复刻触发（可选）', t_clone_trigger),
        ('占用格体检（可选）', t_occupancy_check),
        ('挪动载具（可选）', t_move_unit),
        ('克隆载具（可选）', t_clone_unit),
        ('克隆建筑（可选）', t_clone_building),
        ('建筑挪位（可选）', t_move_building),
        ('克隆步兵（可选）', t_clone_infantry),
        ('删除对象（可选）', t_delete_object),
        ('事件/动作增删（可选）', t_trigger_edit_parts),
        ('删除触发（可选）', t_trigger_delete),
        ('触发改名/所属方（可选）', t_trigger_rename),
        ('全局/局部变量（可选）', t_trigger_vars),
        ('标签改名/repeat（可选）', t_tag_edit),
        ('新建/删除标签（可选）', t_tag_delete),
        ('飞行单位（可选）', t_aircraft),
        ('关联链 设下级/摘出（可选）', t_chain_detach),
        ('路径点表（可选）', t_waypoints),
        ('阵营四项 + 可见区域（可选）', t_house_fields),
        ('对象 朝向/任务/精英/冻结（可选）', t_obj_fields),
        ('批量删除（可选）', t_delete_many),
        ('批量平移（可选）', t_move_many),
        ('作战小队只读（可选）', t_teams),
        ('作战小队编辑/复制（可选）', t_team_edit),
        ('挂接 装载/卸载（可选）', t_links),
        ('标签挂接（可选）', t_tag_attach),
    ]
    for name, fn in tests:
        check(name, fn)

    print('VERA20K 信封自检')
    print('-' * 60)
    for x in OK:
        print('  OK   ' + x)
    for x in SKIP:
        print('  SKIP ' + x)
    for x in BAD:
        print('  FAIL ' + x)
    print('-' * 60)
    print('%d 通过 / %d 跳过 / %d 失败' % (len(OK), len(SKIP), len(BAD)))
    return 0 if not BAD else 1


if __name__ == '__main__':
    sys.exit(run())
