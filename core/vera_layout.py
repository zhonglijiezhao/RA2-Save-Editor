"""VERA20K 类型表（`snapshot-layout --describe` 的文本 DSL）解析器。

★★ 输入长什么样
    GameSnapshot
    AcademyTypeRules struct{academy:bool,types:seq<TechnoTypeReference>,...}
    ActionDef struct{kind:i32,target:ActionTarget,params:ActionParams,text:str}
    Shape enum{A,B(u16),C{corner:char},D?}
    BuildingCharge#1 struct{chargers:seq<u64>,overpowered:bool}

    首行只有一个**根类型名**；之后每行一个容器（struct 或 enum）。重名的 Rust 类型
    在标签后面加 `#1` / `#2`（同一个 `type_name` 的多个实例，按遍历顺序编号）。

★★ 语法（引擎 `save_codec/layout.rs` 的 `Labels` 输出格式）
    container := NAME ' ' shape
    shape     := 'struct' '{' [field (',' field)*] '}'
               | 'enum' '{' [variant (',' variant)*] '}'
               | 'struct'                                   # 单元结构体（0 字节）
    field     := NAME ':' type
    variant   := NAME | NAME '?' | NAME '(' type (',' type)* ')' | NAME '{' field,... '}'
    type      := LEAF | NAME[#n]
               | 'option<' type '>'
               | 'seq<' type '>'
               | 'map<' type ',' type '>'
               | '(' type (',' type)* ')'                   # 元组，无长度前缀
    LEAF      := bool u8..u128 i8..i128 f32 f64 char str bytes

    `?` = 描述器没走到的变体（同一份类型表里不该出现）。真遇到就只能报错 ——
    bincode 不自描述，少一个变体的形状就等于后面的字节全错位。
"""


class LayoutError(Exception):
    """类型表本身有问题（语法 / 未知引用 / 未知变体）。"""


LEAVES = {
    'bool': 1, 'u8': 1, 'i8': 1, 'u16': 2, 'i16': 2, 'u32': 4, 'i32': 4,
    'f32': 4, 'u64': 8, 'i64': 8, 'f64': 8, 'u128': 16, 'i128': 16,
    'char': 0,          # 变长 UTF-8，见 vera_walk
    'str': 0,           # u64 长度前缀
    'bytes': 0,
}


class Type(object):
    """一个 wire 类型。用元组存，走起来快（几百万次调用）。

    ('leaf', 名字) | ('name', 容器标签) | ('opt', T) | ('seq', T)
    ('map', K, V) | ('tuple', [T, ...])
    """
    __slots__ = ('kind', 'a', 'b')

    def __init__(self, kind, a=None, b=None):
        self.kind = kind
        self.a = a
        self.b = b

    def __repr__(self):
        k = self.kind
        if k == 'leaf' or k == 'name':
            return str(self.a)
        if k in ('opt', 'seq'):
            return '%s<%r>' % (k, self.a)
        if k == 'map':
            return 'map<%r,%r>' % (self.a, self.b)
        return '(%s)' % ','.join(repr(x) for x in self.a)


# ---------------- 词法 ----------------
_TOKEN = set('{},<>():')


def _split_line(line):
    """把一行切成 [名字/单词, 标点] 序列。字段名里不会有标点。"""
    out = []
    i = 0
    n = len(line)
    while i < n:
        c = line[i]
        if c in ' \t':
            i += 1
            continue
        if c in _TOKEN:
            out.append(c)
            i += 1
            continue
        j = i
        while j < n and line[j] not in _TOKEN and line[j] not in ' \t':
            j += 1
        if j == i:
            raise LayoutError('无法切分 %r（第 %d 列）' % (line, i))
        out.append(line[i:j])
        i = j
    return out


class _Cursor(object):
    __slots__ = ('tok', 'i')

    def __init__(self, tok):
        self.tok = tok
        self.i = 0

    def peek(self):
        return self.tok[self.i] if self.i < len(self.tok) else None

    def next(self, want=None):
        t = self.peek()
        if t is None:
            raise LayoutError('类型表提前结束（缺 %s）' % (want or '记号'))
        if want is not None and t != want:
            raise LayoutError('期望 %r，读到 %r（第 %d 个记号）' % (want, t, self.i))
        self.i += 1
        return t

    def eat(self, want):
        if self.peek() == want:
            self.i += 1
            return True
        return False


def _type(cur):
    t = cur.next()
    if t == '(':
        items = []
        if cur.peek() != ')':
            items.append(_type(cur))
            while cur.eat(','):
                items.append(_type(cur))
        cur.next(')')
        return Type('tuple', items)
    if t in ('option', 'seq', 'map'):
        cur.next('<')
        a = _type(cur)
        b = None
        if t == 'map':
            cur.next(',')
            b = _type(cur)
        cur.next('>')
        return Type('opt' if t == 'option' else t, a, b)
    if t in LEAVES:
        return Type('leaf', t)
    if t in ('struct', 'enum', '{', '}', ',', ':', '<', '>', ')'):
        raise LayoutError('这里不该出现 %r' % t)
    return Type('name', t)


def _fields(cur):
    """struct{...} → [(名字, Type)]，花括号已由调用方消费。"""
    out = []
    if cur.eat('}'):
        return out
    while True:
        name = cur.next()
        cur.next(':')
        out.append((name, _type(cur)))
        if cur.eat(','):
            continue
        cur.next('}')
        return out


