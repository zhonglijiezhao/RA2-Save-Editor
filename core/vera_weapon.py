# -*- coding: utf-8 -*-
"""VERA20K 存档里的**类型武器槽**（TechnoType 的 Primary / Secondary / Weapon1..18）。

★★ 数据在哪（一条链，别去翻 rules.ini）
    `scenario_resources.processed_rules.native_type_construction_trace
        .registry_state.families : map<RulesTypeFamily, seq<ProcessedType>>`
    每个 `ProcessedType.weapon_slots : WeaponSlots` 就是**最终合并后**的武器数组：

        turret_count:i32 | weapon_count:i32 | clear_all_weapons:bool
        base   : (option<str> × 18)      ← +0x898，槽 0 就是引擎的 Primary
        elite  : (option<str> × 18)      ← +0xA94
        extra_base / extra_elite : seq<option<str>>   ← Ares 19+ 槽
        offsets: WeaponOffsets            ← 炮口几何，只读

    引擎 `ruleset/loading.rs` 载入时直接 `object.weapon_list = slots.base()`
    ⇒ **改这里就等于改规则**，不用碰 rulesmd。★改完必须把信封 `rules_hash` 置 0
    （`set_many` 默认 `relax_rules=True` 会自动做；`rules_hash==0` 是引擎认可的
    "转换过的存档"，跳过摘要比对 —— 详见 `vera_edit.set_rules_hash` 注释）。

★★ 为什么槽 0/1 有时是空的
    `pass_techno.rs` 的 ReadINI 分两支：`TurretCount>0` 读 `Weapon1..N`，
    否则读 `Primary/Secondary/ElitePrimary/EliteSecondary` 到 base[0/1]。
    `weapon_count` 只反映 INI 里写没写 `WeaponCount=`，**和数组有没有值无关**
    （E1 就是 weapon_count=0 但 base[0]=M60）。所以编辑时**不动**这两个计数 ——
    存档里引擎自己产出的就是这个组合，改了反而多一个变数。

★★ 变长
    槽里是 `option<str>`：换名字长度会变，但 `option`/`str` 都是叶子级变长，
    祖先 seq/map 的元素个数不变 ⇒ 一次 splice（`count_off=0`）+ 平移后续偏移即可。
    改完 `_shift_cache()` 把缓存里的绝对偏移平移，免得为了一次改名重走 34MB（约 4.5s）。
"""

try:
    from diag import swallow as _swallow
except Exception:
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass

import struct

import vera_edit
import vera_layout
import vera_occupancy
import vera_walk

# 类型表里 `RulesTypeFamily` 的判别值顺序（类型表原文一行）
FAMILY = ('Country', 'Side', 'Overlay', 'SuperWeapon', 'Warhead', 'Smudge', 'Terrain',
          'Building', 'Vehicle', 'Aircraft', 'Infantry', 'Animation', 'VoxelAnimation',
          'Particle', 'ParticleSystem', 'Weapon', 'Projectile')
# 只有这四族带 TechnoType 的武器数组（Weapon/Projectile 自己是别的结构）
TECHNO = ('Building', 'Vehicle', 'Aircraft', 'Infantry')
SLOT_COUNT = 18
GROUPS = ('base', 'elite')
PATH = ['scenario_resources', 'processed_rules', 'native_type_construction_trace',
        'registry_state', 'families']

_CACHE = {}


def _u64(b, o):
    return struct.unpack_from('<Q', b, o)[0]


def _i32(b, o):
    return struct.unpack_from('<i', b, o)[0]


def _read_slots(w, buf, off, t):
    """`(option<str> × N)` 或 `seq<option<str>>` → (槽列表, 结束偏移)。

    每个槽 = `{'idx', 'tag_off', 'str_off', 'name', 'len'}`：
    `name is None` 时 `len == 1`（只有那个 0 tag），填值就是把这 1 字节换成整条。
    """
    out = []
    if t.kind == 'seq':
        n = _u64(buf, off)
        o = off + 8
        for k in range(n):
            out.append(_one_slot(w, buf, o, t.a, k))
            o += out[-1]['len']
        return out, o
    o = off
    for k, et in enumerate(t.a):
        out.append(_one_slot(w, buf, o, et, k))
        o += out[-1]['len']
    return out, o


