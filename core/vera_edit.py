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
        out.append(item)
    return out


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


def house_choices(items):
    """→ [(名字, InternedId)]，给"改所属方"下拉用。"""
    return [(it['name'], it['name_id']) for it in items]
