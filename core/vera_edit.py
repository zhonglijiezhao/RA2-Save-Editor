"""VERA20K 存档的「改值」层 —— 只动值，不动结构。

★★ 为什么能这么改
    bincode 是定长值流：改一个 i32 就是原地换 4 个字节，**文件长度、字段顺序、
    信封里的 layout 全都不变**。所以不需要"解码成对象再重新编码"（那才会有
    排序、浮点规范化之类跑偏的风险），改完只要**整份重走一遍仍然恰好到尾**，
    就说明没把结构改坏。

★★ 和西木档的分工
    西木 `.SAV` 走 `editor_core` 那一套（CFB + LZO + SWIZZLE 指针）；VERA20K 的档
    用这里：类型表 → `vera_walk.Walker` 定位 → 改字节 → 校验 → 原子落盘。
    两边唯一的共用点是「另存为」的原子替换习惯。

★★ 金钱三个字段
    `src/sim/economy.rs`：`credits`（活钱包 +0x30C）、`scenario_credits`（地图
    Credits×100 的基准 +0x1DC，初始化钱包与战役结转都用它）、`spent_credits`
    （累计花费 +0x2DC）。只改钱包会让「基准 − 余额」的隐含关系错掉，所以
    `patch_money` 默认三处一起写：钱包=新值、基准=新值、已花=0。
"""

import os
import struct

import vera_layout
import vera_schema
import vera_snapshot
import vera_walk


class NoSchema(Exception):
    """这份档的 layout 没有对应类型表 —— 读不了正文。"""


class Session(object):
    """一份已加载的 VERA 存档：类型表 + 原始字节 + 走查器。"""

    __slots__ = ('path', 'env', 'schema', 'buf', 'schema_path', 'walker')

    def __init__(self, path, env, schema, buf, schema_path):
        self.path = path
        self.env = env
        self.schema = schema
        self.buf = buf
        self.schema_path = schema_path
        self.walker = vera_walk.Walker(schema, buf)

    @property
    def layout(self):
        return self.env['layout']


def load(path):
    """→ Session。不是 VERA 档抛 vera_snapshot.VeraFormatError，没类型表抛 NoSchema。"""
    env = vera_snapshot.probe(path)
    if env is None:
        raise vera_snapshot.VeraFormatError('不是 VERA20K 存档（文件头不是 VERA20K\\0）')
    hit = vera_schema.find(env['layout'])
    if not hit:
        raise NoSchema('这份档的类型表（layout 0x%08X）还没收录。\n'
                       '把写入方那个构建导出的 `snapshot-layout --describe` 存成 .txt 放进：\n  %s'
                       % (env['layout'], '\n  '.join(vera_schema.schema_dirs())))
    schema_path, text = hit
    schema = vera_layout.Schema(text)
    with open(path, 'rb') as f:
        buf = f.read()
    return Session(path, env, schema, buf, schema_path)


def verify(schema, buf):
    """整份重走一遍 → 结束偏移（必须等于 len(buf)）。走不通抛 vera_walk.Desync。"""
    return vera_walk.Walker(schema, buf).walk()


