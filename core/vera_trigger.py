"""VERA20K 触发器复刻（新建一条触发并挂到标签上）。

★★ 存档里的四张表是一条链
    `definitions.trigger_types: seq<TriggerType>`   定义（id / 所属方 / 启用 / 事件 / 动作）
    `triggers: seq<opt<LiveTrigger>>`               与定义**按下标对齐**的存档期状态
                                                    （计时 / 完成数 / 启用 / 待发）
    `trigger_order: seq<u64>`                       遍历顺序（放的是定义下标）
    `tags: seq<opt<LiveTag>>`                       LiveTag.triggers 里放的就是"挂接关系"
    另有 `definitions.tag_types: seq<TagType>`（标签定义，`trigger: opt<u64>` 指主触发）。

    所以"新建一条触发"= 五处一起加，少一处就会错位或挂不上：
      ① trigger_types 追加定义；② triggers 追加对应的 Some(LiveTrigger)；
      ③ trigger_order 追加新下标；④ 目标标签的 LiveTag.triggers 追加新下标；
      ⑤ 若标签的 TagType.trigger 为空，顺手指过去。

★★ 复刻而不是凭空造
    事件与动作的结构（`RuntimeEvent` / `RuntimeAction`）带着类型编号和参数表，
    凭空造很容易造出引擎解析不了的东西；所以这里**复制一条现有触发**再改 id，
    默认**置为禁用**（`enabled=false`）—— 复制品带着同样的事件，若立刻启用会重复触发。
"""

import struct

import vera_edit
import vera_walk


def _trigger_types_path():
    return ['sim', 'trigger_runtime', 'definitions', 'trigger_types']


def _str_blob(text):
    raw = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    return struct.pack('<Q', len(raw)) + raw


def _read_str_at(sess, off):
    ln = struct.unpack_from('<Q', sess.buf, off)[0]
    return sess.buf[off + 8:off + 8 + ln].decode('utf-8'), off + 8 + ln


def _opt_u64_bytes(value):
    return b'\x00' if value is None else b'\x01' + struct.pack('<Q', int(value))


def _rewrite_opt_u64(raw, rel, old_present, value):
    """把 raw 里 位于 rel 的 `Option<u64>` 换成 value（None / 整数）。

    ★长度不同：None 占 1 字节，Some 占 9 字节。切片必须按**旧的**长度跳过旧值，
      否则会把旧 u64 留在原地（踩过：整份错位成 0x0101… 垃圾）。
    """
    old_len = 9 if old_present else 1
    return raw[:rel] + _opt_u64_bytes(value) + raw[rel + old_len:]


def trigger_ids(sess):
    """→ [(下标, 触发 ID)]，按定义表顺序。"""
    w = sess.walker
    out = []
    for idx, (_a, _b, start, _e) in enumerate(_elements(sess, _trigger_types_path())):
        tid, _o = _read_str_at(sess, start)
        out.append((idx, tid))
    return out


def _elements(sess, path):
    """→ [(元素起, 元素止, 值起, 值止)]，给"按下标拿原始字节"用。"""
    info = sess.walker.locate(path)
    t = info['type']
    o = info['start'] + 8
    out = []
    for _ in range(info['count']):
        a = o
        o = sess.walker._value(t.a, o, 1)
        out.append((a, o, a, o))
    return out


def _tag_rows(sess):
    """→ [(标签下标, TagType.id, TagType.name, 主触发下标 or None)]"""
    w = sess.walker
    path = ['sim', 'trigger_runtime', 'definitions', 'tag_types']
    info = w.locate(path)
    t = info['type']
    o = info['start'] + 8
    out = []
    for k in range(info['count']):
        f, o = w.struct_fields('TagType', o)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        tid, _o1 = _read_str_at(sess, m['id'][0])
        name, _o2 = _read_str_at(sess, m['name'][0])
        main = None
        if sess.buf[m['trigger'][0]]:
            main = struct.unpack_from('<Q', sess.buf, m['trigger'][0] + 1)[0]
        out.append((k, tid, name, main))
    return out


def _live_tag_triggers(sess, tag_index):
    path = ['sim', 'trigger_runtime', 'tags', tag_index, 'triggers']
    try:
        info = sess.walker.locate(path)
    except vera_walk.Desync:
        return None
    return [sess.walker.read_at(info['type'].a, o)[0]
            for o in _seq_offsets(sess, info)]


