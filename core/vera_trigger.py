# -*- coding: utf-8 -*-
"""VERA20K 触发器：读全表、复刻、新建标签、删触发、改事件/动作、分类注册表。

★★★ 四张表 + 两条索引线（**别再把它们当成按下标对齐**）
    定义侧（下标是 Type 索引，`linked` / `TagType.trigger` 用的是它）：
      `definitions.trigger_types: seq<TriggerType>`   触发定义（id/所属方/启用/事件/动作/linked）
      `definitions.tag_types:     seq<TagType>`       标签定义（id/name/repeat/trigger）
    实例侧（下标是 Live 索引，`trigger_order` / `LiveTag.triggers` 用的是它）：
      `triggers: seq<opt<LiveTrigger>>`  存活触发，`type_index` 指回定义
      `tags:     seq<opt<LiveTag>>`      存活标签，`type_index` 指回标签定义
      `trigger_order / tag_order: seq<u64>`  存活实例的遍历顺序

    ★★2026-12-05 实测打脸：ALL01UMD 只有 1 条，看起来"定义表与实例表一一对齐"；
      换到 85MB 那份（SOV01UMD）就是 **253 个定义 / 240 个实例**，而且实例顺序
      是乱序（HashMap 迭代序）——`triggers[0].type_index == 100`，不是 0。
      ⇒ 任何"同下标同一条"的假设都会写错地方（旧版 clone/delete 就有这个病，
        只是样本太薄没暴露）。改之前先看这份注释。

★★ 新增一条触发 = 三处（定义/实例/顺序）；新增一个标签 = 三处（标签定义/标签实例/顺序）
    外加"挂接"：`LiveTag.triggers` 追加 Live 索引、`TagType.trigger` 指向 Type 索引。
    少一处就拒载或挂不上（实测错误串：
    `Tag 0 has a Trigger outside its retained linked-type order`）。

★★ 复刻而不是凭空造
    事件与动作的结构（`RuntimeEvent` / `RuntimeAction`）带着类型编号和参数表，
    凭空造很容易造出引擎解析不了的东西；所以复刻走"复制一条现有触发再改 id"，
    默认**置为禁用** —— 复制品带着同样的事件，若立刻启用会重复触发。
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
import vera_walk

_STR_LEAF = None


def _ensure_str_leaf():
    """`read_at` 只吃 `vera_layout.Type`；这里缓存一个 str 叶子。"""
    global _STR_LEAF
    if _STR_LEAF is None:
        from vera_layout import Type
        _STR_LEAF = Type('leaf', 'str')
    return _STR_LEAF


def _trigger_types_path():
    return ['sim', 'trigger_runtime', 'definitions', 'trigger_types']


def _tag_types_path():
    return ['sim', 'trigger_runtime', 'definitions', 'tag_types']


def _rt(*rest):
    return ['sim', 'trigger_runtime'] + list(rest)


def _str_blob(text):
    raw = text.encode('utf-8') if isinstance(text, str) else bytes(text)
    return struct.pack('<Q', len(raw)) + raw


def _def_of_live(sc, live_index):
    """存活实例下标 → 标签定义（`tag_types` 那条 dict）。"""
    if not (0 <= live_index < len(sc['tags'])) or sc['tags'][live_index] is None:
        raise ValueError('标签实例 %r 不存在' % (live_index,))
    ti = sc['tags'][live_index]['type_index']
    if ti >= len(sc['tag_types']):
        raise ValueError('标签实例 %r 的 type_index=%r 越界（数据本身有问题）'
                         % (live_index, ti))
    return sc['tag_types'][ti]


def _read_str_at(sess, off):
    ln = struct.unpack_from('<Q', sess.buf, off)[0]
    return sess.buf[off + 8:off + 8 + ln].decode('utf-8'), off + 8 + ln


def _opt_u64_bytes(value):
    return b'\x00' if value is None else b'\x01' + struct.pack('<Q', int(value))


def _opt_u32_bytes(value):
    return b'\x00' if value is None else b'\x01' + struct.pack('<I', int(value))


def _rewrite_opt_u64(raw, rel, old_present, value):
    """把 raw 里 位于 rel 的 `Option<u64>` 换成 value（None / 整数）。

    ★长度不同：None 占 1 字节，Some 占 9 字节。切片必须按**旧的**长度跳过旧值，
      否则会把旧 u64 留在原地（踩过：整份错位成 0x0101… 垃圾）。
    """
    old_len = 9 if old_present else 1
    return raw[:rel] + _opt_u64_bytes(value) + raw[rel + old_len:]


def _u64(buf, off):
    return struct.unpack_from('<Q', buf, off)[0]


def _poke(sess, patches):
    """按 (偏移, 原始字节) 原位改写，改完重建走查器。长度不能变。"""
    buf = bytearray(sess.buf)
    for off, raw in patches:
        buf[off:off + len(raw)] = raw
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def verify_all(sess, what):
    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '%s后长度对不上（%d / %d）'
                               % (what, end, len(sess.buf)))
    return end


# ============================================================================
# 一趟读完（★性能：85MB 档上一次 locate 要好几秒，逐项 locate 就是 O(n²)）
# ============================================================================
def scan(sess):
    """一次 `resolve` 之后顺序读完 → dict。

    triggers      [{index(定义下标),id,owner,linked,enabled,difficulty,transfer,
                    events:[(kind,value)],actions:[(kind,params,waypoint)],
                    start,end,linked_off}]
    tag_types     [{index,id,name,repeat,trigger,start,end,trigger_off}]
    tags          [{index(实例下标),type_index,triggers,refs,cell,pending,guard,
                    start,end,triggers_off,type_index_off,triggers_count} or None]
    live_triggers [{type_index,completed,enabled,pending,type_index_off} or None]
    tag_order / trigger_order / logic_tags / map_tags   [int]
    house_tags    [(interner_id, [tag_live_index])]
    teams         [str]
    """
    w = sess.walker
    buf = sess.buf
    rt_off, _e, _t = w.resolve(['sim', 'trigger_runtime'])
    tf, _o = w.struct_fields('TriggerRuntime', rt_off)
    fm = {f: (a, b, t) for f, a, b, t in tf}
    df, _o2 = w.struct_fields('RuntimeDefinitions', fm['definitions'][0])
    dm = {f: (a, b, t) for f, a, b, t in df}
    out = {}

    # ---- team_types（seq<str>）----
    ts, _te, ts_t = dm['team_types']
    n = _u64(buf, ts)
    o = ts + 8
    teams = []
    for _ in range(n):
        s, o = w.read_at(ts_t.a, o)
        teams.append(s)
    out['teams'] = teams

    # ---- trigger_types（定义）----
    tt_off, _tt_e, tt_t = dm['trigger_types']
    n = _u64(buf, tt_off)
    o = tt_off + 8
    trigs = []
    for i in range(n):
        st = o
        f, o = w.struct_fields('TriggerType', o)
        m = {x: (a, b, t) for x, a, b, t in f}
        tid, _ = _read_str_at(sess, m['id'][0])
        owner = _read_str_at(sess, m['owner'][0] + 1)[0] if buf[m['owner'][0]] else None
        linked = _u64(buf, m['linked'][0] + 1) if buf[m['linked'][0]] else None
        ev_off = m['events'][0]
        nev = _u64(buf, ev_off)
        eo = ev_off + 8
        evs = []
        for _j in range(nev):
            ef, eo = w.struct_fields('RuntimeEvent', eo)
            em = {x: (a, b, t) for x, a, b, t in ef}
            cf, _ce = w.struct_fields('EventCondition', em['condition'][0])
            cm = {x: (a, b, t) for x, a, b, t in cf}
            evs.append((struct.unpack_from('<i', buf, cm['kind'][0])[0],
                        struct.unpack_from('<i', buf, cm['value'][0])[0]))
        ac_off = m['actions'][0]
        nac = _u64(buf, ac_off)
        ao = ac_off + 8
        acs = []
        leaf = _ensure_str_leaf()
        for _j in range(nac):
            af, ao = w.struct_fields('RuntimeAction', ao)
            am = {x: (a, b, t) for x, a, b, t in af}
            enf, _ae = w.struct_fields('ActionEntry', am['entry'][0])
            em = {x: (a, b, t) for x, a, b, t in enf}
            kind = struct.unpack_from('<i', buf, em['kind'][0])[0]
            pc = _u64(buf, em['params'][0])
            po = em['params'][0] + 8
            ps = []
            for _k in range(pc):
                sv, po = w.read_at(leaf, po)
                ps.append(sv)
            w_off = em['waypoint_index'][0]
            wp = struct.unpack_from('<I', buf, w_off + 1)[0] if buf[w_off] else None
            acs.append((kind, ps, wp))
        trigs.append({'index': i, 'id': tid, 'owner': owner, 'linked': linked,
                      'enabled': bool(buf[m['enabled'][0]]),
                      'difficulty': tuple(buf[m['difficulty'][0]:m['difficulty'][0] + 3]),
                      'transfer': bool(buf[m['transfer_on_capture'][0]]),
                      'events': evs, 'actions': acs,
                      'start': st, 'end': o, 'linked_off': m['linked'][0]})
    out['triggers'] = trigs
    tt_end = o

    # ---- tag_types（标签定义）----
    g_off, _g_e, g_t = dm['tag_types']
    n = _u64(buf, g_off)
    o = g_off + 8
    tags_def = []
    for i in range(n):
        st = o
        f, o = w.struct_fields('TagType', o)
        m = {x: (a, b, t) for x, a, b, t in f}
        tid, _ = _read_str_at(sess, m['id'][0])
        name, _ = _read_str_at(sess, m['name'][0])
        tags_def.append({'index': i, 'id': tid, 'name': name,
                         'repeat': struct.unpack_from('<i', buf, m['repeat'][0])[0],
                         'trigger': (_u64(buf, m['trigger'][0] + 1)
                                     if buf[m['trigger'][0]] else None),
                         'start': st, 'end': o, 'trigger_off': m['trigger'][0]})
    out['tag_types'] = tags_def
    g_end = o

    # ---- tags（活性标签，opt<LiveTag>）----
    l_off, _l_e, l_t = fm['tags']
    n = _u64(buf, l_off)
    o = l_off + 8
    live = []
    for i in range(n):
        st = o
        present = buf[st]
        o = w._value(l_t.a, o, 1)
        if not present:
            live.append(None)
            continue
        f, _le = w.struct_fields('LiveTag', st + 1)
        m = {x: (a, b, t) for x, a, b, t in f}
        tc = _u64(buf, m['triggers'][0])
        to = m['triggers'][0] + 8
        trg = [_u64(buf, to + 8 * k) for k in range(tc)]
        live.append({'index': i, 'type_index': _u64(buf, m['type_index'][0]),
                     'triggers': trg,
                     'refs': struct.unpack_from('<i', buf, m['refs'][0])[0],
                     'cell': struct.unpack_from('<hh', buf, m['attached_cell'][0]),
                     'pending': bool(buf[m['pending'][0]]),
                     'guard': bool(buf[m['dispatch_guard'][0]]),
                     'start': st, 'end': o,
                     'triggers_off': m['triggers'][0],
                     'type_index_off': m['type_index'][0]})
    out['tags'] = live
    l_end = o

    # ---- triggers（活性触发，opt<LiveTrigger>）----
    tr_off, _tr_e, tr_t = fm['triggers']
    n2 = _u64(buf, tr_off)
    o = tr_off + 8
    live_trig = []
    for _i in range(n2):
        st = o
        present = buf[st]
        o = w._value(tr_t.a, o, 1)
        if not present:
            live_trig.append(None)
            continue
        f, _le = w.struct_fields('LiveTrigger', st + 1)
        m = {x: (a, b, t) for x, a, b, t in f}
        live_trig.append({'type_index': _u64(buf, m['type_index'][0]),
                          'completed': struct.unpack_from('<I', buf, m['completed'][0])[0],
                          'enabled': bool(buf[m['enabled'][0]]),
                          'pending': bool(buf[m['pending'][0]]),
                          'start': st, 'end': o,
                          'type_index_off': m['type_index'][0]})
    out['live_triggers'] = live_trig
    tr_end = o
    out['triggers_seq_off'] = tr_off
    out['tags_seq_off'] = l_off
    out['trigger_types_seq_off'] = tt_off
    out['tag_types_seq_off'] = g_off
    # 各 seq 的"末尾"（追加元素就插在这里；一次拼接多处追加要靠它，见 _append_many）
    out['trigger_types_end'] = tt_end
    out['tag_types_end'] = g_end
    out['triggers_end'] = tr_end
    out['tags_end'] = l_end

    # ---- 顺序表 + 三张注册表 ----
    def u64seq(field):
        s, _e2, t = fm[field]
        c = _u64(buf, s)
        oo = s + 8
        vals = []
        for _ in range(c):
            vals.append(_u64(buf, oo))
            oo = w._value(t.a, oo, 1)
        return vals

    out['tag_order'] = u64seq('tag_order')
    out['trigger_order'] = u64seq('trigger_order')
    out['logic_tags'] = u64seq('logic_tags')
    out['map_tags'] = u64seq('map_tags')
    out['tag_order_off'] = fm['tag_order'][0]
    out['trigger_order_off'] = fm['trigger_order'][0]

    h_off, _h_e, h_t = fm['house_tags']
    c = _u64(buf, h_off)
    oo = h_off + 8
    house = []
    for _ in range(c):
        hid = struct.unpack_from('<I', buf, oo)[0]
        oo += 4
        sc = _u64(buf, oo)
        vals = [_u64(buf, oo + 8 + 8 * k) for k in range(sc)]
        oo = w._value(h_t.b, oo, 1)
        house.append((hid, vals))
    out['house_tags'] = house
    return out


# ============================================================================
# 兼容旧接口（内部都走 scan，避免逐项 locate）
# ============================================================================
def trigger_ids(sess, sc=None):
    """→ [(定义下标, 触发 ID)]。"""
    sc = sc or scan(sess)
    return [(t['index'], t['id']) for t in sc['triggers']]


def tag_rows(sess, sc=None):
    """→ [(标签定义下标, id, name, 主触发定义下标 or None)]。"""
    sc = sc or scan(sess)
    return [(t['index'], t['id'], t['name'], t['trigger']) for t in sc['tag_types']]


_tag_rows = tag_rows          # 旧名


def type_of_live(sc, live_index):
    """Live 下标 → 定义下标（越界/空 → None）。"""
    if not (0 <= live_index < len(sc['live_triggers'])):
        return None
    lv = sc['live_triggers'][live_index]
    return lv['type_index'] if lv else None


def trigger_index_of(sess, trig_id, sc=None):
    """按 ID 找**定义**下标。"""
    sc = sc or scan(sess)
    for t in sc['triggers']:
        if t['id'] == trig_id:
            return t['index']
    return None


def tag_chain(sc, start):
    """从某个定义下标出发沿 linked 走出链（未反转：从链头到链尾）。"""
    chain = []
    seen = set()
    nxt = start
    while nxt is not None and 0 <= nxt < len(sc['triggers']) and nxt not in seen:
        seen.add(nxt)
        chain.append(nxt)
        nxt = sc['triggers'][nxt]['linked']
    return chain


# ============================================================================
# 分类（引擎 `definitions.rs::classification` 的 Python 复刻）
#
# ★★为什么必须复刻：`logic_tags` / `map_tags` / `house_tags` 三张表**不是**看标签
#   ID 前缀定的，而是把「标签主触发沿 linked 走出的整条链」里所有事件/动作的分类位
#   并起来。位 1=？, 2=附着对象, 4=地图, 8=麾下阵营, 16=逻辑（每帧轮询）。
#   引擎载入时 `classified=true` 就直接用存档里的表，**不会**自己重算 ⇒
#   我们改了事件/动作就必须自己把表同步好，否则"加了流逝时间事件但标签不进
#   logic_tags" ⇒ 永不触发。
#   实测：4 份档（含 253 定义 / 85MB 那份）三张表与复刻结果**逐项一致**。
# ============================================================================
EV_FLAG_1 = frozenset((0, 1, 4, 8, 24, 25, 26, 31, 53, 54, 59))
EV_FLAG_2 = frozenset((0, 1, 2, 4, 6, 7, 8, 29, 33, 34, 35, 38, 39, 40, 41, 42,
                       43, 44, 48, 49))
EV_FLAG_4 = frozenset((8, 24))
EV_FLAG_8 = frozenset((3, 5, 8, 9, 10, 11, 12, 15, 16, 17, 18, 19, 20, 21, 22,
                       30, 32, 52, 55, 56, 57, 58))
EV_FLAG_16 = frozenset((8, 13, 14, 23, 27, 28, 36, 37, 45, 46, 47, 50, 51, 60, 61))
ACT_FLAG_2 = frozenset((14, 32, 60, 61, 62, 91, 111))

# Ares 会把一部分事件改判（`TEventExt::GetFlags`），只有判定 Ares 平台时才用
ARES_EV_2 = frozenset(list(range(62, 75)) + [79, 80, 83, 84])
ARES_EV_8 = frozenset(list(range(75, 79)) + [81, 82, 85, 87, 88])
ARES_EV_16 = frozenset((86,))
ARES_ACT_2 = frozenset((147, 149))


def event_flags(kind, ares=False):
    if ares:
        if kind in ARES_EV_2:
            return 2
        if kind in ARES_EV_8:
            return 8
        if kind in ARES_EV_16:
            return 16
    f = 0
    if kind in EV_FLAG_1:
        f |= 1
    if kind in EV_FLAG_2:
        f |= 2
    if kind in EV_FLAG_4:
        f |= 4
    if kind in EV_FLAG_8:
        f |= 8
    if kind in EV_FLAG_16:
        f |= 16
    return f


def action_flags(kind, ares=False):
    if ares and kind in ARES_ACT_2:
        return 2
    return 2 if kind in ACT_FLAG_2 else 0


def chain_flags(sc, start, ares=False):
    """从某个**定义**下标出发沿 linked 走 → 分类位（引擎 classification 内核）。"""
    flags = 0
    for idx in tag_chain(sc, start):
        t = sc['triggers'][idx]
        for kind, _v in t['events']:
            flags |= event_flags(kind, ares)
        for kind, _p, _w in t['actions']:
            flags |= action_flags(kind, ares)
    return flags


def tag_flags(sc, ares=False):
    """→ [每个 **LiveTag 下标** 的分类位]（None 记 0）。

    ★注册表里放的是 LiveTag 下标，不是 TagType 下标 —— 要经 `tags[i].type_index`
      换算（2026-12-05 第一次写探针时就踩过：数量对得上、集合全错）。
    """
    per_type = [chain_flags(sc, t['trigger'], ares) for t in sc['tag_types']]
    out = []
    for lv in sc['tags']:
        if not lv or lv['type_index'] >= len(per_type):
            out.append(0)
        else:
            out.append(per_type[lv['type_index']])
    return out


def house_ids(sess):
    """→ {小写阵营名: InternedId}（`HouseState.name` 那个 id）。"""
    out = {}
    try:
        for h in vera_edit.houses(sess):
            out[h['name'].lower()] = h['name_id']
            out[h['short'].lower()] = h['name_id']
    except Exception:                                      # noqa: BLE001
        _swallow()
    return out


def _tag_owner(sc, tag_index):
    lv = sc['tags'][tag_index]
    if not lv or lv['type_index'] >= len(sc['tag_types']):
        return None
    main = sc['tag_types'][lv['type_index']]['trigger']
    if main is None or main >= len(sc['triggers']):
        return None
    return sc['triggers'][main]['owner']


def _same_members(a, b):
    """集合相同（**不看顺序**）—— 注册表顺序引擎不管，硬按升序重写只会平白改字节。"""
    return len(a) == len(b) and set(a) == set(b)


def _keep_order(old, want):
    """保持原有顺序，只把新增的按升序补在后面 —— 尽量少动字节。"""
    ws = set(want)
    out = [v for v in old if v in ws]
    seen = set(out)
    for v in want:
        if v not in seen:
            out.append(v)
            seen.add(v)
    return out


def _replace_u64_seq(sess, path, values):
    """整个 seq<u64> 换掉（一次拼接；元素个数变化但**祖先**计数不用动）。"""
    w = sess.walker
    off, end, t = w.resolve(path)
    if t.kind != 'seq':
        raise ValueError('%s 不是 seq' % '.'.join(map(str, path)))
    body = struct.pack('<Q', len(values)) + b''.join(struct.pack('<Q', int(v))
                                                    for v in values)
    buf = bytes(sess.buf[:off]) + body + bytes(sess.buf[end:])
    sess.buf = buf
    sess.walker = vera_walk.Walker(sess.schema, buf)


def _replace_house_tags(sess, rows):
    """整个 `map<InternedId, seq<u64>>` 换掉。"""
    w = sess.walker
    off, end, t = w.resolve(_rt('house_tags'))
    if t.kind != 'map':
        raise ValueError('house_tags 不是 map')
    body = struct.pack('<Q', len(rows))
    for hid, vals in rows:
        body += struct.pack('<I', int(hid))
        body += struct.pack('<Q', len(vals))
        body += b''.join(struct.pack('<Q', int(v)) for v in vals)
    buf = bytes(sess.buf[:off]) + body + bytes(sess.buf[end:])
    sess.buf = buf
    sess.walker = vera_walk.Walker(sess.schema, buf)


def ensure_registry(sess, ares=False):
    """按分类重算 `logic_tags` / `map_tags` / `house_tags` → 变更描述列表。

    空列表 = 本来就和引擎算的一致（对已有存档通常是这样，4 份样本实测全 OK）。
    ★只在真的不一致时才动字节，避免把好档写坏。
    """
    sc = scan(sess)
    fl = tag_flags(sc, ares)
    live_n = len(sc['tags'])
    changes = []

    want_logic = [i for i in range(live_n) if fl[i] & 16]
    if not _same_members(sc['logic_tags'], want_logic):
        order = _keep_order(sc['logic_tags'], want_logic)
        _replace_u64_seq(sess, _rt('logic_tags'), order)
        changes.append('logic_tags %d → %d 项'
                       % (len(sc['logic_tags']), len(order)))

    want_map = [i for i in range(live_n) if fl[i] & 4]
    if not _same_members(sc['map_tags'], want_map):
        order = _keep_order(sc['map_tags'], want_map)
        _replace_u64_seq(sess, _rt('map_tags'), order)
        changes.append('map_tags %d → %d 项' % (len(sc['map_tags']), len(order)))

    # ---- house_tags：保住原有归属，只挪"该进的/该出的" ----
    cur = [(hid, list(v)) for hid, v in sc['house_tags']]
    have = {t for _h, v in cur for t in v}
    want = {i for i in range(live_n) if fl[i] & 8}
    if have != want:
        ids = house_ids(sess)
        drop = have - want
        add = want - have
        new = [(hid, [t for t in v if t not in drop]) for hid, v in cur]
        for t in sorted(add):
            owner = _tag_owner(sc, t)
            hid = None
            if owner:
                hid = ids.get(owner.lower())
                if hid is None and not owner.lower().endswith(' house'):
                    hid = ids.get((owner + ' House').lower())
            if hid is None and len(new) == 1:
                hid = new[0][0]           # 只有一个阵营条目时落它（引擎也是这样兜底）
            if hid is None:
                changes.append('标签 %d 该进 house_tags，但触发没有可解析的所属方'
                               '（引擎也会跳过它）' % t)
                continue
            for k, (h2, v) in enumerate(new):
                if h2 == hid:
                    new[k] = (h2, v + [t])
                    break
            else:
                new.append((hid, [t]))
        if any(v for _h2, v in new):
            new = [(h2, v) for h2, v in new if v]      # 空条目引擎也不留
        if new != cur:
            _replace_house_tags(sess, new)
            changes.append('house_tags 重挂 %d 个标签' % (len(drop | add)))
    return changes


# ============================================================================
# 校验（镜像引擎 `trigger_runtime/lifecycle.rs` 的 validate）
# ============================================================================
def validate(sess, sc=None, ares=False):
    """→ 问题列表（空 = 通过）。"""
    sc = sc or scan(sess)
    problems = []
    live_t = sc['live_triggers']
    live_g = sc['tags']
    n_t = len(live_t)

    # ① 顺序表：引擎要求「每个存活实例都在、不重复、不多不少」
    for name, order, entries in (('trigger_order', sc['trigger_order'], live_t),
                                 ('tag_order', sc['tag_order'], live_g)):
        if len(set(order)) != len(order):
            problems.append('%s 里有重复项（引擎会拒载）' % name)
        bad = [x for x in order if x >= len(entries) or entries[x] is None]
        if bad:
            problems.append('%s 指向不存在的项 %s（引擎会拒载）'
                            % (name, bad[:6]))
        alive = sum(1 for v in entries if v)
        if len(set(order) - set(bad)) != alive:
            problems.append('%s 只登记了 %d 项，但存活实例有 %d 个'
                            '（引擎：storage and active registry disagree）'
                            % (name, len(set(order) - set(bad)), alive))

    # ② 挂接：LiveTag.triggers 里的实例必须存在、只能有一个父标签
    owners = {}
    for k, lv in enumerate(live_g):
        if not lv:
            continue
        for t in lv['triggers']:
            if t >= n_t or live_t[t] is None:
                problems.append('标签 %d 挂着不存在的触发 %d' % (k, t))
                continue
            if t in owners:
                problems.append('触发 %d 同时挂在标签 %d 和 %d 上'
                                % (t, owners[t], k))
            owners[t] = k

    # ③ 每条存活触发都要有标签父级（引擎：neither a live Tag nor a deferred destructor）
    for i, lv in enumerate(live_t):
        if lv and i not in owners and not lv['pending']:
            problems.append('触发实例 %d 没有标签父级，也不在删除队列里（引擎会拒载）' % i)

    # ④ 链序：标签的 triggers（换成定义下标后）必须是 linked 链反转后的子序列
    for k, lv in enumerate(live_g):
        if not lv:
            continue
        tt = sc['tag_types'][lv['type_index']] if lv['type_index'] < len(sc['tag_types']) else None
        if tt is None:
            problems.append('标签 %d 的 type_index %d 越界' % (k, lv['type_index']))
            continue
        chain = tag_chain(sc, tt['trigger'])
        chain.reverse()
        remain = list(chain)
        for t in lv['triggers']:
            if t >= n_t or live_t[t] is None:
                continue
            typ = live_t[t]['type_index']
            if typ not in remain:
                problems.append('标签 %d 的触发 %d 不在 linked 链里（引擎会拒载：'
                                'outside its retained linked-type order）' % (k, t))
                continue
            remain = remain[remain.index(typ) + 1:]

    # ⑤ 三张注册表要和分类一致（保存前会自动修，这里是给 CLI 体检看的）
    fl = tag_flags(sc, ares)
    if not _same_members(sc['logic_tags'], [i for i in range(len(live_g)) if fl[i] & 16]):
        problems.append('logic_tags 与事件/动作的分类不一致（保存时会自动修正）')
    if not _same_members(sc['map_tags'], [i for i in range(len(live_g)) if fl[i] & 4]):
        problems.append('map_tags 与事件/动作的分类不一致（保存时会自动修正）')
    have_h = {t for _h, v in sc['house_tags'] for t in v}
    if have_h != {i for i in range(len(live_g)) if fl[i] & 8}:
        problems.append('house_tags 与事件/动作的分类不一致（保存时会自动修正）')
    return problems


# ============================================================================
# 事件 / 动作 的增删改
# ============================================================================
def _def_path(idx, rest):
    return _trigger_types_path() + [idx] + list(rest)


def _event_bytes(kind, value, type_name=None, team_name=None):
    """RuntimeEvent：condition{kind:i32,value:i32,type_name:opt<str>,team_name:opt<str>}
    + retained_house: opt<InternedId>。"""
    out = struct.pack('<ii', int(kind), int(value))
    out += (b'\x01' + _str_blob(type_name)) if type_name else b'\x00'
    out += (b'\x01' + _str_blob(team_name)) if team_name else b'\x00'
    return out + b'\x00'


def _action_bytes(kind, params, waypoint=None):
    """RuntimeAction：entry{kind,params:seq<str>,waypoint_index:opt<u32>}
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