# ---------------- 阵营 ----------------
def houses(sess):
    """→ [{idx, name, short, credits, scenario_credits, spent_credits, score, ..._off}]

    ★一次顺序遍历 `sim.houses.states` 这整块（官方档约 800KB），把每个阵营的钱包/基准/
    已花/分数的**偏移**都记下来；之后改值只是按偏移写 4 字节，不用再走查。
    顺序 = 文件里 HashMap 的顺序，同一个档重复读一致（不同档之间不保证）。
    """
    w = sess.walker
    schema = sess.schema
    off, _end, t = w.resolve(['sim', 'houses', 'states'])
    if t.kind != 'map':
        raise vera_walk.Desync(off, 'sim.houses.states 不是 map（类型表不对劲）')
    cnt = int.from_bytes(sess.buf[off:off + 8], 'little')
    off += 8
    key_t, val_t = t.a, t.b
    house_label = val_t.a if val_t.kind == 'name' else None
    econ_label = None
    out = []
    for k in range(cnt):
        off = w._value(key_t, off, 1)                  # 跳过 key（InternedId）
        fields, off = w.struct_fields(house_label, off)
        fmap = {f: (a, b, ft) for f, a, b, ft in fields}
        name_id, _ = w.read_at(fmap['name'][2], fmap['name'][0])
        name = w.read_str(['sim', 'interner', name_id])
        short = name[:-6] if name.lower().endswith(' house') else name
        ea, _eb, eft = fmap['economy']
        econ_label = eft.a
        ef, _eend = w.struct_fields(econ_label, ea)
        emap = {f: (a, b, ft) for f, a, b, ft in ef}
        item = {'idx': k, 'name': name, 'short': short, 'name_id': name_id}
        for f, key in (('credits', 'credits'),
                       ('scenario_credits', 'scenario_credits'),
                       ('spent_credits', 'spent_credits'),
                       ('score', 'score')):
            a, b, ft = emap[f]
            item[key] = int.from_bytes(sess.buf[a:b], 'little', signed=True)
            item[key + '_off'] = a
        item['_econ'] = econ_label
        # ★P1-1：阵营的"科技等级 / IQ / 玩家控制 / 人机"也在这一块里，一并读出来
        for f, key in (('tech_level', 'tech_level'),
                       ('current_iq', 'current_iq'),
                       ('authored_iq', 'authored_iq'),
                       ('player_control', 'player_control'),
                       ('is_human', 'is_human'),
                       ('left_game', 'left_game')):
            if f not in fmap:
                continue
            a, b, ft = fmap[f]
            if ft.kind == 'bool':
                item[key] = bool(sess.buf[a])
            else:
                item[key] = int.from_bytes(sess.buf[a:b], 'little', signed=True)
            item[key + '_off'] = a
        out.append(item)
    return out


def set_house_fields(sess, item, tech_level=None, iq=None, player_control=None,
                     is_human=None, authored_iq=None):
    """改阵营的科技等级 / IQ / 玩家控制 / 人机标记（全部原地改，长度不变）。

    ★`tech_level` 决定能造什么（原版地编里那栏）；`current_iq` 是 AI 现用 IQ，
      `authored_iq` 是剧本里写的值 —— 改 IQ 时两个一起改才不会"一读档就被覆盖"。
    """
    patched = bytearray(sess.buf)
    changes = []

    def _i32(key, val, label):
        if val is None:
            return
        off = item.get(key + '_off')
        if off is None:
            raise ValueError('这份档没有 %s' % label)
        if not (-(1 << 31) <= int(val) < (1 << 31)):
            raise ValueError('%s = %r 超出 i32' % (label, val))
        old = int.from_bytes(patched[off:off + 4], 'little', signed=True)
        patched[off:off + 4] = int(val).to_bytes(4, 'little', signed=True)
        item[key] = int(val)
        changes.append((label, old, int(val), off))

    def _bool(key, val, label):
        if val is None:
            return
        off = item.get(key + '_off')
        if off is None:
            raise ValueError('这份档没有 %s' % label)
        old = bool(patched[off])
        patched[off] = 1 if val else 0
        item[key] = bool(val)
        changes.append((label, old, bool(val), off))

    _i32('tech_level', tech_level, '科技等级')
    if iq is not None:
        _i32('current_iq', iq, 'IQ(current)')
        _i32('authored_iq', iq, 'IQ(authored)')
    if authored_iq is not None:
        _i32('authored_iq', authored_iq, 'IQ(authored)')
    _bool('player_control', player_control, '玩家控制')
    _bool('is_human', is_human, '人机')
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return changes