def _seq_offsets(sess, info):
    o = info['start'] + 8
    out = []
    for _ in range(info['count']):
        out.append(o)
        o = sess.walker._value(info['type'].a, o, 1)
    return out


def clone_trigger(sess, src_id, new_id=None, tag_index=None, enable=False):
    """复制一条触发 → (新下标, 新 ID)。

    `tag_index` 不给时，自动找"原触发挂着的那个标签"。
    """
    ids = trigger_ids(sess)
    src_idx = next((i for i, t in ids if t == src_id), None)
    if src_idx is None:
        raise ValueError('没有触发 %r（现有：%s）'
                         % (src_id, '、'.join(t for _i, t in ids) or '无'))
    taken = {t for _i, t in ids}
    if new_id is None:
        n = 2
        while '%s-%d' % (src_id, n) in taken:
            n += 1
        new_id = '%s-%d' % (src_id, n)
    elif new_id in taken:
        raise ValueError('触发 ID %r 已存在' % new_id)

    # 先确定要挂到哪个标签、这个标签当前的主触发（链头）是谁
    if tag_index is None:
        for k, _tid, _nm, main in _tag_rows(sess):
            got = _live_tag_triggers(sess, k)
            if main == src_idx or (got and src_idx in got):
                tag_index = k
                break
    old_head = None
    if tag_index is not None:
        for k, _tid, _nm, main in _tag_rows(sess):
            if k == tag_index:
                old_head = main
                break

    path = _trigger_types_path()
    elems = _elements(sess, path)
    a, b = elems[src_idx][0], elems[src_idx][1]
    raw = bytes(sess.buf[a:b])
    w = sess.walker
    fields, _e = w.struct_fields('TriggerType', a)
    m = {n: (x, y, t) for n, x, y, t in fields}
    # ★★`linked` 是"上一个触发"（引擎从 TagType.trigger 出发沿 linked 走，走完再反转，
    #   得到的正好是 Tag.triggers 的顺序）。不接进链，标签列表里就多一条链外触发：
    #   `Tag 0 has a Trigger outside its retained linked-type order` —— 直接拒载。
    #   注意顺序：**先**改 linked、**再**换 id。id 在 linked 前面，换了 id 长度会变，
    #   反过来做就会把 linked 写到别处（踩过一次，整份崩成 0x0101... 的垃圾）。
    new_raw = raw
    if old_head is not None:
        rel_l = m['linked'][0] - a
        new_raw = new_raw[:rel_l] + b'\x01' + struct.pack('<Q', old_head) + new_raw[rel_l + 1:]
    rel_a, rel_b = m['id'][0] - a, m['id'][1] - a
    new_raw = new_raw[:rel_a] + _str_blob(new_id) + new_raw[rel_b:]

    # ① 定义表追加
    n_def = sess.walker.locate(path)['count']
    vera_edit.insert_element(sess, path, n_def, new_raw, check=False)
    new_index = n_def

    # ② 状态表追加 Some(LiveTrigger)
    lt = (struct.pack('<Q', new_index) +      # type_index
          struct.pack('<i', 0) + struct.pack('<i', 0) +   # timer: start_frame, duration
          struct.pack('<I', 0) +              # completed
          b'\x00' +                           # retained_house = None
          bytes([1 if enable else 0]) +       # enabled
          b'\x00')                            # pending
    n_live = sess.walker.locate(['sim', 'trigger_runtime', 'triggers'])['count']
    if n_live != n_def:
        raise ValueError('触发定义表与状态表长度不一致（%d / %d），这份档不对劲'
                         % (n_def, n_live))
    vera_edit.insert_element(sess, ['sim', 'trigger_runtime', 'triggers'], n_live,
                             b'\x01' + lt, check=False)

    # ③ 遍历顺序
    n_order = sess.walker.locate(['sim', 'trigger_runtime', 'trigger_order'])['count']
    vera_edit.insert_element(sess, ['sim', 'trigger_runtime', 'trigger_order'], n_order,
                             struct.pack('<Q', new_index), check=False)

    # ④ 挂接：标签主触发指向新触发（链头前移），再把新下标追加到 LiveTag.triggers
    if tag_index is not None:
        _set_tag_main(sess, tag_index, new_index)
        got = _live_tag_triggers(sess, tag_index)
        if got is None:
            raise ValueError('标签 %d 在 tags 里是空的（None）' % tag_index)
        path_t = ['sim', 'trigger_runtime', 'tags', tag_index, 'triggers']
        vera_edit.insert_element(sess, path_t, len(got), struct.pack('<Q', new_index),
                                 check=False)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '复刻触发后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_index, new_id