def _variants(cur):
    """enum{...} → [(名字, 形状)]；形状 = ('unit',) | ('tuple',[T]) | ('struct',[(n,T)])"""
    out = []
    if cur.eat('}'):
        return out
    while True:
        name = cur.next()
        if cur.eat('?'):
            out.append((name, ('unknown',)))
        elif cur.eat('('):
            items = []
            if cur.peek() != ')':
                items.append(_type(cur))
                while cur.eat(','):
                    items.append(_type(cur))
            cur.next(')')
            out.append((name, ('tuple', items)))
        elif cur.eat('{'):
            out.append((name, ('struct', _fields(cur))))
        else:
            out.append((name, ('unit',)))
        if cur.eat(','):
            continue
        cur.next('}')
        return out


class Schema(object):
    """一张类型表：根类型 + 标签 → 形状。

    `source` 是原始文本（指纹就是它的 sha256，见 vera_schema.fingerprint）。
    """

    def __init__(self, text):
        self.text = text
        # 标签 → ('fields', [(字段, Type)]) | ('newtype', Type) | ('unit',)
        # ★newtype struct（`struct(u8)`）在 serde 里就是**透明**的：线上只有内层值，
        #   没有字段名也没有长度前缀。`struct` 单独出现 = 单元结构体，0 字节。
        self.structs = {}
        self.enums = {}            # 标签 → [(变体名, 形状)]
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise LayoutError('类型表是空的')
        self.root = lines[0].strip()
        if ' ' in self.root:
            raise LayoutError('首行应只有根类型名，读到 %r' % self.root)
        for ln in lines[1:]:
            self._parse_line(ln.strip())
        if self.root not in self.structs and self.root not in self.enums:
            raise LayoutError('类型表里没有根类型 %r' % self.root)
        self._check_refs()

    def _parse_line(self, line):
        cur = _Cursor(_split_line(line))
        name = cur.next()
        kw = cur.peek()
        if kw is None:
            raise LayoutError('容器行缺少形状：%r' % line[:60])
        cur.next()
        if kw == 'struct':
            if cur.eat('{'):
                self.structs[name] = ('fields', _fields(cur))
            elif cur.eat('('):
                inner = _type(cur)
                cur.next(')')
                self.structs[name] = ('newtype', inner)
            else:
                self.structs[name] = ('unit',)
        elif kw == 'enum':
            cur.next('{')
            self.enums[name] = _variants(cur)
        else:
            raise LayoutError('未知形状 %r：%r' % (kw, line[:60]))
        if cur.peek() is not None:
            raise LayoutError('行尾有多余内容：%r' % line[:60])

    def _check_refs(self):
        """所有引用都必须能解析 —— 否则走到一半才发现就晚了。"""
        missing = []

        def walk(t):
            if t.kind == 'name':
                if t.a not in self.structs and t.a not in self.enums:
                    missing.append(t.a)
            elif t.kind in ('opt', 'seq'):
                walk(t.a)
            elif t.kind == 'map':
                walk(t.a)
                walk(t.b)
            elif t.kind == 'tuple':
                for x in t.a:
                    walk(x)

        for shape in self.structs.values():
            if shape[0] == 'fields':
                for _n, t in shape[1]:
                    walk(t)
            elif shape[0] == 'newtype':
                walk(shape[1])
        for variants in self.enums.values():
            for _n, shape in variants:
                if shape[0] == 'tuple':
                    for t in shape[1]:
                        walk(t)
                elif shape[0] == 'struct':
                    for _f, t in shape[1]:
                        walk(t)
                elif shape[0] == 'unknown':
                    raise LayoutError('类型表里有未知变体（`?`）—— 这份表不能用')
        if missing:
            raise LayoutError('类型表引用了不存在的类型：%s' % ', '.join(sorted(set(missing))[:6]))

    # ---- 查询 ----
    def size_of_variant(self, label, index):
        variants = self.enums[label]
        if index >= len(variants):
            raise LayoutError('%s 没有第 %d 个变体（共 %d 个）' % (label, index, len(variants)))
        return variants[index]

    def show(self, depth=2):
        """把根类型摊开成人看的树（调试/CLI 用）。"""
        out = []

        def walk(t, indent, d, seen):
            pad = '  ' * indent
            if d > depth:
                out.append(pad + '…')
                return
            if t.kind == 'leaf':
                out.append('%s%s' % (pad, t.a))
            elif t.kind == 'opt':
                out.append(pad + 'option<')
                walk(t.a, indent + 1, d + 1, seen)
            elif t.kind == 'seq':
                out.append(pad + 'seq<')
                walk(t.a, indent + 1, d + 1, seen)
            elif t.kind == 'map':
                out.append(pad + 'map<')
                walk(t.a, indent + 1, d + 1, seen)
                walk(t.b, indent + 1, d + 1, seen)
            elif t.kind == 'tuple':
                out.append(pad + 'tuple(')
                for x in t.a:
                    walk(x, indent + 1, d + 1, seen)
            else:
                label = t.a
                out.append(pad + label)
                if label in seen:
                    out.append(pad + '  …（递归）')
                    return
                seen = seen | {label}
                if label in self.structs:
                    shape = self.structs[label]
                    if shape[0] == 'newtype':
                        out.append(pad + '  (newtype)')
                        walk(shape[1], indent + 2, d + 1, seen)
                    elif shape[0] == 'fields':
                        for fname, ft in shape[1]:
                            out.append('%s  %s:' % (pad, fname))
                            walk(ft, indent + 2, d + 1, seen)
                else:
                    for vname, shape in self.enums[label]:
                        tail = '' if shape[0] != 'unit' else '  (unit)'
                        out.append('%s  [%s]%s' % (pad, vname, tail))
                        if shape[0] == 'tuple':
                            for x in shape[1]:
                                walk(x, indent + 2, d + 1, seen)
                        elif shape[0] == 'struct':
                            for fname, ft in shape[1]:
                                out.append('%s    %s:' % (pad, fname))
                                walk(ft, indent + 3, d + 1, seen)

        walk(Type('name', self.root), 0, 0, frozenset())
        return '\n'.join(out)