def _one_slot(w, buf, o, et, k):
    if buf[o]:
        inner = et.a if et.kind == 'opt' else et
        name, o2 = w.read_at(inner, o + 1)
        return {'idx': k, 'tag_off': o, 'str_off': o + 1,
                'name': name, 'len': o2 - o}
    return {'idx': k, 'tag_off': o, 'str_off': o + 1, 'name': None, 'len': 1}


def scan(sess):
    """一趟走完 `families` → `{'types': [...], 'weapons': [...], 'counts': {...}}`。

    `types` 每个元素是一个 TechnoType：
        {family, name, start, slots_off, turret, weapon_count, clear,
         base:[槽 ×18], elite:[槽 ×18], extra_base:[…], extra_elite:[…]}
    `weapons` 是 Weapon 家族里所有 WeaponType 的名字（下拉/校验用）。
    """
    hit = _CACHE.get('scan')
    if hit and hit[0] is sess.walker:
        return hit[1]
    w = sess.walker
    buf = sess.buf
    off, _e, t = w.resolve(PATH)
    n = _u64(buf, off)
    o = off + 8
    vt = t.b
    types = []
    weapons = []
    counts = {}
    for _ in range(n):
        key = struct.unpack_from('<I', buf, o)[0]
        o += 4
        m = _u64(buf, o)
        o += 8
        fam = FAMILY[key] if 0 <= key < len(FAMILY) else '?%d' % key
        counts[fam] = m
        want = fam in TECHNO or fam == 'Weapon'
        for _j in range(m):
            st = o
            if not want:
                o = w._value(vt.a, o, 1)
                continue
            fields, o = w.struct_fields('ProcessedType', st)
            fmap = {f: (a, b, ft) for f, a, b, ft in fields}
            name, _ = w.read_at(fmap['native_stored_id'][2], fmap['native_stored_id'][0])
            if fam == 'Weapon':
                weapons.append(name)
                continue
            sl_off = fmap['weapon_slots'][0]
            sf, _se = w.struct_fields('WeaponSlots', sl_off)
            sm = {f: (a, b, ft) for f, a, b, ft in sf}
            row = {'family': fam, 'name': name, 'start': st, 'slots_off': sl_off,
                   'turret': _i32(buf, sm['turret_count'][0]),
                   'weapon_count': _i32(buf, sm['weapon_count'][0]),
                   'clear': bool(buf[sm['clear_all_weapons'][0]])}
            for grp in GROUPS:
                a, b, tt = sm[grp]
                row[grp], end = _read_slots(w, buf, a, tt)
                if end != b:
                    raise vera_walk.Desync(end, 'WeaponSlots.%s 走完与字段边界不齐' % grp)
            for grp in ('extra_base', 'extra_elite'):
                a, b, tt = sm[grp]
                row[grp], end = _read_slots(w, buf, a, tt)
                if end != b:
                    raise vera_walk.Desync(end, 'WeaponSlots.%s 走完与字段边界不齐' % grp)
            types.append(row)
    data = {'types': types, 'weapons': weapons, 'counts': counts}
    _CACHE['scan'] = (sess.walker, data)
    return data


def by_name(sess, name, family=None):
    """按类型 ID 找一行（大小写不敏感）。"""
    up = name.upper()
    for row in scan(sess)['types']:
        if row['name'].upper() == up and (family is None or row['family'] == family):
            return row
    return None


def slot_of(row, group, idx):
    for s in row[group]:
        if s['idx'] == idx:
            return s
    return None