def _set_tag_main(sess, tag_index, new_index):
    """把标签的主触发改成 new_index（None = 没有主触发）。长度会变，统一整条重写。"""
    path = ['sim', 'trigger_runtime', 'definitions', 'tag_types']
    info = sess.walker.locate(path)
    o = info['start'] + 8
    for k in range(info['count']):
        f, o = sess.walker.struct_fields('TagType', o)
        if k != tag_index:
            continue
        m = {n: (x, y, tt) for n, x, y, tt in f}
        off = m['trigger'][0]
        present = bool(sess.buf[off])
        cur = struct.unpack_from('<Q', sess.buf, off + 1)[0] if present else None
        if cur == new_index:
            return True
        elems = _elements(sess, path)
        a, b = elems[tag_index][0], elems[tag_index][1]
        new_raw = _rewrite_opt_u64(bytes(sess.buf[a:b]), off - a, present, new_index)
        vera_edit.remove_element(sess, path, tag_index, check=False)
        vera_edit.insert_element(sess, path, tag_index, new_raw, check=False)
        return True
    return False


def validate(sess):
    """复刻一遍引擎载入时的触发一致性校验 → 问题列表（空 = 通过）。"""
    problems = []
    ids = [t for _i, t in trigger_ids(sess)]
    rows = _tag_rows(sess)

    def order_values(path):
        info = sess.walker.locate(path)
        o = info['start'] + 8
        out = []
        for _ in range(info['count']):
            out.append(struct.unpack_from('<Q', sess.buf, o)[0])
            o = sess.walker._value(info['type'].a, o, 1)
        return out

    t_order = order_values(['sim', 'trigger_runtime', 'trigger_order'])
    tag_order = order_values(['sim', 'trigger_runtime', 'tag_order'])
    live_trigs = _live_aligned(sess, 'triggers')
    live_tags = _live_aligned(sess, 'tags')
    if sorted(t_order) != sorted(i for i, v in enumerate(live_trigs) if v):
        problems.append('trigger_order 与实际存活的触发不一致（引擎会拒载）')
    if sorted(tag_order) != sorted(i for i, v in enumerate(live_tags) if v):
        problems.append('tag_order 与实际存活的标签不一致（引擎会拒载）')

    owners = {}
    for k, _tid, _nm, main in rows:
        chain = []
        seen = set()
        nxt = main
        while nxt is not None and nxt < len(ids) and nxt not in seen:
            seen.add(nxt)
            chain.append(nxt)
            nxt = _linked_of(sess, nxt)
        chain.reverse()
        got = _live_tag_triggers(sess, k)
        if got is None:
            continue
        remain = list(chain)
        for trg in got:
            if trg >= len(live_trigs) or not live_trigs[trg]:
                problems.append('标签 %d 挂着不存在的触发 %d' % (k, trg))
                continue
            if trg in owners:
                problems.append('触发 %d 同时挂在标签 %d 和 %d 上' % (trg, owners[trg], k))
            owners[trg] = k
            pos = remain.index(trg) if trg in remain else None
            if pos is None:
                problems.append('标签 %d 的触发 %d 不在 linked 链里（引擎会拒载：'
                                'outside its retained linked-type order）' % (k, trg))
                continue
            remain = remain[pos + 1:]
    return problems


def _linked_of(sess, idx):
    w = sess.walker
    path = _trigger_types_path()
    info = w.locate(path)
    o = info['start'] + 8
    for k in range(info['count']):
        f, o = w.struct_fields('TriggerType', o)
        if k != idx:
            continue
        m = {n: (a, b, t) for n, a, b, t in f}
        off = m['linked'][0]
        if not sess.buf[off]:
            return None
        return struct.unpack_from('<Q', sess.buf, off + 1)[0]
    return None


def _live_aligned(sess, field):
    info = sess.walker.locate(['sim', 'trigger_runtime', field])
    o = info['start'] + 8
    out = []
    for _ in range(info['count']):
        tag = sess.buf[o]
        out.append(tag == 1)
        o = sess.walker._value(info['type'].a, o, 1)
    return out


# ---------------- 事件 / 动作 的增删 ----------------
def _def_path(idx, rest):
    return ['sim', 'trigger_runtime', 'definitions', 'trigger_types', idx] + list(rest)


