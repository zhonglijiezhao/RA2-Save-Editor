"""VERA20K 存档正文的通用 bincode 走查（只按类型表走，不认业务语义）。

★★ 它做什么
    给定「类型表」（`vera_layout.Schema`）和一段字节，按 bincode 1(legacy) 的规则
    把每个字段的**边界**算出来：

      · 定长叶子（bool/u8..u128/i../f32/f64）按宽度前进；bool 只认 0/1
      · `str` / `bytes` = u64 长度 + 内容（str 顺带验 UTF-8）
      · `option<T>` = 1 字节 tag（只认 0/1），1 时再跟 T
      · `seq<T>` / `map<K,V>` = u64 个数，再逐个
      · 元组 / 结构体 / 变体字段 = 顺序排列，**没有长度前缀**
      · 枚举 = u32 变体号 + 该变体的形状
      · newtype struct = 内层值（透明）；单元结构体 / 单元变体 = 0 字节

★★ 为什么"走到字节尾"就足以信任
    bincode 不自描述：类型表里错一个字段，后面立刻错位，而错位几乎必然在几十字节内撞上
    非法值（bool 非 0/1、option tag 非 0/1、变体号越界、字符串长度越界或非 UTF-8）。
    所以**整份文件恰好走到最后一个字节**是极强的证据：类型表与这份档是同一棵树。

★★ 它不做什么
    不把几百万个值读成 Python 对象（84MB 的档那样要几 GB 内存）。所以：
      · `walk()` 只算边界 + 校验，返回结束偏移；
      · `outline()` 记结构体/容器字段的起始偏移（限定深度），给界面和排查用；
      · `resolve(path)` 按路径现场走到目标字段 → (起, 止, 类型)，改值就靠它。
"""

import struct

from vera_layout import Type

FIXED = {
    'bool': 1, 'u8': 1, 'i8': 1, 'u16': 2, 'i16': 2, 'u32': 4, 'i32': 4,
    'f32': 4, 'u64': 8, 'i64': 8, 'f64': 8, 'u128': 16, 'i128': 16,
}

_U32 = struct.Struct('<I').unpack_from
_U64 = struct.Struct('<Q').unpack_from


class Desync(Exception):
    """按类型表走不下去 —— 类型表不对，或者文件坏了。"""

    def __init__(self, offset, message):
        Exception.__init__(self, '偏移 0x%X：%s' % (offset, message))
        self.offset = offset
        self.message = message

    def __str__(self):
        return '偏移 0x%X：%s' % (self.offset, self.message)


class Stats(object):
    __slots__ = ('leaves', 'strings', 'structs', 'enums', 'by_type', 'max_depth')

    def __init__(self):
        self.leaves = 0
        self.strings = 0
        self.structs = 0
        self.enums = 0
        self.by_type = {}
        self.max_depth = 0

    def top(self, n=8):
        items = sorted(self.by_type.items(), key=lambda kv: -kv[1])
        return items[:n]