def visible_area(sess):
    """→ 可见区域（地图 `[Map] LocalSize`）= {'left','top','width','height'}。

    ★它就在 `sim.playfield_bounds` 里（左/上/宽/高 四个 i32），与存档里的同名副本同源。
      改它等于改"开局摄像机能看多大范围"——和地图文件无关。
    """
    import struct
    off, _e, _t = sess.walker.resolve(['sim', 'playfield_bounds'])
    if not sess.buf[off]:
        return None
    f, _e2 = sess.walker.struct_fields('PlayfieldBounds', off + 1)
    m = {n: (a, b, t) for n, a, b, t in f}
    return {'left': struct.unpack_from('<i', sess.buf, m['off_fc'][0])[0],
            'top': struct.unpack_from('<i', sess.buf, m['off_100'][0])[0],
            'width': struct.unpack_from('<i', sess.buf, m['off_104'][0])[0],
            'height': struct.unpack_from('<i', sess.buf, m['off_108'][0])[0],
            'size': struct.unpack_from('<i', sess.buf, m['base'][0])[0]}


def set_visible_area(sess, left=None, top=None, width=None, height=None):
    """改可见区域（四个 i32，原地改）。传入的项才改，其余保持。"""
    import struct
    off, _e, _t = sess.walker.resolve(['sim', 'playfield_bounds'])
    if not sess.buf[off]:
        raise ValueError('这份档没有 playfield_bounds（改不了可见区域）')
    f, _e2 = sess.walker.struct_fields('PlayfieldBounds', off + 1)
    m = {n: (a, b, t) for n, a, b, t in f}
    cur = visible_area(sess)
    want = {'left': cur['left'] if left is None else int(left),
            'top': cur['top'] if top is None else int(top),
            'width': cur['width'] if width is None else int(width),
            'height': cur['height'] if height is None else int(height)}
    if want['width'] <= 0 or want['height'] <= 0:
        raise ValueError('可见区域宽高必须 > 0')
    patched = bytearray(sess.buf)
    for key, field in (('left', 'off_fc'), ('top', 'off_100'),
                       ('width', 'off_104'), ('height', 'off_108')):
        struct.pack_into('<i', patched, m[field][0], want[key])
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return want


def find_house(items, who):
    """按名字找：`Americans` / `Americans House` 都认（大小写不敏感）。"""
    want = (who or '').strip().lower()
    for it in items:
        if want in (it['name'].lower(), it['short'].lower()):
            return it
    return None


def patch_money(sess, item, credits, scenario=None, spent=0):
    """把某个阵营的三处金钱改成 (credits, scenario, spent)，**原地改 4 字节**。

    不重新走查（偏移已知且长度不变）；改完返回 (新 bytes, [(字段, 旧值, 新值, 偏移)])，
    并同步更新 `sess.buf` / `sess.walker`，所以连着改多个阵营不会互相覆盖。
    落盘前要不要再 `verify()` 一遍由调用方决定 —— 命令行和界面都在保存前做。
    """
    for v, name in ((credits, 'credits'), (spent, 'spent_credits')):
        if not (-(1 << 31) <= v < (1 << 31)):
            raise ValueError('%s = %d 超出 i32 范围' % (name, v))
    if scenario is not None and not (-(1 << 31) <= scenario < (1 << 31)):
        raise ValueError('scenario_credits = %d 超出 i32 范围' % scenario)
    want = [('credits', credits),
            ('scenario_credits', credits if scenario is None else scenario),
            ('spent_credits', spent)]
    patched = bytearray(sess.buf)
    changes = []
    for fname, val in want:
        a = item[fname + '_off']
        old = int.from_bytes(patched[a:a + 4], 'little', signed=True)
        patched[a:a + 4] = int(val).to_bytes(4, 'little', signed=True)
        item[fname] = int(val)
        changes.append((fname, old, int(val), a))
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return sess.buf, changes


def save_atomic(path, buf, backup=False):
    """tmp + os.replace。`backup=True` 且目标已存在 → 先写一份 `.bak`。"""
    if backup and os.path.exists(path):
        with open(path + '.bak', 'wb') as f:
            f.write(open(path, 'rb').read())
    tmp = path + '.rsed-tmp'
    with open(tmp, 'wb') as f:
        f.write(buf)
    os.replace(tmp, path)