def _event_bytes(kind, value, type_name=None, team_name=None):
    """RuntimeEvent 的线上字节：condition{kind:i32,value:i32,type_name:opt<str>,team_name:opt<str>}
    + retained_house: opt<InternedId>。"""
    out = struct.pack('<ii', int(kind), int(value))
    out += (b'\x01' + _str_blob(type_name)) if type_name else b'\x00'
    out += (b'\x01' + _str_blob(team_name)) if team_name else b'\x00'
    return out + b'\x00'


def _action_bytes(kind, params, waypoint=None, ref=None, value=None):
    """RuntimeAction 的线上字节：entry{kind,params:seq<str>,waypoint_index:opt<u32>}
    + reference: opt<DefinitionReference> + value: opt<i32> + sound: opt<SoundReference>。"""
    out = struct.pack('<i', int(kind))
    out += struct.pack('<Q', len(params))
    for p in params:
        out += _str_blob(p)
    out += (b'\x01' + struct.pack('<I', int(waypoint))) if waypoint is not None else b'\x00'
    return out + b'\x00' + b'\x00' + b'\x00'


def add_event(sess, trig, kind, value=0):
    """给触发追加一个事件（kind = 原版 TriggerEventType 编号）。"""
    path = _def_path(trig['index'], ['events'])
    n = sess.walker.locate(path)['count']
    vera_edit.insert_element(sess, path, n, _event_bytes(kind, value), check=False)
    return n


def remove_event(sess, trig, i):
    path = _def_path(trig['index'], ['events'])
    n = sess.walker.locate(path)['count']
    if not (0 <= i < n):
        raise ValueError('事件下标 %d 越界（共 %d 个）' % (i, n))
    vera_edit.remove_element(sess, path, i, check=False)


def add_action(sess, trig, kind, params=None, waypoint=None):
    """给触发追加一个动作（kind = 原版 ActionType 编号；params 是字符串列表）。"""
    path = _def_path(trig['index'], ['actions'])
    n = sess.walker.locate(path)['count']
    vera_edit.insert_element(sess, path, n,
                             _action_bytes(kind, list(params or []), waypoint), check=False)
    return n


def remove_action(sess, trig, i):
    path = _def_path(trig['index'], ['actions'])
    n = sess.walker.locate(path)['count']
    if not (0 <= i < n):
        raise ValueError('动作下标 %d 越界（共 %d 个）' % (i, n))
    vera_edit.remove_element(sess, path, i, check=False)


# ---------------- 删除一条触发（要把所有下标引用一起挪） ----------------
def _read_u64_seq(sess, path):
    info = sess.walker.locate(path)
    o = info['start'] + 8
    out = []
    for _ in range(info['count']):
        out.append(struct.unpack_from('<Q', sess.buf, o)[0])
        o = sess.walker._value(info['type'].a, o, 1)
    return out


def _write_u64_seq(sess, path, values):
    """把一个 seq<u64> 的元素全换掉（数量不变）。"""
    info = sess.walker.locate(path)
    o = info['start'] + 8
    buf = bytearray(sess.buf)
    for v in values:
        struct.pack_into('<Q', buf, o, int(v))
        o += 8
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def _set_linked(sess, idx, value):
    """改某个 TriggerType 的 linked。None↔Some 会变长，所以统一走"整条元素重写"。"""
    w = sess.walker
    path = _trigger_types_path()
    info = w.locate(path)
    o = info['start'] + 8
    for k in range(info['count']):
        f, o = w.struct_fields('TriggerType', o)
        if k != idx:
            continue
        m = {n: (a, b, t) for n, a, b, t in f}
        off = m['linked'][0]
        present = bool(sess.buf[off])
        cur = struct.unpack_from('<Q', sess.buf, off + 1)[0] if present else None
        if cur == value:
            return
        elems = _elements(sess, path)
        a, b = elems[idx][0], elems[idx][1]
        rel = off - a
        new_raw = _rewrite_opt_u64(bytes(sess.buf[a:b]), rel, present, value)
        vera_edit.remove_element(sess, path, idx, check=False)
        vera_edit.insert_element(sess, path, idx, new_raw, check=False)
        return