def add_action(sess, trig, kind, params=None, waypoint=None, pad=True):
    """给触发追加一个动作。

    `kind` = 原版 ActionType 编号；`params` 是字符串列表。
    ★`pad=True` 时补齐成**7 槽**并把第 7 槽写成路径点字母 —— 存档里 685/685 个动作
      都是这个形状（`[前置, 主参数, 4×扩展, 路径点字母]`），补齐才不会让引擎解析到
      "只有两槽"的怪东西。见 `vera_param` 的槽位说明。
    """
    ps = list(params or [])
    if pad:
        import vera_param
        if len(ps) < 7:
            pre = ps[0] if ps else '0'
            main = ps[1] if len(ps) > 1 else '0'
            extra = ps[2:6] if len(ps) > 2 else []
            ps = vera_param.join_slots(pre, main, extra, waypoint)
        elif waypoint is not None:
            ps[6] = vera_param.waypoint_letter(waypoint)
    path = _def_path(trig['index'], ['actions'])
    n = sess.walker.locate(path)['count']
    vera_edit.insert_element(sess, path, n,
                             _action_bytes(kind, ps, waypoint), check=False)
    return n


def remove_action(sess, trig, i):
    path = _def_path(trig['index'], ['actions'])
    n = sess.walker.locate(path)['count']
    if not (0 <= i < n):
        raise ValueError('动作下标 %d 越界（共 %d 个）' % (i, n))
    vera_edit.remove_element(sess, path, i, check=False)