# ---------------- 通用原位写 ----------------
def _apply(sess, patches):
    """patches = [(偏移, 字节数, 值, 是否有符号)] → 原地改 + 同步 sess。

    只做定长原位写：**长度不变**，所以不用重编码、不用改任何计数，
    落盘前的 `verify()` 仍会整份走一遍兜底。
    """
    buf = bytearray(sess.buf)
    out = []
    for off, size, val, signed in patches:
        old = int.from_bytes(buf[off:off + size], 'little', signed=signed)
        lo = -(1 << (size * 8 - 1)) if signed else 0
        hi = (1 << (size * 8 - (1 if signed else 0))) - 1
        if not (lo <= int(val) <= hi):
            raise ValueError('值 %r 超出 %d 字节%s整数的范围 [%d, %d]'
                             % (val, size, '带符号' if signed else '无符号', lo, hi))
        buf[off:off + size] = int(val).to_bytes(size, 'little', signed=signed)
        out.append((off, old, int(val)))
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return out


def set_trigger_enabled(sess, trig, on):
    """启用/禁用一条触发 —— **定义期和运行期两个启用位一起写**。

    引擎里（`sim/trigger_runtime/lifecycle.rs`）：挂上/重绑时 `LiveTrigger.enabled =
    typ.enabled && admits_difficulty(...)`，而派发时（`dispatch.rs` / `events.rs`）
    查的是 `LiveTrigger.enabled`。只改运行期 ⇒ 下次重绑又被定义位推回去；
    只改定义期 ⇒ 这一帧还开着。所以两个都写。
    """
    val = bool(on)
    patches = [(trig['enabled_off'], 1, val, False)]
    if trig.get('live_enabled_off') is not None:
        patches.append((trig['live_enabled_off'], 1, val, False))
    _apply(sess, patches)
    trig['def_enabled'] = val
    trig['enabled'] = val
    return patches


def set_object_health(sess, obj, hp):
    """改对象的当前血量（`Health.current`，i32）。上限/估算值不动。"""
    _apply(sess, [(obj['health_off'], 4, hp, True)])
    obj['health'] = int(hp)


def set_object_owner(sess, obj, owner_id):
    """改对象的所属方（`GameEntity.owner` = interner 下标，u32）。

    ⚠ 只改实体自己的 owner 字段：引擎读的是它（对象没有别的"户主表"），
    但阵营统计、得分归属这类**派生数字**不会跟着回算 —— 和西木档改所属方一个道理。
    """
    _apply(sess, [(obj['owner_off'], 4, owner_id, False)])
    obj['owner_id'] = int(owner_id)


VET_TEXT = {0.0: '新兵', 1.0: '精兵', 2.0: '精英'}


def set_object_field(sess, obj, facing=None, mission=None, veterancy=None,
                     deactivated=None):
    """改对象的 朝向 / 任务 / 精英等级 / 冻结（都是定长字段，原地写）。

    · `facing` 0..65535（1/65536 圈；16384=东、32768=南、49152=西）；
    · `mission` = 原版 `MissionId` 枚举（-1 无 / 5 守卫 / 16 坚毅 …）；
    · `veterancy` 0 新兵 / 1 精兵 / 2 精英 —— 写的是 f32 `raw`（实测 0.0/1.0/2.0），
      `rank_cache` 在存档里恒为 255（未缓存），不用管；
    · `deactivated` = 冻结（不参与逻辑，但仍在场上）。
    """
    import struct
    patched = bytearray(sess.buf)
    changes = []

    def _need(key):
        off = obj.get(key + '_off')
        if off is None:
            raise ValueError('这个对象读不到 %s（%s）' % (key, obj.get('type')))
        return off

    if facing is not None:
        if not (0 <= int(facing) <= 65535):
            raise ValueError('朝向要 0..65535（1/65536 圈），收到 %r' % (facing,))
        off = _need('facing')
        old = struct.unpack_from('<H', patched, off)[0]
        struct.pack_into('<H', patched, off, int(facing))
        obj['facing'] = int(facing)
        changes.append(('朝向', old, int(facing), off))
    if mission is not None:
        off = _need('mission')
        old = struct.unpack_from('<i', patched, off)[0]
        struct.pack_into('<i', patched, off, int(mission))
        obj['mission'] = int(mission)
        changes.append(('任务', old, int(mission), off))
    if veterancy is not None:
        v = float(veterancy)
        if v not in (0.0, 1.0, 2.0):
            raise ValueError('精英等级只认 0/1/2（新兵/精兵/精英），收到 %r' % (veterancy,))
        off = _need('veterancy')
        old = struct.unpack_from('<f', patched, off)[0]
        struct.pack_into('<f', patched, off, v)
        obj['veterancy'] = v
        changes.append(('精英', old, v, off))
    if deactivated is not None:
        off = _need('deactivated')
        old = bool(patched[off])
        patched[off] = 1 if deactivated else 0
        obj['deactivated'] = bool(deactivated)
        changes.append(('冻结', old, bool(deactivated), off))
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return changes