def edit_slots(row):
    """→ [(组, 下标, 当前名)]，只列「有值」的槽 + 每组一个空槽当"添加入口"。

    不铺 36 行：玩家 99% 只碰 0/1，空槽全列出来反而找不到重点。
    要往第 7 槽写东西时，那个空槽行的槽号可以在窗里改。
    """
    out = []
    for grp in GROUPS:
        blank = None
        for s in row[grp]:
            if s['name']:
                out.append((grp, s['idx'], s['name']))
            elif blank is None:
                blank = s['idx']
        if blank is not None:
            out.append((grp, blank, None))
    return out


# ---------------- 写 ----------------

def _slot_edit(slot, name):
    """一个槽的替换字节 → (内容偏移, 旧长, 新字节)；`name=None` 表示清空。"""
    if name is None or name == '':
        if slot['name'] is None:
            return None
        return (slot['tag_off'], slot['len'], b'\x00')
    body = struct.pack('<Q', len(name.encode('utf-8'))) + name.encode('utf-8')
    if slot['name'] is None:
        return (slot['tag_off'], 1, b'\x01' + body)
    return (slot['str_off'], 8 + len(slot['name'].encode('utf-8')), body)


def _shift(off, edits):
    for c, old_len, body in edits:
        if off >= c + old_len:
            off += len(body) - old_len
    return off


def _shift_cache(sess, edits):
    """按 splice 结果平移缓存里的绝对偏移（否则改一次就要重走 34MB）。"""
    hit = _CACHE.get('scan')
    if not hit:
        return
    for row in hit[1]['types']:
        row['start'] = _shift(row['start'], edits)
        row['slots_off'] = _shift(row['slots_off'], edits)
        for grp in ('base', 'elite', 'extra_base', 'extra_elite'):
            for s in row[grp]:
                s['tag_off'] = _shift(s['tag_off'], edits)
                s['str_off'] = _shift(s['str_off'], edits)
    _CACHE['scan'] = (sess.walker, hit[1])


def _verify_slot(sess, slot):
    """缓存里的槽偏移还对得上吗 —— 拼接类操作（挪位/克隆）之后必须靠这个兜。

    不查的话，拿一份过期 row 去改名会**写到别的字段里**：不报错，进游戏才崩。
    """
    o = slot['tag_off']
    if not (0 <= o < len(sess.buf)):
        raise ValueError('槽偏移 %d 越界（缓存过期，重开这份档）' % o)
    tag = sess.buf[o]
    if tag not in (0, 1):
        raise ValueError('槽 %d 处的 tag 是 %d（缓存过期，重开这份档）' % (slot['idx'], tag))
    if slot['name'] is None:
        if tag:
            raise ValueError('槽 %d 应该是空的却读到 tag=1（缓存过期）' % slot['idx'])
        return
    if not tag:
        raise ValueError('槽 %d 应该有值却读到 tag=0（缓存过期）' % slot['idx'])
    got, _ = sess.walker.read_at(vera_layout.Type('leaf', 'str'), slot['str_off'])
    if got != slot['name']:
        raise ValueError('槽 %d 读到 %r，缓存里是 %r（缓存过期）'
                         % (slot['idx'], got, slot['name']))