def set_action_waypoint(sess, trig, action_index, waypoint):
    """改动作的路径点（`ActionEntry.waypoint_index: opt<u32>` + `params[6]` 字母）。

    ★★两处必须同步：存档里 685/685 个动作满足
      `params[6] == waypoint_letter(waypoint_index)`。只改 opt<u32> 会留下
      两个互相矛盾的副本（引擎读哪个都不好说），所以这里一起改。
    长度会变（None↔Some = 1↔5 字节），整条动作元素一次替换。
    """
    import vera_param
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
        w_off = em['waypoint_index'][0]
        present = bool(sess.buf[w_off])
        cur = struct.unpack_from('<I', sess.buf, w_off + 1)[0] if present else None
        # 参数区（u64 计数 + 元素）
        p_off = em['params'][0]
        pc = _u64(sess.buf, p_off)
        po = p_off + 8
        ps = []
        for _j in range(pc):
            sv, po = _read_str_at(sess, po)
            ps.append(sv)
        # waypoint=None 表示"没有落点"：此时**保留**原来的字母，别把它抹成空串
        letter = ('A' if len(ps) < 7 else ps[6]) if waypoint is None \
            else vera_param.waypoint_letter(waypoint)
        if cur == waypoint and (len(ps) < 7 or ps[6] == letter):
            return
        if len(ps) < 7:
            ps = (ps + ['0'] * 7)[:7]
        ps[6] = letter
        new_params = struct.pack('<Q', len(ps)) + b''.join(_str_blob(p) for p in ps)
        raw = bytearray(sess.buf[start:o])
        # 先改靠后的 waypoint_index，再改靠前的 params（前面改短/长不影响后面已算好的相对位置）
        rel_w = w_off - start
        old_w_len = 5 if present else 1
        raw[rel_w:rel_w + old_w_len] = _opt_u32_bytes(waypoint)
        rel_p = p_off - start
        raw[rel_p:rel_p + (po - p_off)] = new_params
        new_raw = bytes(raw)
        # 元素个数不变 ⇒ 不用动任何计数，直接原位替换
        sess.buf = bytes(sess.buf[:start]) + new_raw + bytes(sess.buf[o:])
        sess.walker = vera_walk.Walker(sess.schema, sess.buf)
        return
    raise ValueError('动作下标 %d 越界' % action_index)