def house_choices(items):
    """→ [(名字, InternedId)]，给"改所属方"下拉用。"""
    return [(it['name'], it['name_id']) for it in items]


# ---------------- 变长编辑（拼接字节 + 修正计数） ----------------
def _bump_counts(buf, counts, delta):
    """把若干个 u64 计数各加 delta。`counts` = [(偏移, 原值)]，全部都在拼接点之前。"""
    for off, old in counts:
        new = old + delta
        if new < 0:
            raise ValueError('计数 0x%X 会变成负数（原 %d）' % (off, old))
        buf[off:off + 8] = int(new).to_bytes(8, 'little')


def _splice(sess, at, remove_len, insert_bytes, counts, what, check=True):
    """在 `at` 处删 `remove_len` 字节、插入 `insert_bytes`，再把 `counts` 各 ±1。

    ★为什么不担心偏移失效：seq/map 的计数一定在它的**元素之前**，祖先的计数又在
      容器之前，所以拼接点之后不存在需要修的计数 —— 改完直接用原偏移回写即可。
    """
    buf = bytearray(sess.buf)
    new = bytes(buf[:at]) + insert_bytes + bytes(buf[at + remove_len:])
    patched = bytearray(new)
    _bump_counts(patched, counts, 1 if insert_bytes else -1)
    if check:                       # 批量拼接时关掉，最后统一验一次（否则每个元素走一遍 84MB）
        end = verify(sess.schema, bytes(patched))
        if end != len(patched):
            raise vera_walk.Desync(end, '%s 后长度对不上（%d / %d）' % (what, end, len(patched)))
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return sess.buf


def _elem_range(w, info, index):
    """算出目标 seq/map 第 index 个元素的字节范围（map 的"一个元素"= key+value）。"""
    t = info['type']
    if t.kind not in ('seq', 'map'):
        raise ValueError('这里不是 seq/map（%r）' % (t,))
    cnt = info['count']
    if not (0 <= index <= cnt):
        raise ValueError('下标 %d 超出 [0, %d]' % (index, cnt))
    o = info['count_off'] + 8
    if t.kind == 'seq':
        for _ in range(index):
            o = w._value(t.a, o, 1)
        return o, (w._value(t.a, o, 1) if index < cnt else o)
    for _ in range(index):
        o = w._value(t.a, o, 1)
        o = w._value(t.b, o, 1)
    if index >= cnt:
        return o, o
    start = o
    o = w._value(t.a, o, 1)
    return start, w._value(t.b, o, 1)


def element_bytes(sess, path, index):
    """取出第 index 个元素的**原始字节**（克隆现有元素就靠它，不必理解结构）。"""
    info = sess.walker.locate(path)
    a, b = _elem_range(sess.walker, info, index)
    return sess.buf[a:b]