class Walker(object):
    def __init__(self, schema, buf):
        self.schema = schema
        self.buf = buf
        self.n = len(buf)
        self.structs = schema.structs
        self.enums = schema.enums
        self.stats = Stats()

    # ---------------- 主走查 ----------------
    def walk(self, start=0):
        """走完整份 → 结束偏移（应等于 len(buf)）。走不下去抛 Desync。"""
        return self._value(Type('name', self.schema.root), start, 0)

    def _value(self, t, off, depth):
        kind = t.kind
        if kind == 'leaf':
            return self._leaf(t.a, off)
        if kind == 'fields':                       # 枚举变体的内联字段
            for _f, ft in t.a:
                off = self._value(ft, off, depth + 1)
            return off
        if kind == 'tuple':
            for ft in t.a:
                off = self._value(ft, off, depth + 1)
            return off
        if kind == 'opt':
            if off >= self.n:
                raise Desync(off, '读 option tag 时越界')
            tag = self.buf[off]
            if tag > 1:
                raise Desync(off, 'option tag 只能是 0/1，读到 %d' % tag)
            off += 1
            return self._value(t.a, off, depth) if tag else off
        if kind == 'seq':
            cnt, off = self._count(off, 'seq')
            elem = t.a
            for _ in range(cnt):
                off = self._value(elem, off, depth)
            return off
        if kind == 'map':
            cnt, off = self._count(off, 'map')
            key, val = t.a, t.b
            for _ in range(cnt):
                off = self._value(key, off, depth)
                off = self._value(val, off, depth)
            return off
        if kind != 'name':
            raise Desync(off, '未知类型种类 %r' % (kind,))

        label = t.a
        shape = self.structs.get(label)
        if shape is not None:
            st = self.stats
            st.structs += 1
            st.by_type[label] = st.by_type.get(label, 0) + 1
            if depth > st.max_depth:
                st.max_depth = depth
            tag = shape[0]
            if tag == 'fields':
                for _f, ft in shape[1]:
                    off = self._value(ft, off, depth + 1)
                return off
            if tag == 'newtype':
                return self._value(shape[1], off, depth + 1)
            return off                                     # 单元结构体：0 字节

        variants = self.enums.get(label)
        if variants is None:
            raise Desync(off, '类型表里没有 %r' % label)
        st = self.stats
        st.enums += 1
        st.by_type[label] = st.by_type.get(label, 0) + 1
        if off + 4 > self.n:
            raise Desync(off, '读枚举 %s 的变体号时越界' % label)
        idx = _U32(self.buf, off)[0]
        off += 4
        if idx >= len(variants):
            raise Desync(off - 4, '%s 的变体号 %d 越界（共 %d 个）'
                         % (label, idx, len(variants)))
        shape = variants[idx][1]
        if shape[0] == 'unit':
            return off
        if shape[0] == 'tuple':
            for ft in shape[1]:
                off = self._value(ft, off, depth + 1)
            return off
        for _f, ft in shape[1]:
            off = self._value(ft, off, depth + 1)
        return off

    def _count(self, off, what):
        if off + 8 > self.n:
            raise Desync(off, '读 %s 元素个数时越界' % what)
        cnt = _U64(self.buf, off)[0]
        off += 8
        # 元素最短也能是 0 字节（单元结构体），所以不能按"每个至少 1 字节"卡死；
        # 用"剩余字节 × 8 + 64"这种明显宽的上限挡住几十亿这种明显错位的数。
        if cnt > (self.n - off) * 8 + 64:
            raise Desync(off - 8, '%s 声称有 %d 个元素，剩余字节只有 %d —— 明显错位'
                         % (what, cnt, self.n - off))
        return cnt, off

    def _leaf(self, name, off):
        st = self.stats
        if name == 'str' or name == 'bytes':
            if off + 8 > self.n:
                raise Desync(off, '读 %s 长度时越界' % name)
            ln = _U64(self.buf, off)[0]
            off += 8
            if ln > self.n - off:
                raise Desync(off - 8, '%s 长度 %d 超过剩余字节 %d' % (name, ln, self.n - off))
            if name == 'str':
                try:
                    self.buf[off:off + ln].decode('utf-8')
                except UnicodeDecodeError:
                    raise Desync(off, '字符串不是合法 UTF-8（长度 %d）' % ln)
                st.strings += 1
            return off + ln
        if name == 'char':
            if off >= self.n:
                raise Desync(off, '读 char 时越界')
            b0 = self.buf[off]
            width = 1 if b0 <= 0x7F else 2 if b0 <= 0xDF else 3 if b0 <= 0xEF else 4
            if width == 4 and b0 > 0xF4:
                raise Desync(off, 'char 首字节 0x%02X 非法' % b0)
            if off + width > self.n:
                raise Desync(off, 'char 越过文件尾')
            st.leaves += 1
            return off + width
        width = FIXED.get(name)
        if width is None:
            raise Desync(off, '未知叶子类型 %r' % name)
        if off + width > self.n:
            raise Desync(off, '读 %s（%d 字节）时越界' % (name, width))
        if name == 'bool' and self.buf[off] > 1:
            raise Desync(off, 'bool 只能是 0/1，读到 %d' % self.buf[off])
        st.leaves += 1
        return off + width

    # ---------------- 纲目：带偏移的树 ----------------
    def outline(self, max_depth=3, start=0, type_=None, name=''):
        """→ (rows, 结束偏移)；rows = [(深度, 名字, 开始, 结束)]。

        结构体逐字段展开；seq/map 只记容器（元素可能有几十万个），深度到顶就整块跳过。
        用来回答"这个档里有什么、某个字段在第几字节"。
        """
        rows = []

        def rec(t, off, depth, name):
            kind = t.kind
            begin = off
            if kind == 'leaf':
                off = self._leaf(t.a, off)
                rows.append((depth, '%s: %s' % (name, t.a), begin, off))
                return off
            if kind == 'tuple':
                for i, ft in enumerate(t.a):
                    off = rec(ft, off, depth, '%s[%d]' % (name, i))
                return off
            if kind == 'fields':
                for f, ft in t.a:
                    off = rec(ft, off, depth, '%s.%s' % (name, f) if name else f)
                return off
            if kind == 'opt':
                if off >= self.n:
                    raise Desync(off, '读 option tag 时越界')
                tag = self.buf[off]
                if tag > 1:
                    raise Desync(off, 'option tag 只能是 0/1，读到 %d' % tag)
                off += 1
                if not tag:
                    rows.append((depth, name + ': None', begin, off))
                    return off
                return rec(t.a, off, depth, name + '.some')
            if kind in ('seq', 'map'):
                cnt, off = self._count(off, kind)
                for _ in range(cnt):
                    off = self._value(t.a, off, depth)
                    if kind == 'map':
                        off = self._value(t.b, off, depth)
                rows.append((depth, '%s: %s[%d] = %d 字节'
                             % (name, kind, cnt, off - begin), begin, off))
                return off
            if kind != 'name':
                raise Desync(off, '未知类型种类 %r' % (kind,))

            label = t.a
            shape = self.structs.get(label)
            if shape is None:
                variants = self.enums.get(label)
                if variants is None:
                    raise Desync(off, '类型表里没有 %r' % label)
                if off + 4 > self.n:
                    raise Desync(off, '读枚举 %s 的变体号越界' % label)
                idx = _U32(self.buf, off)[0]
                off += 4
                if idx >= len(variants):
                    raise Desync(off - 4, '%s 的变体号 %d 越界' % (label, idx))
                vname, vshape = variants[idx]
                rows.append((depth, '%s = %s' % (name, vname), begin, off))
                if vshape[0] == 'unit':
                    return off
                inner = Type('tuple', vshape[1]) if vshape[0] == 'tuple' \
                    else Type('fields', vshape[1])
                return rec(inner, off, depth + 1, '')
            if shape[0] == 'unit':
                rows.append((depth, '%s: %s（0 字节）' % (name, label), begin, off))
                return off
            if shape[0] == 'newtype':
                return rec(shape[1], off, depth, name)
            if depth >= max_depth:
                before = off
                for _f, ft in shape[1]:
                    off = self._value(ft, off, depth + 1)
                rows.append((depth, '%s: %s（%d 字节，未展开）'
                             % (name, label, off - before), begin, off))
                return off
            # ★回填范围要按下标，不能用 rows[-1] —— 子字段已经追加在后面了。
            at = len(rows)
            rows.append((depth, label if not name else '%s: %s' % (name, label),
                         begin, off))
            for f, ft in shape[1]:
                off = rec(ft, off, depth + 1, f)
            rows[at] = (depth, rows[at][1], begin, off)
            return off

        end = rec(type_ if type_ is not None else Type('name', self.schema.root),
                  start, 0, name)
        return rows, end

    def outline_at(self, path, max_depth=3):
        """先按路径定位，再从那个字段往下画纲目（比整档 outline 小得多）。"""
        off, _end, t = self.resolve(path)
        label = '.'.join(map(str, path))
        return self.outline(max_depth=max_depth, start=off, type_=t, name=label)

    def read_any(self, path):
        """读一个叶子值（整数 / bool / 浮点 / 字符串 / 字符）→ (值, 起, 止, 类型)。"""
        off, end, t = self.resolve(path)
        if t.kind != 'leaf':
            raise Desync(off, '%s 不是叶子（%r）' % ('.'.join(map(str, path)), t))
        raw = self.buf[off:end]
        if t.a == 'str':
            return raw[8:].decode('utf-8'), off, end, t
        if t.a == 'bytes':
            return raw[8:], off, end, t
        if t.a == 'bool':
            return bool(raw[0]), off, end, t
        if t.a == 'char':
            return raw.decode('utf-8'), off, end, t
        if t.a in ('f32', 'f64'):
            return struct.unpack('<f' if t.a == 'f32' else '<d', raw)[0], off, end, t
        return int.from_bytes(raw, 'little', signed=t.a.startswith('i')), off, end, t

    # ---------------- 兼容旧名 ----------------
    def read_int(self, path):
        v, off, _e, t = self.read_any(path)
        if t.a not in FIXED or t.a in ('f32', 'f64', 'bool'):
            raise Desync(off, '%s 不是整数（%s）' % ('.'.join(map(str, path)), t.a))
        return v

    def read_str(self, path):
        v, off, _e, t = self.read_any(path)
        if t.a != 'str':
            raise Desync(off, '%s 不是字符串（%s）' % ('.'.join(map(str, path)), t.a))
        return v

    # ---------------- 按路径取字段 ----------------
    def resolve(self, path):
        """['sim','session','houses',3,'money'] → (起, 止, 类型)。

        只走目标那条链：兄弟字段用同样的规则跳过（不解值），所以一次定位 ≈ 一次全量走查。
        """
        parts = list(path)
        t = Type('name', self.schema.root)
        off = 0
        seen = []
        # ★变长编辑要"所有祖先 seq/map 的计数位置"：下钻时顺手记下来。
        self._ancestors = []

        def name_of(ty):
            return ty.a if ty.kind in ('name', 'leaf') else ty.kind

        while parts:
            want = parts.pop(0)
            kind = t.kind
            if kind == 'opt':
                if off >= self.n:
                    raise Desync(off, '读 option tag 越界')
                tag = self.buf[off]
                if tag > 1:
                    raise Desync(off, 'option tag 只能是 0/1')
                off += 1
                if not tag:
                    raise Desync(off - 1, '%s 是 None' % '.'.join(map(str, seen)))
                # ★这一步只是脱掉 Option：`want` 还没被消费，必须放回队头，
                #   否则 `tags[0].triggers` 这种路径会停在 `opt<LiveTag>` 上（踩过）。
                parts.insert(0, want)
                t = t.a
                continue
            if kind in ('tuple', 'fields'):
                items = t.a
                if not isinstance(want, int):
                    raise Desync(off, '%s 需要下标' % kind)
                if want < 0 or want >= len(items):
                    raise Desync(off, '%s 下标 %r 越界' % (kind, want))
                for i, ft in enumerate(items):
                    if i == want:
                        t = ft[1] if kind == 'fields' else ft
                        break
                    off = self._value(ft[1] if kind == 'fields' else ft, off, 1)
                seen.append(want)
                continue
            if kind == 'seq':
                if not isinstance(want, int):
                    raise Desync(off, 'seq 需要下标')
                cnt_off = off
                cnt, off = self._count(off, 'seq')
                self._ancestors.append((cnt_off, cnt))
                if want < 0 or want >= cnt:
                    raise Desync(off, 'seq 只有 %d 个元素，取不到 %r' % (cnt, want))
                for _ in range(want):
                    off = self._value(t.a, off, 1)
                t = t.a
                seen.append(want)
                continue
            if kind == 'map':
                # 下标 = 第几条**条目**，取它的 value（key 跳过）。要 key 用 read_key()。
                if not isinstance(want, int):
                    raise Desync(off, 'map 需要下标（第几条条目）')
                cnt_off = off
                cnt, off = self._count(off, 'map')
                self._ancestors.append((cnt_off, cnt))
                if want < 0 or want >= cnt:
                    raise Desync(off, 'map 只有 %d 条，取不到 %r' % (cnt, want))
                for _ in range(want):
                    off = self._value(t.a, off, 1)
                    off = self._value(t.b, off, 1)
                off = self._value(t.a, off, 1)          # 跳过本条目的 key
                t = t.b
                seen.append(want)
                continue
            if kind == 'leaf':
                raise Desync(off, '路径 %r 落在叶子 %s 上' % (want, t.a))
            if kind != 'name':
                raise Desync(off, '路径 %r 落在 %s 上' % (want, kind))

            label = t.a
            shape = self.structs.get(label)
            if shape is None:
                variants = self.enums.get(label)
                if variants is None:
                    raise Desync(off, '类型表里没有 %r' % label)
                idx = _U32(self.buf, off)[0]
                if idx >= len(variants):
                    raise Desync(off, '%s 变体号越界' % label)
                vname, vshape = variants[idx]
                if want != vname:
                    raise Desync(off, '%s 实际是 %s，不是 %r' % (label, vname, want))
                seen.append(vname)
                off += 4
                if vshape[0] == 'unit':
                    raise Desync(off, '%s 是单元变体' % vname)
                t = Type('tuple', vshape[1]) if vshape[0] == 'tuple' \
                    else Type('fields', vshape[1])
                continue
            if shape[0] == 'newtype':
                t = shape[1]
                continue
            if shape[0] == 'unit':
                raise Desync(off, '%s 是单元结构体' % label)
            for fname, ft in shape[1]:
                if fname == want:
                    seen.append(fname)
                    t = ft
                    break
                off = self._value(ft, off, 1)
            else:
                raise Desync(off, '%s 没有字段 %r（有的：%s）'
                             % (label, want, ', '.join(f[0] for f in shape[1][:12])))
        return off, self._value(t, off, 1), self._unwrap(t)

    def _unwrap(self, t):
        """newtype struct 是透明的 —— 返回值时脱掉，否则 `InternedId` 读不出整数。"""
        while t.kind == 'name':
            shape = self.structs.get(t.a)
            if shape is None or shape[0] != 'newtype':
                return t
            t = shape[1]
        return t


    # ---------------- 定位一个容器（变长编辑用） ----------------
    def locate(self, path):
        """→ {'start','end','type','count','count_off','ancestors'}。

        `start` 是该值自己的起点；如果它是 seq/map，`count_off == start`、`count` 是元素数。
        `ancestors` = 路径上**外层**每个 seq/map 的 (计数偏移, 元素数)，由外到内。
        拼接字节时要靠它把每个祖先的计数 +1/-1 —— 少改一个，整份就再也不到尾。
        """
        off, end, t = self.resolve(path)
        info = {'start': off, 'end': end, 'type': t,
                'ancestors': list(getattr(self, '_ancestors', []))}
        if t.kind in ('seq', 'map'):
            info['count_off'] = off
            info['count'] = _U64(self.buf, off)[0]
            info['elem'] = t.a
        return info

    # ---------------- 按偏移直接读写（已知位置时用，省掉整趟走查）----------------
    def read_at(self, t, off):
        """在指定偏移读一个叶子 → (值, 结束偏移)。newtype 自动脱壳。"""
        t = self._unwrap(t)
        if t.kind != 'leaf':
            raise Desync(off, 'read_at 只接受叶子（%r）' % (t,))
        name = t.a
        if name == 'str':
            ln = int.from_bytes(self.buf[off:off + 8], 'little')
            return self.buf[off + 8:off + 8 + ln].decode('utf-8'), off + 8 + ln
        if name == 'bytes':
            ln = int.from_bytes(self.buf[off:off + 8], 'little')
            return self.buf[off + 8:off + 8 + ln], off + 8 + ln
        if name == 'bool':
            return bool(self.buf[off]), off + 1
        if name == 'char':
            b0 = self.buf[off]
            width = 1 if b0 <= 0x7F else 2 if b0 <= 0xDF else 3 if b0 <= 0xEF else 4
            return self.buf[off:off + width].decode('utf-8'), off + width
        if name in ('f32', 'f64'):
            w = FIXED[name]
            fmt = '<f' if name == 'f32' else '<d'
            return struct.unpack(fmt, self.buf[off:off + w])[0], off + w
        w = FIXED[name]
        return (int.from_bytes(self.buf[off:off + w], 'little',
                               signed=name.startswith('i')), off + w)

    def struct_fields(self, label, off):
        """从 `off` 开始走完一个结构体 → ([(字段, 起, 止, 类型)], 结束偏移)。"""
        shape = self.structs.get(label)
        if shape is None:
            raise Desync(off, '没有结构体 %r' % label)
        if shape[0] != 'fields':
            end = self._value(Type('name', label), off, 1)
            return [], end
        out = []
        for fname, ft in shape[1]:
            begin = off
            off = self._value(ft, off, 1)
            out.append((fname, begin, off, ft))
        return out, off


def parse_path(text):
    """`sim.houses.states[0].economy.credits` → ['sim','houses','states',0,'economy','credits']

    `[n]` 用在 seq / map 上是**第几条**（map 取的是 value，key 跳过）；用在元组上是下标。
    """
    parts = []
    buf = ''
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '.':
            if buf:
                parts.append(buf)
                buf = ''
            i += 1
            continue
        if ch == '[':
            j = text.find(']', i)
            if j < 0:
                raise ValueError('路径里的 [ 没有对应的 ]：%r' % text)
            if buf:
                parts.append(buf)
                buf = ''
            parts.append(int(text[i + 1:j].strip()))
            i = j + 1
            continue
        buf += ch
        i += 1
    if buf:
        parts.append(buf)
    return parts