# ============================================================================
# 新建标签（标签定义 + 标签实例 + 顺序 + 一条空触发 三表六处）
# ============================================================================
def next_tag_id(sc):
    """下一个标签 ID：按现有最大十六进制 +2（原版就是 0,2,4… 这样递增）。"""
    return _next_hex_id(t['id'] for t in sc['tag_types'])


def next_trigger_id(sc):
    return _next_hex_id(t['id'] for t in sc['triggers'])


def _next_hex_id(ids):
    best = None
    for s in ids:
        try:
            v = int(s, 16)
        except (TypeError, ValueError):
            continue
        best = v if best is None else max(best, v)
    if best is None:
        return '01000000'
    return '%08X' % (best + 2)


def _trigger_bytes(tid, owner=None, enabled=True, difficulty=(1, 1, 1)):
    out = _str_blob(tid)
    out += (b'\x01' + _str_blob(owner)) if owner else b'\x00'   # owner
    out += b'\x00'                                              # linked = None
    out += b'\x01' if enabled else b'\x00'
    out += bytes(1 if x else 0 for x in (tuple(difficulty) + (0, 0, 0))[:3])
    out += struct.pack('<Q', 0)                                 # events 空
    out += b'\x00'                                              # transfer_on_capture
    out += struct.pack('<Q', 0)                                 # actions 空
    return out


def _live_trigger_bytes(type_index, enabled=True):
    return (b'\x01'
            + struct.pack('<Q', int(type_index))
            + struct.pack('<ii', 0, 0)           # timer: start_frame, duration
            + struct.pack('<I', 0)               # completed
            + b'\x00'                            # retained_house = None
            + bytes([1 if enabled else 0])
            + b'\x00')                           # pending


def _tag_type_bytes(tag_id, name, repeat, trigger):
    return (_str_blob(tag_id) + _str_blob(name) + struct.pack('<i', int(repeat))
            + _opt_u64_bytes(trigger))


def _live_tag_bytes(type_index, triggers=()):
    return (b'\x01'                              # Option = Some
            + struct.pack('<Q', int(type_index))
            + struct.pack('<Q', len(triggers))
            + b''.join(struct.pack('<Q', int(x)) for x in triggers)
            + struct.pack('<i', 0)               # refs
            + struct.pack('<hh', 0, 0)           # attached_cell
            + b'\x00' + b'\x00')                 # pending / dispatch_guard


def create_tag(sess, tag_id=None, name='新标签', repeat=0, trigger_id=None):
    """新建一个标签，并给它配一条**空触发**（事件/动作都为空，等你往里加）。

    → dict(tag_index, tag_id, trigger_index, trigger_id, live_trigger, flags, registry)

    ★为什么必须自带触发：引擎载入时会检查「每条存活触发都必须有标签父级」；
      反过来"标签不挂触发"合法，但标签的分类位是从触发链算的，没有触发就永远
      进不了 logic/map/house 三张表 ⇒ 不会被轮询。空触发是唯一能"先建好再填"的形态。
    ★空触发 → 分类位 0 → 三张表都不登记 → 现在不会触发（这是对的）；
      等你加了事件/动作，保存前 `ensure_registry()` 自动把它挂进该去的表。
    """
    sc = scan(sess)
    if tag_id is None:
        tag_id = next_tag_id(sc)
    if tag_id in {t['id'] for t in sc['tag_types']}:
        raise ValueError('标签 ID %r 已存在' % tag_id)
    if trigger_id is None:
        trigger_id = next_trigger_id(sc)
    if trigger_id in {t['id'] for t in sc['triggers']}:
        raise ValueError('触发 ID %r 已存在' % trigger_id)

    k_type = len(sc['triggers'])          # 新触发的**定义**下标
    j_live = len(sc['live_triggers'])     # 新触发的**实例**下标
    t_tag = len(sc['tag_types'])          # 新标签定义下标
    i_tag = len(sc['tags'])               # 新标签实例下标

    # ① 定义表 + ② 实例表 + ③ 遍历顺序（都是"追加到末尾"，一次拼接全做完）
    # ④ 标签定义（主触发指过去）+ ⑤ 标签实例（挂住新触发）+ ⑥ 标签顺序
    _append_many(sess, [
        (sc['trigger_types_seq_off'], sc['trigger_types_end'], len(sc['triggers']),
         _trigger_bytes(trigger_id)),
        (sc['triggers_seq_off'], sc['triggers_end'], len(sc['live_triggers']),
         _live_trigger_bytes(k_type)),
        (sc['trigger_order_off'],
         sc['trigger_order_off'] + 8 + 8 * len(sc['trigger_order']),
         len(sc['trigger_order']), struct.pack('<Q', j_live)),
        (sc['tag_types_seq_off'], sc['tag_types_end'], len(sc['tag_types']),
         _tag_type_bytes(tag_id, name, repeat, k_type)),
        (sc['tags_seq_off'], sc['tags_end'], len(sc['tags']),
         _live_tag_bytes(t_tag, [j_live])),
        (sc['tag_order_off'], sc['tag_order_off'] + 8 + 8 * len(sc['tag_order']),
         len(sc['tag_order']), struct.pack('<Q', i_tag)),
    ])

    verify_all(sess, '新建标签')
    # ★空触发没有事件/动作 ⇒ 分类位恒 0 ⇒ 三张注册表都不用动（这也正好是引擎的算法）。
    #   所以这里**不再** scan 一遍：85MB 档上一趟 scan 要 4 秒，白花。
    return {'tag_index': t_tag, 'tag_id': tag_id,
            'trigger_index': k_type, 'trigger_id': trigger_id,
            'live_trigger': j_live, 'live_tag': i_tag,
            'flags': 0, 'registry': []}