def insert_element(sess, path, index, raw, check=True):
    """把一个元素（原始字节）插进 seq/map 的第 index 位，并把所有祖先计数 +1。"""
    info = sess.walker.locate(path)
    a, _b = _elem_range(sess.walker, info, index)
    # ★只改**这个容器自己**的计数：往外层插的是"元素内部变长"，外层元素个数没变。
    #   早期版本把祖先计数也 +1，结果把 trigger_types 的条数改成了 0（整个触发消失）。
    counts = [(info['count_off'], info['count'])]
    return _splice(sess, a, 0, raw, counts, '插入元素', check)


def remove_element(sess, path, index, check=True):
    """删掉第 index 个元素，并把所有祖先计数 -1。"""
    info = sess.walker.locate(path)
    a, b = _elem_range(sess.walker, info, index)
    if b <= a:
        raise ValueError('第 %d 个元素是空的，删不了' % index)
    counts = [(info['count_off'], info['count'])]
    return _splice(sess, a, b - a, b'', counts, '删除元素', check)


def set_string(sess, path, text):
    """改一个字符串（`str`）—— 它自己的 u64 长度前缀跟着重写，祖先计数**不用动**。"""
    w = sess.walker
    off, end, t = w.resolve(path)
    if t.kind != 'leaf' or t.a != 'str':
        raise ValueError('%s 不是字符串（%r）' % ('.'.join(map(str, path)), t))
    raw = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    old_len = int.from_bytes(sess.buf[off:off + 8], 'little')
    if end - off - 8 != old_len:
        raise ValueError('这个字符串的长度前缀对不上（%d / %d）' % (old_len, end - off - 8))
    patched = bytearray(bytes(sess.buf[:off]) + int(len(raw)).to_bytes(8, 'little')
                        + raw + bytes(sess.buf[end:]))
    done = verify(sess.schema, bytes(patched))
    if done != len(patched):
        raise vera_walk.Desync(done, '改字符串后长度对不上（%d / %d）' % (done, len(patched)))
    sess.buf = bytes(patched)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return sess.buf


def set_description(sess, text):
    """改存档名（信封里的 `description`）。

    引擎**不校验**这个字段（其余 tick/map_name/两个哈希都会被比对），所以它是
    信封里唯一能安全改的；改完在游戏的「载入游戏」列表里就是新名字。
    """
    return set_string(sess, ['description'], text)


def set_rules_hash(sess, value=0):
    """把信封里的 `rules_hash` 置 0（**改过类型表就必需**）。

    ★为什么必须（引擎 `app/persistence/resource_load.rs`）：
        载入时 `expected = rules.simulation_config_hash()`，然后
        `if snapshot.rules_hash != expected && snapshot.rules_hash != CONVERTED_RULES_HASH { RulesMismatch }`
        而 `CONVERTED_RULES_HASH = 0`（`sim/snapshot/migration.rs`）。
      ⇒ **写 0 = "转换过的存档"，引擎跳过规则摘要比对，直接用存档里带的 processed rules**，
        这正是我们要的效果（改的就是存档里的规则）。

    ★为什么不能只改类型表、留着原哈希：
        `config_hash` 里 `art-weapon-flh-v2` 段把**每个类型每个槽的 `elite_weapon_list[i]`
        是不是 Some** 折进了摘要（`weapon_flh(index, elite)` 取的是 art 里的精英炮口偏移）。
        所以把一个精英槽从空改成有（或反过来）就可能改变摘要 ⇒ 载入报
        "rules differs from the saved game"。改 base 槽名一般不影响，但没必要赌。

    置 0 是引擎自己的常规状态（老版本档迁移后就是这么写的），不损失任何东西：
    世界仍用存档里的 processed rules，下次正常存盘会写回当时的摘要。
    """
    off = sess.env.get('rules_off')
    if off is None:
        raise ValueError('这份档的信封没解析出 rules_hash 偏移')
    if off + 8 > len(sess.buf):
        raise ValueError('rules_hash 偏移 %d 越界' % off)
    buf = bytearray(sess.buf)
    struct.pack_into('<Q', buf, off, value)
    sess.buf = bytes(buf)
    sess.env['rules_hash'] = value
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return value