def delete_trigger(sess, trig_index):
    """删掉一条触发：定义 / 状态 / 顺序 / 标签挂接 / 链指针 全部收拾干净。

    ★难点是**下标会移位**：删掉第 k 条后，所有 > k 的下标都要 -1。
      引用下标的地方共五处：LiveTrigger.type_index、trigger_order、
      Tag.triggers、TriggerType.linked、TagType.trigger。
    """
    ids = trigger_ids(sess)
    if not (0 <= trig_index < len(ids)):
        raise ValueError('触发下标越界')
    owner_tag = None
    for k, _tid, _nm, main in _tag_rows(sess):
        got = _live_tag_triggers(sess, k) or []
        if trig_index in got or main == trig_index:
            owner_tag = k
            break

    # ① 先把链指针接好（此时下标还没移位）
    prev = _linked_of(sess, trig_index)
    for k, _tid, _nm, main in _tag_rows(sess):
        if main == trig_index:
            _set_tag_main(sess, k, prev)
    for other, _tid in trigger_ids(sess):
        if other != trig_index and _linked_of(sess, other) == trig_index:
            _set_linked(sess, other, prev)

    # ② 三张表各删一条（trigger_order / 标签挂接按"值等于它的那一项"删）
    path_ord = ['sim', 'trigger_runtime', 'trigger_order']
    ord_vals = _read_u64_seq(sess, path_ord)
    if trig_index in ord_vals:
        vera_edit.remove_element(sess, path_ord, ord_vals.index(trig_index), check=False)
    if owner_tag is not None:
        path_t = ['sim', 'trigger_runtime', 'tags', owner_tag, 'triggers']
        got = _read_u64_seq(sess, path_t)
        if trig_index in got:
            vera_edit.remove_element(sess, path_t, got.index(trig_index), check=False)
    vera_edit.remove_element(sess, ['sim', 'trigger_runtime', 'triggers'], trig_index,
                             check=False)
    vera_edit.remove_element(sess, _trigger_types_path(), trig_index, check=False)

    # ③ 剩下所有 > 被删下标 的引用 -1
    for other, _tid in trigger_ids(sess):
        v = _linked_of(sess, other)
        if v is not None and v > trig_index:
            _set_linked(sess, other, v - 1)
    for k, _tid, _nm, main in _tag_rows(sess):
        if main is not None and main > trig_index:
            _set_tag_main(sess, k, main - 1)
    for path in (path_ord,
                 ['sim', 'trigger_runtime', 'tags', owner_tag, 'triggers']
                 if owner_tag is not None else None):
        if path is None:
            continue
        vals = _read_u64_seq(sess, path)
        _write_u64_seq(sess, path, [v - 1 if v > trig_index else v for v in vals])

    # LiveTrigger.type_index
    n_live = sess.walker.locate(['sim', 'trigger_runtime', 'triggers'])['count']
    for i in range(n_live):
        w = sess.walker
        info = w.locate(['sim', 'trigger_runtime', 'triggers', i])
        f, _e = w.struct_fields('LiveTrigger', info['start'] + 1)
        m = {n: (a, b, t) for n, a, b, t in f}
        cur = struct.unpack_from('<Q', sess.buf, m['type_index'][0])[0]
        if cur > trig_index:
            buf = bytearray(sess.buf)
            struct.pack_into('<Q', buf, m['type_index'][0], cur - 1)
            sess.buf = bytes(buf)
            sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return trig_index


def _opt_u32_bytes(value):
    return b'\x00' if value is None else b'\x01' + struct.pack('<I', int(value))


def set_action_waypoint(sess, trig, action_index, waypoint):
    """改动作的路径点（`ActionEntry.waypoint_index: opt<u32>`）。

    None ↔ 数字 长度不同（1 ↔ 5 字节），所以整条动作元素重写。
    """
    path = _def_path(trig['index'], ['actions'])
    info = sess.walker.locate(path)
    t = info['type']
    o = info['start'] + 8
    for k in range(info['count']):
        start = o
        o = sess.walker._value(t.a, o, 1)
        if k != action_index:
            continue
        f, _e = sess.walker.struct_fields('RuntimeAction', start)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        ef, _e2 = sess.walker.struct_fields('ActionEntry', m['entry'][0])
        em = {n: (a, b, tt) for n, a, b, tt in ef}
        off = em['waypoint_index'][0]
        present = bool(sess.buf[off])
        cur = struct.unpack_from('<I', sess.buf, off + 1)[0] if present else None
        if cur == waypoint:
            return
        raw = bytes(sess.buf[start:o])
        rel = off - start
        old_len = 5 if present else 1
        new_raw = raw[:rel] + _opt_u32_bytes(waypoint) + raw[rel + old_len:]
        vera_edit.remove_element(sess, path, action_index, check=False)
        vera_edit.insert_element(sess, path, action_index, new_raw, check=False)
        return
    raise ValueError('动作下标 %d 越界' % action_index)