# ============================================================================
# 复刻一条触发（挂回原标签，默认禁用）
# ============================================================================
def clone_trigger(sess, src_id, new_id=None, tag_index=None, enable=False):
    """复制一条触发 → (新定义下标, 新 ID)。

    `tag_index` 是**标签定义下标**；不给时自动找挂着原触发的那个。
    ★顺序：**先**改 linked、**再**换 id。id 在 linked 前面，换了 id 长度会变，
      反过来做就会把 linked 写到别处（踩过一次，整份崩成 0x0101… 的垃圾）。
    """
    sc = scan(sess)
    src = next((t for t in sc['triggers'] if t['id'] == src_id), None)
    if src is None:
        raise ValueError('没有触发 %r（现有：%s）'
                         % (src_id, '、'.join(t['id'] for t in sc['triggers'][:20]) or '无'))
    taken = {t['id'] for t in sc['triggers']}
    if new_id is None:
        n = 2
        while '%s-%d' % (src_id, n) in taken:
            n += 1
        new_id = '%s-%d' % (src_id, n)
    elif new_id in taken:
        raise ValueError('触发 ID %r 已存在' % new_id)

    if tag_index is None:
        for t in sc['tag_types']:
            if t['trigger'] == src['index']:
                tag_index = t['index']
                break
        if tag_index is None:
            for i, lv in enumerate(sc['tags']):
                if lv and src['index'] in [type_of_live(sc, x) for x in lv['triggers']]:
                    tag_index = lv['type_index']
                    break
    old_head = None
    if tag_index is not None and tag_index < len(sc['tag_types']):
        old_head = sc['tag_types'][tag_index]['trigger']

    # ---- 造新定义：整条原始字节复制，再改 linked / id ----
    raw = bytes(sess.buf[src['start']:src['end']])
    if old_head is not None:
        rel_l = src['linked_off'] - src['start']
        # ★present 必须取**原值**：原来是 None（1 字节）就别按 9 字节切，
        #   否则会把后面 8 个字节吃掉（第一次跑就崩成 "option tag 只能是 0/1"）。
        raw = _rewrite_opt_u64(raw, rel_l, src['linked'] is not None, old_head)
    # id 在结构最前面
    ln = _u64(sess.buf, src['start'])
    rel_id = 0
    raw = raw[:rel_id] + _str_blob(new_id) + raw[rel_id + 8 + ln:]

    k_type = len(sc['triggers'])
    j_live = len(sc['live_triggers'])
    vera_edit.insert_element(sess, _trigger_types_path(), k_type, raw, check=False)

    # ---- 实例 + 顺序 ----
    vera_edit.insert_element(sess, _rt('triggers'), j_live,
                             _live_trigger_bytes(k_type, enabled=bool(enable)),
                             check=False)
    vera_edit.insert_element(sess, _rt('trigger_order'), len(sc['trigger_order']),
                             struct.pack('<Q', j_live), check=False)

    # ---- 挂接：标签主触发前移到复刻体，实例追加到 LiveTag.triggers 末尾 ----
    if tag_index is not None:
        _set_tag_main(sess, tag_index, k_type)
        sc2 = scan(sess)
        lv = None
        for cand in sc2['tags']:
            if cand and cand['type_index'] == tag_index:
                lv = cand
                break
        if lv is None:
            raise ValueError('标签 %d 在 tags 里没有存活实例' % tag_index)
        want = lv['triggers'] + [j_live]
        _replace_u64_seq(sess, _rt('tags', lv['index'], 'triggers'), want)

    verify_all(sess, '复刻触发')
    return k_type, new_id


def _set_tag_main(sess, type_index, new_index):
    """把**标签定义**的主触发改成 new_index（None = 没有主触发）。长度会变，整条重写。

    ★`type_index` 是 `tag_types`（定义）里的下标，**不是** `tags`（存活实例）的下标。
      两套表长度不同（SOV 那份：定义 253 / 实例 238）且实例乱序，混用会改错别的标签
      —— 表现是"改完这个标签，另外两条触发突然没了父级"。
    """
    tag_index = type_index
    w = sess.walker
    path = _tag_types_path()
    info = w.locate(path)
    o = info['start'] + 8
    for k in range(info['count']):
        st = o
        f, o = w.struct_fields('TagType', o)
        if k != tag_index:
            continue
        m = {n: (a, b, t) for n, a, b, t in f}
        off = m['trigger'][0]
        present = bool(sess.buf[off])
        cur = _u64(sess.buf, off + 1) if present else None
        if cur == new_index:
            return True
        new_raw = _rewrite_opt_u64(bytes(sess.buf[st:o]), off - st, present, new_index)
        vera_edit.remove_element(sess, path, tag_index, check=False)
        vera_edit.insert_element(sess, path, tag_index, new_raw, check=False)
        return True
    return False


def _set_linked(sess, idx, value):
    """改某个 TriggerType 的 linked（None↔Some 会变长，整条元素重写）。"""
    w = sess.walker
    path = _trigger_types_path()
    info = w.locate(path)
    o = info['start'] + 8
    for k in range(info['count']):
        st = o
        f, o = w.struct_fields('TriggerType', o)
        if k != idx:
            continue
        m = {n: (a, b, t) for n, a, b, t in f}
        off = m['linked'][0]
        present = bool(sess.buf[off])
        cur = _u64(sess.buf, off + 1) if present else None
        if cur == value:
            return
        new_raw = _rewrite_opt_u64(bytes(sess.buf[st:o]), off - st, present, value)
        vera_edit.remove_element(sess, path, idx, check=False)
        vera_edit.insert_element(sess, path, idx, new_raw, check=False)
        return


# ============================================================================
# 删一条触发（★只删"实例"，定义留着会被自己的校验骂；这里两边都收拾干净）
#
# 难点：删掉实例会让**后面的 Live 下标整体前移**，而引用 Live 下标的地方有两处
#   （`trigger_order`、`LiveTag.triggers`）；删掉定义会让**后面的 Type 下标前移**，
#   引用 Type 下标的有三处（`LiveTrigger.type_index`、`TagType.trigger`、
#   `TriggerType.linked` —— 后两个是 opt<u64>，原地改长度不变）。
# 做法：① 三张表整块重写（各一次拼接）；② Type 下标原地 -1；③ 最后删定义。
# ============================================================================
def _edit_many(sess, edits):
    """一次改多处 seq 内容 + 计数 —— 只走查 0 次，一趟拼接。

    `edits = [(计数偏移, 内容偏移, 旧内容长度, 新内容字节, 新元素数)]`

    ★做法：按内容偏移**从大到小**替换。高位替换不影响低位偏移，所以所有原始偏移
      一直有效；计数偏移恒在内容起点之前，最后统一写也不会被别的替换顶掉。
      ★踩过的坑：238 个标签各调一次 `_replace_u64_seq`（每次 locate 3.7 秒）⇒
        删一条触发要十几分钟。这里一口气改完。
    """
    buf = bytearray(sess.buf)
    for count_off, content_off, old_len, new_body, cnt in sorted(
            edits, key=lambda x: -x[1]):
        buf[content_off:content_off + old_len] = new_body
        struct.pack_into('<Q', buf, count_off, cnt)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def delete_trigger(sess, trig_index):
    """按**定义下标**删一条触发：实例 / 顺序 / 挂接 / 链指针 / 定义全收拾。"""
    sc = scan(sess)
    if not (0 <= trig_index < len(sc['triggers'])):
        raise ValueError('触发定义下标 %d 越界' % trig_index)
    gone = [j for j, lv in enumerate(sc['live_triggers'])
            if lv and lv['type_index'] == trig_index]
    gone_set = set(gone)

    # ① 实例表 + ② trigger_order + 各标签的 triggers：**一次**改完
    elems = []
    keep = []
    for j, lv in enumerate(sc['live_triggers']):
        if j in gone_set:
            continue
        keep.append(j)
        elems.append(b'\x00' if lv is None else bytes(sess.buf[lv['start']:lv['end']]))
    live_map = {old: new for new, old in enumerate(keep)}

    def m_live(v):
        return live_map[v]

    edits = [(sc['triggers_seq_off'], sc['triggers_seq_off'] + 8,
              sc['triggers_end'] - (sc['triggers_seq_off'] + 8),
              b''.join(elems), len(elems))]
    edits.append((sc['trigger_order_off'], sc['trigger_order_off'] + 8,
                  8 * len(sc['trigger_order']),
                  b''.join(struct.pack('<Q', m_live(v)) for v in sc['trigger_order']
                           if v not in gone_set),
                  len(sc['trigger_order']) - len(gone)))
    for lv in sc['tags']:
        if not lv:
            continue
        vals = [m_live(v) for v in lv['triggers'] if v not in gone_set]
        if vals != lv['triggers']:
            edits.append((lv['triggers_off'], lv['triggers_off'] + 8,
                          8 * len(lv['triggers']),
                          b''.join(struct.pack('<Q', v) for v in vals), len(vals)))
    _edit_many(sess, edits)

    # ③ Type 下标 -1（**全部原地改**，长度不变）+ 链指针/主触发改指"前一条"
    # ★性能：以前对每条触发都调 `_set_linked()`，而它每次都 locate（85MB 档 4 秒）
    #   ⇒ 删一条触发能跑十几分钟。现在只在**确实需要缩长度**的那几条上才整元素重写。
    prev = sc['triggers'][trig_index]['linked']      # 被删的那条的"上一条"
    mapped_prev = (prev - 1 if (prev is not None and prev > trig_index) else prev)
    sc2 = scan(sess)
    patches = []
    resizes = []                                     # [(kind, 下标, 新值)]
    for lv in sc2['live_triggers']:
        if lv and lv['type_index'] > trig_index:
            patches.append((lv['type_index_off'],
                            struct.pack('<Q', lv['type_index'] - 1)))
    for tt in sc2['tag_types']:
        main = tt['trigger']
        if main is None:
            continue
        if main > trig_index:
            patches.append((tt['trigger_off'] + 1, struct.pack('<Q', main - 1)))
        elif main == trig_index:
            resizes.append(('tag', tt['index'], mapped_prev))
    for t in sc2['triggers']:
        if t['index'] == trig_index or t['linked'] is None:
            continue
        if t['linked'] > trig_index:
            patches.append((t['linked_off'] + 1,
                            struct.pack('<Q', t['linked'] - 1)))
        elif t['linked'] == trig_index:
            resizes.append(('linked', t['index'], mapped_prev))
    _poke(sess, patches)
    # Some→None 会改长度，只能整条元素重写；这是少数情况（链头被删时才发生）
    for kind, idx, val in resizes:
        if val is None:
            if kind == 'tag':
                _set_tag_main(sess, idx, None)
            else:
                _set_linked(sess, idx, None)
        # val 非 None 时前面那句 _poke 已经处理不了它（值恰好等于要写的新值），
        # 这里再走一次整元素重写保证一致
        elif kind == 'tag':
            _set_tag_main(sess, idx, val)
        else:
            _set_linked(sess, idx, val)

    # ④ 删定义
    vera_edit.remove_element(sess, _trigger_types_path(), trig_index, check=False)
    # ⑤ 注册表跟着收回（少了实例，分类位会变；留着悬空下标引擎会拒载）
    ensure_registry(sess)
    verify_all(sess, '删除触发')
    return trig_index