def set_many(sess, changes, relax_rules=True):
    """`changes = [(row, 组, 槽号, 武器名|None)]`，一次拼完。

    返回实际生效的改动数；名字没变的跳过。抛 `ValueError` 表示参数不对
    （槽不存在 / 名字里有换行 / 缓存偏移过期）。

    `relax_rules=True`（默认）：改完把信封 `rules_hash` 置 0。
    ★必须的 —— 引擎把「精英槽是不是 Some」折进了规则摘要，改了就可能
      报 `RulesMismatch`；置 0 是引擎认可的"转换过的存档"，跳过摘要比对。
      细节见 `vera_edit.set_rules_hash` 的注释。
    """
    edits = []
    todo = []
    for row, group, idx, name in changes:
        if group not in GROUPS:
            raise ValueError('组只能是 base / elite，收到 %r' % (group,))
        slot = slot_of(row, group, idx)
        if slot is None:
            raise ValueError('%s 的 %s 没有第 %d 槽' % (row['name'], group, idx))
        if isinstance(name, str):
            name = name.strip()
            if '\n' in name or '\r' in name or '\t' in name:
                raise ValueError('武器名不能含换行/制表符')
        if (name or None) == slot['name']:
            continue
        _verify_slot(sess, slot)
        e = _slot_edit(slot, name)
        if e is None:
            continue
        edits.append(e)
        todo.append((row, group, slot, name or None))
    if not edits:
        return 0
    for c, old_len, body in edits:
        if c + old_len > len(sess.buf):
            raise ValueError('偏移 %d 越界（缓存过期？重新打开这份档）' % c)
    vera_occupancy.apply_batch(sess, [(0, c, old_len, body, 0)
                                      for c, old_len, body in edits])
    _shift_cache(sess, edits)
    for row, _group, slot, name in todo:
        slot['name'] = name
        slot['len'] = 1 if name is None else 9 + len(name.encode('utf-8'))
    if relax_rules:
        # ★P2-4：不再静默吞错 —— 只有「老信封根本没有 rules_hash 偏移（rules_off 缺失）」时
        #   才跳过（那种档没有摘要可比对）；其余失败（偏移越界/写入异常）直接抛错，
        #   调用方不得保存这份没置 0 的档（否则精英槽变化会触发 RulesMismatch 拒载）。
        if sess.env.get('rules_off') is not None:
            vera_edit.set_rules_hash(sess, 0)
    return len(edits)


def set_weapon(sess, name, group, idx, weapon, family=None, relax_rules=True):
    """单条便捷入口：`set_weapon(sess, 'E1', 'base', 0, 'M60')`。

    `weapon=None/''` = 清空该槽。
    """
    row = by_name(sess, name, family)
    if row is None:
        raise ValueError('找不到类型 %r' % (name,))
    return set_many(sess, [(row, group, idx, weapon)], relax_rules=relax_rules)


def known_weapon(sess, name):
    """这个名字在存档的 Weapon 家族里存在吗（不存在＝武器解析不出来，等于没装）。"""
    up = name.upper()
    return any(w.upper() == up for w in scan(sess)['weapons'])


# ---------------- 展示 ----------------

def rows(sess, family=None, text=''):
    """给表格用：每个类型一行，主/副/精英主/精英副 + 有效槽数。"""
    out = []
    key = (text or '').strip().upper()
    for row in scan(sess)['types']:
        if family and family != '全部' and row['family'] != family:
            continue
        if key and key not in row['name'].upper():
            continue
        b = {s['idx']: s['name'] for s in row['base'] if s['name']}
        e = {s['idx']: s['name'] for s in row['elite'] if s['name']}
        extra = [s['name'] for s in row['extra_base'] if s['name']]
        out.append({'family': row['family'], 'name': row['name'],
                    'primary': b.get(0) or '', 'secondary': b.get(1) or '',
                    'elite_primary': e.get(0) or '', 'elite_secondary': e.get(1) or '',
                    'n_base': len(b), 'n_elite': len(e), 'extra': extra,
                    'turret': row['turret'], 'weapon_count': row['weapon_count'],
                    'clear': row['clear'], 'row': row})
    return out


def summary(sess):
    """一行字给状态栏：各族类型数 + 已装武器数。"""
    d = scan(sess)
    counts = d['counts']
    armed = sum(1 for r in d['types'] if any(s['name'] for s in r['base']))
    return ('类型 %d（建 %d / 载具 %d / 飞机 %d / 步兵 %d）；已装主武器 %d；'
            '武器类型 %d 种'
            % (len(d['types']), counts.get('Building', 0), counts.get('Vehicle', 0),
               counts.get('Aircraft', 0), counts.get('Infantry', 0),
               armed, len(d['weapons'])))