# ---------------- 批量（只动定长字段，不碰结构） ----------------
def batch_owner(sess, objs, owner_id, owner_name=None, only=None):
    """把一批对象的所属方改成同一个阵营。`only` = 'type' / 'cat' 只对同类型/同类别生效。

    每个对象只有 4 个字节要改，但**改完必须一次性重走校验**（几十次小改各自走查太慢）。
    """
    picked = _filter(objs, only)
    for o in picked:
        sess.buf, _ = _apply_raw(sess, [(o['owner_off'], 4, owner_id, False)])
        o['owner_id'] = int(owner_id)
        if owner_name is not None:
            o['owner'] = owner_name
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)   # 批量改完重建一次
    return picked


def batch_health(sess, objs, hp, only=None):
    """把一批对象的血量改成同一个值。"""
    picked = _filter(objs, only)
    for o in picked:
        sess.buf, _ = _apply_raw(sess, [(o['health_off'], 4, hp, True)])
        o['health'] = int(hp)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return picked


def _filter(objs, only):
    return list(objs)


def same_type(objs, ref):
    return [o for o in objs if o['type'] == ref['type']]


def same_cat(objs, ref):
    return [o for o in objs if o['cat'] == ref['cat']]


def _apply_raw(sess, patches):
    """跟 `_apply` 一样，但**不重建 walker**（批量时省掉几十次对象创建）。"""
    buf = bytearray(sess.buf)
    out = []
    for off, size, val, signed in patches:
        old = int.from_bytes(buf[off:off + size], 'little', signed=signed)
        buf[off:off + size] = int(val).to_bytes(size, 'little', signed=signed)
        out.append((off, old, int(val)))
    sess.buf = bytes(buf)
    return sess.buf, out


# ---------------- 触发器：事件与动作 ----------------
def _str_blob(text):
    raw = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    return int(len(raw)).to_bytes(8, 'little') + raw


def _trigger_def_path(trig_index, rest):
    return (['sim', 'trigger_runtime', 'definitions', 'trigger_types', trig_index] + list(rest))


def set_event(sess, trig, ev_index, kind=None, value=None):
    """改触发第 ev_index 个事件的 类型(kind) / 参数(value)。

    两个都是 i32（`EventCondition`），原位 4 字节，不改长度。
    事件类型编号就是原版 TriggerEventType（`fa2_tables.event_name` 能翻）。
    """
    if trig.get('index') is None:
        raise ValueError('触发缺少 index')
    ev = trig['events'][ev_index]
    patches = []
    if kind is not None:
        patches.append((ev['kind_off'], 4, int(kind), True))
    if value is not None:
        patches.append((ev['value_off'], 4, int(value), True))
    if not patches:
        return []
    _apply(sess, patches)
    if kind is not None:
        ev['kind'] = int(kind)
    if value is not None:
        ev['value'] = int(value)
    return patches


def set_action(sess, trig, action_index, kind=None, params=None):
    """改触发第 action_index 个动作的 类型(kind) / 参数表(params)。

    `kind` 是 i32（原位）；`params` 是 `seq<str>` —— **变长**，逐个删/插后统一验一次。
    参数含义随动作类型而定（VERA 存的是已解析好的字符串，不是地编里的数字），
    所以这里只提供"照单写入"的能力，语义由调用方负责。
    """
    act = trig['actions'][action_index]
    if kind is not None:
        _apply(sess, [(act['kind_off'], 4, int(kind), True)])
        act['kind'] = int(kind)
    if params is not None:
        path = _trigger_def_path(trig['index'], ['actions', action_index, 'entry', 'params'])
        info = sess.walker.locate(path)
        for i in range(info['count'] - 1, -1, -1):        # 从后往前删，下标不移位
            remove_element(sess, path, i, check=False)
        for i, text in enumerate(params):
            insert_element(sess, path, i, _str_blob(text), check=False)
        end = verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '改参数后长度对不上（%d / %d）' % (end, len(sess.buf)))
        act['params'] = list(params)
    return act