def _replace_raw_seq(sess, path, elems):
    """整个 seq 用给定的元素原始字节换掉（一次拼接）。"""
    w = sess.walker
    off, end, t = w.resolve(path)
    body = struct.pack('<Q', len(elems)) + b''.join(elems)
    buf = bytes(sess.buf[:off]) + body + bytes(sess.buf[end:])
    sess.buf = buf
    sess.walker = vera_walk.Walker(sess.schema, buf)


def _append_many(sess, items):
    """在若干 seq 的**末尾**各追加一个元素 —— 一次拼接搞定，只走查 0 次。

    `items = [(计数偏移, 元素插入偏移, 当前元素数, 元素字节)]`

    ★做法：先把所有计数 +1（等长改写，偏移不变），再按插入偏移**从大到小**插入。
      从后往前插，前面（更低偏移）的字节不受影响，所以所有原始偏移一直有效。
      ★踩过的坑：六次 `insert_element` 各调一次 `locate`，85MB 档上就是 6 × 7 秒。
    """
    buf = bytearray(sess.buf)
    for count_off, _ins, cnt, _payload in items:
        struct.pack_into('<Q', buf, count_off, cnt + 1)
    for _count_off, ins, _cnt, payload in sorted(items, key=lambda x: -x[1]):
        buf[ins:ins] = payload
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def tag_live_triggers(sess, sc=None):
    """→ [(标签定义下标, 标签ID, 名字, [挂着的 Live 触发下标])]（给人看的清单）。"""
    sc = sc or scan(sess)
    out = []
    for t in sc['tag_types']:
        trg = []
        for lv in sc['tags']:
            if lv and lv['type_index'] == t['index']:
                trg.extend(lv['triggers'])
        out.append((t['index'], t['id'], t['name'], trg))
    return out


# ---------------- 触发器：改 id / 所属方（变长字符串） ----------------
def _tt_count_offset(sess):
    off, _e, _t = sess.walker.resolve(
        ['sim', 'trigger_runtime', 'definitions', 'trigger_types'])
    return off


def _replace_trigger_element(sess, idx, new_raw, what='改触发定义'):
    """把第 idx 条 TriggerType 的字节整段换掉（长度可变），只拼接一次。"""
    sc = scan(sess)
    t = sc['triggers'][idx]
    _edit_many(sess, [(_tt_count_offset(sess), t['start'], t['end'] - t['start'],
                       new_raw, len(sc['triggers']))])
    verify_all(sess, what)


def _trigger_bytes_and_fields(sess, idx):
    sc = scan(sess)
    t = sc['triggers'][idx]
    f, _e = sess.walker.struct_fields('TriggerType', t['start'])
    return t, {n: (a, b, tt) for n, a, b, tt in f}


def set_trigger_id(sess, trig, new_id):
    """改触发 ID（`TriggerType.id: str`，长度可变）。"""
    if not new_id:
        raise ValueError('触发 ID 不能空')
    taken = {t for _i, t in trigger_ids(sess)}
    if new_id in taken and new_id != trig['id']:
        raise ValueError('触发 ID %r 已存在' % new_id)
    idx = trig['index']
    t, m = _trigger_bytes_and_fields(sess, idx)
    raw = bytes(sess.buf[t['start']:t['end']])
    ra, rb = m['id'][0] - t['start'], m['id'][1] - t['start']
    new_raw = raw[:ra] + _str_blob(new_id) + raw[rb:]
    _replace_trigger_element(sess, idx, new_raw, '改触发 ID')
    trig['id'] = new_id
    return new_id


def set_trigger_owner(sess, trig, owner):
    """改触发的所属方（`TriggerType.owner: opt<str>`；None = 地图/无归属）。"""
    idx = trig['index']
    t, m = _trigger_bytes_and_fields(sess, idx)
    off = m['owner'][0]
    rel = off - t['start']
    present = bool(sess.buf[off])
    if present:
        ln = _u64(sess.buf, off + 1)
        old_len = 1 + 8 + ln
    else:
        old_len = 1
    blob = b'\x00' if owner is None else b'\x01' + _str_blob(owner)
    raw = bytes(sess.buf[t['start']:t['end']])
    new_raw = raw[:rel] + blob + raw[rel + old_len:]
    _replace_trigger_element(sess, idx, new_raw, '改触发所属方')
    trig['owner'] = owner
    return owner


# ---------------- 全局 / 局部变量（TriggerRuntime.globals_set / locals_set） ----------------
_VAR_FIELD = {'globals': 'globals_set', 'locals': 'locals_set'}


def _var_seq(sess, which):
    """→ (计数偏移, 元素数)。元素是 u32，紧跟 8 字节计数之后。"""
    path = ['sim', 'trigger_runtime', _VAR_FIELD[which]]
    off, _e, _t = sess.walker.resolve(path)
    return off, _u64(sess.buf, off)


def variables(sess, which):
    """→ [u32, ...]，`which` = 'globals' | 'locals'。"""
    off, n = _var_seq(sess, which)
    if not n:
        return []
    return list(struct.unpack_from('<%dI' % n, sess.buf, off + 8))


def add_variable(sess, which, value):
    off, n = _var_seq(sess, which)
    _edit_many(sess, [(off, off + 8 + 4 * n, 0, struct.pack('<I', int(value)), n + 1)])
    verify_all(sess, '加变量')
    return n


def set_variable(sess, which, i, value):
    off, n = _var_seq(sess, which)
    if not (0 <= i < n):
        raise ValueError('变量下标 %d 越界（共 %d 个）' % (i, n))
    _poke(sess, [(off + 8 + 4 * i, struct.pack('<I', int(value)))])


def remove_variable(sess, which, i):
    off, n = _var_seq(sess, which)
    if not (0 <= i < n):
        raise ValueError('变量下标 %d 越界（共 %d 个）' % (i, n))
    _edit_many(sess, [(off, off + 8 + 4 * i, 4, b'', n - 1)])
    verify_all(sess, '删变量')


# ---------------- 标签属性（名字 / repeat / 主触发） ----------------
def tag_ids(sess, sc=None):
    """→ [(定义下标, 标签 ID, 名字, repeat, 主触发)]"""
    sc = sc or scan(sess)
    return [(t['index'], t['id'], t['name'], t['repeat'], t['trigger'])
            for t in sc['tag_types']]


def _replace_tag_element(sess, idx, new_raw, what='改标签定义'):
    sc = scan(sess)
    t = sc['tag_types'][idx]
    _edit_many(sess, [(sc['tag_types_seq_off'], t['start'], t['end'] - t['start'],
                       new_raw, len(sc['tag_types']))])
    verify_all(sess, what)


def set_tag_name(sess, tag_index, name):
    """改标签名字（`TagType.name: str`，长度可变）。

    `tag_index` = **存活实例下标**（`tags` 的下标，也就是 UI 表格里的行）；
    定义下标在内部换算 —— 两张表长度和顺序都不一样。
    """
    if not name:
        raise ValueError('标签名不能空')
    sc = scan(sess)
    t = _def_of_live(sc, tag_index)
    f, _e = sess.walker.struct_fields('TagType', t['start'])
    m = {n: (a, b, tt) for n, a, b, tt in f}
    rel_a, rel_b = m['name'][0] - t['start'], m['name'][1] - t['start']
    raw = bytes(sess.buf[t['start']:t['end']])
    new_raw = raw[:rel_a] + _str_blob(name) + raw[rel_b:]
    _replace_tag_element(sess, t['index'], new_raw, '改标签名')
    return name


def set_tag_repeat(sess, tag_index, repeat):
    """改标签的 repeat 类型（i32，原位）。`tag_index` = 存活实例下标。"""
    sc = scan(sess)
    t = _def_of_live(sc, tag_index)
    f, _e = sess.walker.struct_fields('TagType', t['start'])
    m = {n: (a, b, tt) for n, a, b, tt in f}
    _poke(sess, [(m['repeat'][0], struct.pack('<i', int(repeat)))])
    return int(repeat)


def set_tag_main(sess, tag_index, trigger_index, adopt=True):
    """把标签的主触发（链头）换成**任意一条**触发，可以跨链。

    ★跨链的真实语义：把目标那条链**整条移交给这个标签**。原来挂着那条链的标签会被
      掏空 —— 空标签合法，跟"新建还没加事件"一个状态（分类位 0，不进任何表）。

    ★为什么需要 `adopt`：引擎要求「每条存活触发都必须有标签父级（或在删除队列里）」。
      原来挂在本标签、但新链覆盖不到的触发会变成孤儿 ⇒ 拒载。
      `adopt=True`（默认）时给**旧链头**补一个新标签 —— 旧链整条跟着它走，一条就够
      （不是给每个孤儿各建一个，那样会碎成一地）；
      `adopt=False` 时这种改法直接拒绝（等价于旧行为）。

    ★子链拆分是允许的：把 A 的链头指到 B 链中间的 t2 ⇒ t2 以下归 A、t1 仍归 B。
      `rebuild_tag_lists` 按「先到先得」分配，各自只剩自己那段，`validate` 也认
      （`Tag.triggers` 是链反转后的子序列即可）—— 这正是原版"主触发把标签共享给
      一串从触发"的反向操作。

    返回 `{'tag', 'trigger', 'new_tag', 'lost', 'stolen'}`：
      `new_tag` = 给旧链头补的标签下标（没补则 None）；
      `lost`    = 被甩掉、靠新标签接住的活触发下标；
      `stolen`  = 新链带过来、原本属于别的标签的**标签下标**（那些标签会变瘦/变空）。
    """
    sc = scan(sess)
    if not (0 <= tag_index < len(sc['tags'])) or sc['tags'][tag_index] is None:
        raise ValueError('标签下标 %r 不存在' % (tag_index,))
    tag = sc['tags'][tag_index]
    typ = sc['tag_types'][tag['type_index']]
    old_main = typ['trigger']
    if trigger_index is not None:
        if not (0 <= trigger_index < len(sc['triggers'])):
            raise ValueError('触发下标 %r 越界' % (trigger_index,))
        if trigger_index == old_main:
            return {'tag': tag_index, 'trigger': trigger_index,
                    'new_tag': None, 'lost': [], 'stolen': []}
    cur = set(tag['triggers'])
    chain = tag_chain(sc, trigger_index) if trigger_index is not None else []
    want = _wanted_lives(sc, chain, tag_index)
    lost = sorted(cur - set(want))
    if lost and not adopt:
        raise ValueError(
            '这样改会让 %d 条触发失去标签父级（当前挂 %d 条，新链只覆盖 %d 条%s）；'
            '要么勾上"给旧链补新标签"，要么选同一条链里的触发'
            % (len(lost), len(cur), len(want),
               ('，缺：' + '、'.join(map(str, lost))) if lost else ''))
    if lost and old_main is None:
        raise ValueError('旧链头是空的，却挂着触发 %s —— 数据本身就有问题，先修链'
                         % lost)
    tag_of_live = {}
    for ti, t in enumerate(sc['tags']):
        if t:
            for lv in t['triggers']:
                tag_of_live[lv] = ti
    stolen = sorted({tag_of_live[lv] for lv in want
                     if tag_of_live.get(lv, tag_index) != tag_index})
    _set_tag_main(sess, typ['index'], trigger_index)
    new_tag = _create_tag_for_existing(sess, old_main) if lost else None
    rebuild_tag_lists(sess)
    ensure_registry(sess)
    verify_all(sess, '改标签主触发')
    return {'tag': tag_index, 'trigger': trigger_index,
            'new_tag': new_tag, 'lost': lost, 'stolen': stolen}


def _live_index(sc):
    """→ (定义下标 → [活触发下标], 活触发下标 → 原属标签) 两张反查表。"""
    live_of = {}
    for i, lv in enumerate(sc['live_triggers']):
        if lv is not None:
            live_of.setdefault(lv['type_index'], []).append(i)
    orig = {}
    for ti, t in enumerate(sc['tags']):
        if t:
            for lv in t['triggers']:
                orig.setdefault(lv, ti)
    return live_of, orig


def _wanted_lives(sc, chain, tag_index, live_of=None, orig=None):
    """一条链按顺序该挂哪些活触发（链尾 → 链头，与 `LiveTag.triggers` 同序）。

    ★每个**定义**只取一个活实例，但**优先取原本就属于这个标签的那个**。
      为什么：同一个 TriggerType 定义可以有多个存活实例（SOV 那份里定义 133 就有
      201/220 两个实例，分属 tag#200 与 tag#218）。按"取第一个"分配会让 tag#218
      的 220 被无端抢走 —— 表现是"改了一个无关标签，另一条触发突然没了父级"。
    """
    if live_of is None or orig is None:
        live_of, orig = _live_index(sc)
    out = []
    for d in reversed(chain):
        cands = live_of.get(d) or []
        if not cands:
            continue
        pick = next((c for c in cands if orig.get(c) == tag_index), cands[0])
        out.append(pick)
    return out


def rebuild_tag_lists(sess):
    """按每条标签的 `TagType.trigger` 沿 `linked` 走链，重建所有 `LiveTag.triggers`。

    链是"从最新到最旧"，引擎重绑时走完再反转 ⇒ 标签上挂的顺序是**反转后的链**。
    返回冲突列表 [(活触发下标, 原属标签, 想抢的标签)]：同一条活触发不能挂两个标签，
    先到先得，抢不到的不写（并报告）。
    """
    sc = scan(sess)
    live_of, orig = _live_index(sc)
    claims = {}
    conflicts = []
    edits = []
    for ti, tag in enumerate(sc['tags']):
        if not tag:
            continue
        typ = (sc['tag_types'][tag['type_index']]
               if tag['type_index'] < len(sc['tag_types']) else None)
        chain = tag_chain(sc, typ['trigger']) if typ and typ['trigger'] is not None else []
        want = []
        for lv_i in _wanted_lives(sc, chain, ti, live_of, orig):
            if lv_i in claims:
                conflicts.append((lv_i, claims[lv_i], ti))
                continue
            claims[lv_i] = ti
            want.append(lv_i)
        if list(tag['triggers']) != want:
            # ★body 只放**元素**：计数由 _edit_many 单独写（它按 count_off 写 u64）
            body = b''.join(struct.pack('<Q', v) for v in want)
            edits.append((tag['triggers_off'], tag['triggers_off'] + 8,
                          8 * len(tag['triggers']), body, len(want)))
    if edits:
        _edit_many(sess, edits)
        verify_all(sess, '重建标签挂接')
    return conflicts


def set_trigger_linked(sess, trigger_def, parent_def):
    """把一条触发设为另一条触发的**下级**（`linked` 指向父触发）。

    知识库（`RA2-Wiki/wiki/concepts/c14-触发系统运行机制.md` §基本结构）：
      链是 `pTag->FirstTrigger->NextTrigger->…`，**整条链共用同一个标签**；
      执行顺序与书写顺序相反，`FirstTrigger` 反而是链上最下级。
      ⇒ 下级触发**不需要自己的标签**，它由上层标签覆盖（这是正常形态，不是错误）。
    """
    _set_linked(sess, trigger_def, parent_def)
    rebuild_tag_lists(sess)
    ensure_registry(sess)
    verify_all(sess, '设置下级触发')
    return parent_def


def _defs_of_tag(sc, live_index):
    """这个标签实例挂着哪些**定义**下标。"""
    lv = sc['tags'][live_index] if live_index < len(sc['tags']) else None
    if not lv:
        return []
    out = []
    for live in lv['triggers']:
        for i, lvv in enumerate(sc['live_triggers']):
            if i == live and lvv:
                out.append(lvv['type_index'])
    return out


def _covered_defs(sc):
    """当前所有标签链覆盖到的定义下标集合。"""
    out = set()
    for lv in sc['tags']:
        if not lv:
            continue
        typ = (sc['tag_types'][lv['type_index']]
               if lv['type_index'] < len(sc['tag_types']) else None)
        if typ and typ['trigger'] is not None:
            out |= set(tag_chain(sc, typ['trigger']))
    return out


def delete_tag(sess, live_index, adopt_into=None, drop_empty_orphans=True):
    """删掉一个标签 —— **不删触发**。

    知识库：链上只保留最上级那一个标签、其余全删（防止"同一触发两个实例互相干扰"
    导致所属方改不动）。删掉后它的触发本该由**上层标签**覆盖；如果它们没挂在任何
    别的链上，就成了"没有标签父级"（引擎会拒载），此时：
      · 给了 `adopt_into`（另一个标签实例下标）→ 把它们接到那个标签的链头上；
      · 没给且**只剩一个别的标签** → 自动接到它上面；
      · 否则抛错并列出会变孤儿的触发，让调用方先 `set_trigger_linked`。
    """
    sc = scan(sess)
    if not (0 <= live_index < len(sc['tags'])) or sc['tags'][live_index] is None:
        raise ValueError('标签实例 %d 不存在' % live_index)
    tag = sc['tags'][live_index]
    def_index = tag['type_index']
    if not (0 <= def_index < len(sc['tag_types'])):
        raise ValueError('标签实例 %d 的 type_index 越界' % live_index)
    orphan_defs = _defs_of_tag(sc, live_index)

    others = [i for i, lv in enumerate(sc['tags'])
              if lv is not None and i != live_index]
    if adopt_into is None and len(others) == 1:
        adopt_into = others[0]

    # ① 删两个元素（先删实例，再删定义）
    vera_edit.remove_element(sess, _rt('tags'), live_index, check=False)
    vera_edit.remove_element(sess, _rt('definitions', 'tag_types'), def_index,
                             check=False)
    verify_all(sess, '删标签元素')

    # ② 剩下标签的 type_index 若 > 被删定义下标，全部 -1
    sc = scan(sess)
    for i, lv in enumerate(sc['tags']):
        if lv is None or lv['type_index'] <= def_index:
            continue
        _poke(sess, [(lv['type_index_off'], struct.pack('<Q', lv['type_index'] - 1))])

    # ③ 顺序表与三张分类表：去掉这个活下标，其余 > 它的都 -1
    def _fix(values):
        return [v - 1 if v > live_index else v for v in values if v != live_index]
    sc = scan(sess)
    _replace_u64_seq(sess, _rt('tag_order'), _fix(sc['tag_order']))
    sc = scan(sess)
    _replace_u64_seq(sess, _rt('logic_tags'), _fix(sc['logic_tags']))
    sc = scan(sess)
    _replace_u64_seq(sess, _rt('map_tags'), _fix(sc['map_tags']))
    sc = scan(sess)
    rows = [(hid, _fix(v)) for hid, v in sc['house_tags']]
    rows = [(hid, v) for hid, v in rows if v]
    _replace_house_tags(sess, rows)

    # ④ 失去父级的触发：接到 adopt 标签的链头上（不删触发！）
    sc = scan(sess)
    covered = _covered_defs(sc)
    orphans = [d for d in orphan_defs if d not in covered]
    if orphans and adopt_into is not None:
        if adopt_into >= len(sc['tags']) or sc['tags'][adopt_into] is None:
            raise ValueError('adopt 标签 %d 不存在' % adopt_into)
        adopt_def = sc['tags'][adopt_into]['type_index']
        head = sc['tag_types'][adopt_def]['trigger']
        for d in orphans:
            _set_linked(sess, d, head)
            head = d                       # 新接上去的成为最新链头
        _set_tag_main(sess, adopt_def, head)
        sc = scan(sess)
        covered = _covered_defs(sc)
        orphans = [d for d in orphan_defs if d not in covered]
    # ⑤ 还是孤儿的：**空触发**（没有事件/动作）随标签一起删掉，因为它本来什么都不做；
    #   有内容的触发则拒绝，让用户先用「设为下级」挂上去（原版就是这么组织的）。
    if orphans and drop_empty_orphans:
        keep = []
        for oid in [sc['triggers'][d]['id'] for d in orphans if d < len(sc['triggers'])]:
            cur = scan(sess)
            t = next((x for x in cur['triggers'] if x['id'] == oid), None)
            if t is not None and not t['events'] and not t['actions']:
                delete_trigger(sess, t['index'])
            else:
                keep.append(oid)
        sc = scan(sess)
        orphans = [d for d in orphans if d < len(sc['triggers'])
                   and sc['triggers'][d]['id'] in keep]
    if orphans:
        ids = [sc['triggers'][d]['id'] for d in orphans if d < len(sc['triggers'])]
        raise ValueError('删掉这个标签会让 %d 条触发没有标签父级（%s）；'
                         '先用「设为下级」把它们挂到别的触发上，再删'
                         % (len(orphans), '、'.join(ids)))

    rebuild_tag_lists(sess)
    ensure_registry(sess)
    verify_all(sess, '删标签')
    return {'deleted_tag': live_index, 'adopted': adopt_into,
            'orphans_fixed': len(orphan_defs) - len(orphans)}

# ---------------- 触发器：改 id / 所属方（变长字符串） ----------------
def _tt_count_offset(sess):
    off, _e, _t = sess.walker.resolve(
        ['sim', 'trigger_runtime', 'definitions', 'trigger_types'])
    return off


def _replace_trigger_element(sess, idx, new_raw, what='改触发定义'):
    """把第 idx 条 TriggerType 的字节整段换掉（长度可变），只拼接一次。"""
    sc = scan(sess)
    t = sc['triggers'][idx]
    _edit_many(sess, [(_tt_count_offset(sess), t['start'], t['end'] - t['start'],
                       new_raw, len(sc['triggers']))])
    verify_all(sess, what)


def _trigger_bytes_and_fields(sess, idx):
    sc = scan(sess)
    t = sc['triggers'][idx]
    f, _e = sess.walker.struct_fields('TriggerType', t['start'])
    return t, {n: (a, b, tt) for n, a, b, tt in f}


def set_trigger_id(sess, trig, new_id):
    """改触发 ID（`TriggerType.id: str`，长度可变）。"""
    if not new_id:
        raise ValueError('触发 ID 不能空')
    taken = {t for _i, t in trigger_ids(sess)}
    if new_id in taken and new_id != trig['id']:
        raise ValueError('触发 ID %r 已存在' % new_id)
    idx = trig['index']
    t, m = _trigger_bytes_and_fields(sess, idx)
    raw = bytes(sess.buf[t['start']:t['end']])
    ra, rb = m['id'][0] - t['start'], m['id'][1] - t['start']
    new_raw = raw[:ra] + _str_blob(new_id) + raw[rb:]
    _replace_trigger_element(sess, idx, new_raw, '改触发 ID')
    trig['id'] = new_id
    return new_id


def set_trigger_owner(sess, trig, owner):
    """改触发的所属方（`TriggerType.owner: opt<str>`；None = 地图/无归属）。"""
    idx = trig['index']
    t, m = _trigger_bytes_and_fields(sess, idx)
    off = m['owner'][0]
    rel = off - t['start']
    present = bool(sess.buf[off])
    if present:
        ln = _u64(sess.buf, off + 1)
        old_len = 1 + 8 + ln
    else:
        old_len = 1
    blob = b'\x00' if owner is None else b'\x01' + _str_blob(owner)
    raw = bytes(sess.buf[t['start']:t['end']])
    new_raw = raw[:rel] + blob + raw[rel + old_len:]
    _replace_trigger_element(sess, idx, new_raw, '改触发所属方')
    trig['owner'] = owner
    return owner


# ---------------- 全局 / 局部变量（TriggerRuntime.globals_set / locals_set） ----------------
_VAR_FIELD = {'globals': 'globals_set', 'locals': 'locals_set'}


def _var_seq(sess, which):
    """→ (计数偏移, 元素数)。元素是 u32，紧跟 8 字节计数之后。"""
    path = ['sim', 'trigger_runtime', _VAR_FIELD[which]]
    off, _e, _t = sess.walker.resolve(path)
    return off, _u64(sess.buf, off)


def variables(sess, which):
    """→ [u32, ...]，`which` = 'globals' | 'locals'。"""
    off, n = _var_seq(sess, which)
    if not n:
        return []
    return list(struct.unpack_from('<%dI' % n, sess.buf, off + 8))


def add_variable(sess, which, value):
    off, n = _var_seq(sess, which)
    _edit_many(sess, [(off, off + 8 + 4 * n, 0, struct.pack('<I', int(value)), n + 1)])
    verify_all(sess, '加变量')
    return n


def set_variable(sess, which, i, value):
    off, n = _var_seq(sess, which)
    if not (0 <= i < n):
        raise ValueError('变量下标 %d 越界（共 %d 个）' % (i, n))
    _poke(sess, [(off + 8 + 4 * i, struct.pack('<I', int(value)))])


def remove_variable(sess, which, i):
    off, n = _var_seq(sess, which)
    if not (0 <= i < n):
        raise ValueError('变量下标 %d 越界（共 %d 个）' % (i, n))
    _edit_many(sess, [(off, off + 8 + 4 * i, 4, b'', n - 1)])
    verify_all(sess, '删变量')


# ---------------- 标签属性（名字 / repeat / 主触发） ----------------


# ---------------- 关联链：查看与拆链 ----------------
def chain_of(sess, trigger_def, sc=None):
    """→ (所属标签实例下标 or None, 链头, 链 [头→尾])。

    知识库 `c14-触发系统运行机制` §基本结构：链是 `pTag->FirstTrigger->NextTrigger->…`，
    整条链共用**一个**标签；`FirstTrigger` 反而是最下级。
    """
    sc = sc or scan(sess)
    tag_idx = None
    for i, lv in enumerate(sc['tags']):
        if not lv:
            continue
        typ = (sc['tag_types'][lv['type_index']]
               if lv['type_index'] < len(sc['tag_types']) else None)
        if not typ or typ['trigger'] is None:
            continue
        if trigger_def in tag_chain(sc, typ['trigger']):
            tag_idx = i
            break
    if tag_idx is None:
        return None, None, []
    typ = sc['tag_types'][sc['tags'][tag_idx]['type_index']]
    return tag_idx, typ['trigger'], tag_chain(sc, typ['trigger'])


def detach_trigger(sess, trigger_def):
    """把一条触发**从链上摘下来**（变成自己一条链/或没有链）。

    做三件事：① 让它自己的下级（`linked` 指向它的那条）改指向它的上级，链不断；
    ② 它的 `linked` 清空（变成链头）；③ 原标签若有别的成员，主触发改指原来的下级，
    否则把主触发指向它自己（它就是新链头）。
    """
    sc = scan(sess)
    tag_idx, head, chain = chain_of(sess, trigger_def, sc)
    prev_of = sc['triggers'][trigger_def]['linked']
    child = next((i for i, t in enumerate(sc['triggers'])
                  if t['linked'] == trigger_def and i != trigger_def), None)
    # ① 子 → 父
    if child is not None:
        _set_linked(sess, child, prev_of)
    # ② 自己变链头
    _set_linked(sess, trigger_def, None)
    # ③ 标签主触发
    if tag_idx is not None:
        typ_def = sc['tags'][tag_idx]['type_index']
        if sc['tag_types'][typ_def]['trigger'] == trigger_def:
            _set_tag_main(sess, sc['tags'][tag_idx]['type_index'], child)
    # ④ 它现在没有标签父级了 —— 按知识库，只有"下级触发"可以没标签，
    #    独立出来的触发必须有自己的标签，否则引擎报"没有标签父级"。
    new_tag = _create_tag_for_existing(sess, trigger_def)
    rebuild_tag_lists(sess)
    ensure_registry(sess)
    verify_all(sess, '从链中摘出')
    return {'tag': tag_idx, 'child': child, 'prev': prev_of, 'new_tag': new_tag}


def _create_tag_for_existing(sess, trigger_def):
    """给一条**已存在**的触发配一个新标签（不新建触发）。

    返回**新标签在 `tags`（存活实例）里的下标** —— 三处追加时一起 +1，
    所以这个下标也正好等于追加前 `len(tags)`。
    ★踩过的坑：以前返回 `len(tag_types)`（定义下标），拿它去索引 `tags` 会越界，
      而且两个表的长度在 SOV 那份档里差 15（定义 253 / 实例 238）。
    """
    sc = scan(sess)
    live = next((i for i, lv in enumerate(sc['live_triggers'])
                 if lv and lv['type_index'] == trigger_def), None)
    if live is None:
        raise ValueError('触发 %d 没有实例，无法设标签父级' % trigger_def)
    tag_id = next_tag_id(sc)
    t_tag = len(sc['tag_types'])
    i_tag = len(sc['tags'])
    trig_id = sc['triggers'][trigger_def]['id']
    _append_many(sess, [
        (sc['tag_types_seq_off'], sc['tag_types_end'], len(sc['tag_types']),
         _tag_type_bytes(tag_id, trig_id, 0, trigger_def)),
        (sc['tags_seq_off'], sc['tags_end'], len(sc['tags']),
         _live_tag_bytes(t_tag, [live])),
        (sc['tag_order_off'], sc['tag_order_off'] + 8 + 8 * len(sc['tag_order']),
         len(sc['tag_order']), struct.pack('<Q', i_tag)),
    ])
    verify_all(sess, '给触发补标签')
    return i_tag
