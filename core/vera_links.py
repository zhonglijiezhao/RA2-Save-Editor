# -*- coding: utf-8 -*-
"""VERA20K 挂接（乘客 / 进驻）：读、装载、卸载。

数据模型（引擎 `PassengerRole`）：

```
PassengerRole {
    role: Role,                       // 枚举：None | Transport{cargo} | Inside{transport_id, open_topped}
    occupants: BuildingOccupants,      // 建筑里的人数：ids: seq<u64> + fire_index
    transporter: opt<u64>,             // 乘客侧：指向运载工具（与 role=Inside 双写）
}
PassengerCargo { passengers: seq<u64>, passenger_sizes: seq<f64>, capacity: u32,
                 size_limit: f64, total_size: i32, carrier_relation: CarrierRelation }
```

★**两端必须同时改**：只改乘客侧（`role=Inside`）或只改运载侧（`cargo.passengers`），
  引擎载入会报"引用缺失"或读档后乘客卡住不动。

★本模块的 `attach()` 是**为自检造数据用的最小实现**：容量/尺寸按 1.0 填，
  真实装载请让游戏自己装（在车里点上下车）。`detach()` 会把乘客清链接并落到空格，
  这才是玩家真正需要的"放出来"。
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

import vera_walk


def _role_off(sess, eid):
    """→ 实体里 `passenger_role` 的绝对偏移。"""
    import vera_occupancy as oc
    for key, start, _e in oc.entity_rows(sess):
        if key == eid:
            f, _x = sess.walker.struct_fields('GameEntity', start)
            m = {n: (a, b, t) for n, a, b, t in f}
            return m['passenger_role'][0]
    raise ValueError('找不到实体 %d' % eid)


def role_of(sess, eid):
    """→ ('none'|'transport'|'inside', 详情 dict)。"""
    off = _role_off(sess, eid)
    tag = struct.unpack_from('<I', sess.buf, off)[0]
    if tag == 0:
        return 'none', {}
    if tag == 2:
        tid = struct.unpack_from('<Q', sess.buf, off + 4)[0]
        open_top = bool(sess.buf[off + 12])
        return 'inside', {'transport': tid, 'open_topped': open_top}
    if tag == 1:
        o = off + 4
        n = struct.unpack_from('<Q', sess.buf, o)[0]
        o += 8
        pids = [struct.unpack_from('<Q', sess.buf, o + 8 * k)[0] for k in range(n)]
        return 'transport', {'passengers': pids}
    return 'other(%d)' % tag, {}


def passengers(sess):
    """→ [(运载工具 id, 类型名, [乘客 id...])]，只列真正有货的。"""
    import vera_read
    objs, _c = vera_read.objects(sess)
    by = {o['id']: o for o in objs}
    out = []
    for o in objs:
        kind, info = role_of(sess, o['id'])
        if kind == 'transport' and info.get('passengers'):
            out.append((o['id'], o['type'],
                        [(pid, by[pid]['type'] if pid in by else '?')
                         for pid in info['passengers']]))
    return out


def _write_role_none(sess, eid):
    """把乘客的 role 复位成 None（保留 occupants / transporter=None 的正确形状）。"""
    off = _role_off(sess, eid)
    # None = tag(4) + occupants(seq 空: 8 + fire_index 4) + transporter None(1)
    body = struct.pack('<I', 0) + struct.pack('<Q', 0) + struct.pack('<i', 0) + b'\x00'
    edits = [(0, off, _role_len(sess, off), body, 0)]
    _apply(sess, edits)


def _role_len(sess, off):
    """当前 role 值的总长度（含 occupants 与 transporter）。"""
    tag = struct.unpack_from('<I', sess.buf, off)[0]
    o = off + 4
    if tag == 1:                                   # Transport{cargo}
        n = struct.unpack_from('<Q', sess.buf, o)[0]
        o += 8 + 8 * n
        ns = struct.unpack_from('<Q', sess.buf, o)[0]
        o += 8 + 8 * ns                            # passenger_sizes
        o += 4 + 8 + 4                             # capacity + size_limit + total_size
        t2 = struct.unpack_from('<I', sess.buf, o)[0]
        o += 4 + (9 if t2 == 1 else 0)             # carrier_relation
    elif tag == 2:                                 # Inside{transport_id, open_topped}
        o += 8 + 1
    # occupants
    nid = struct.unpack_from('<Q', sess.buf, o)[0]
    o += 8 + 8 * nid + 4
    # transporter: opt<u64>
    o += 9 if sess.buf[o] else 1
    return o - off


def _apply(sess, edits, patches=()):
    import vera_occupancy as oc
    oc.apply_batch(sess, edits, patches)


def attach(sess, passenger, carrier, size=1.0):
    """把 `passenger` 装进 `carrier`（**造数据用**；真实装载请让游戏自己装）。

    两端一起写：乘客 `role=Inside{transport}`、`transporter=Some`；
    运载工具 `role=Transport{cargo}`（若还没货就给它建一份）。
    """
    pid, cid = passenger['id'], carrier['id']
    edits = []
    # ① 乘客侧：role = Inside{cid}
    off = _role_off(sess, pid)
    old_len = _role_len(sess, off)
    occ_n = struct.unpack_from('<Q', sess.buf, off + 4)[0]
    occ_body = bytes(sess.buf[off + 4:off + 4 + 8 + 8 * occ_n + 4])
    trans_off = off + 4 + 8 + 8 * occ_n + 4
    body = (struct.pack('<I', 2) + struct.pack('<Q', cid) + b'\x00'
            + occ_body + b'\x01' + struct.pack('<Q', cid))
    edits.append((0, off, old_len, body, 0))
    # ② 运载侧：role = Transport{cargo + [pid]}
    coff = _role_off(sess, cid)
    c_len = _role_len(sess, coff)
    kind, info = role_of(sess, cid)
    if kind == 'transport':
        base = info.get('passengers', [])
        new_ps = base + [pid]
        sizes = info.get('sizes') or [size] * len(base)
        new_sizes = list(sizes) + [size]
        total = sum(new_sizes)
        cargo = _cargo_body(new_ps, new_sizes, max(total, 1), total)
    else:
        cargo = _cargo_body([pid], [size], 1, size)
    cocc_n = struct.unpack_from('<Q', sess.buf, coff + 4)[0]
    cocc_body = bytes(sess.buf[coff + 4:coff + 4 + 8 + 8 * cocc_n + 4])
    ctrans = coff + 4 + 8 + 8 * cocc_n + 4
    cbody = (struct.pack('<I', 1) + cargo + cocc_body
             + (b'\x01' + struct.pack('<Q', sess.buf[ctrans + 1:ctrans + 9])
                if sess.buf[ctrans] else b'\x00'))
    edits.append((0, coff, c_len, cbody, 0))
    # 两处都在同一片区域，按偏移从大到小改
    _apply(sess, sorted(edits, key=lambda x: -x[1]))
    # ③ 装进去的乘客**不再占格**（引擎里"在车里"就是不在占位表里）
    _unregister(sess, pid)
    return {'passenger': pid, 'carrier': cid}


def _unregister(sess, eid):
    """把实体从 占位表 / 原始位 / logic / 显示层 里摘掉（本体保留）。"""
    import vera_occupancy as oc
    occ, _n = oc.occupancy(sess)
    edits = []
    target = None
    for c, items in occ.items():
        if any(i == eid for i, _l in items):
            target = c
            break
    occ_off, _c, _x, occ_rows = oc._seq_region(sess, 'occupancy', 'cells')
    row = next(((a, b) for k, a, b, _i in occ_rows if k == target), None)
    if target is not None and row:
        keep = [(i, l) for (i, l) in occ[target] if i != eid]
        if keep:
            edits.append((0, row[0], row[1] - row[0],
                          struct.pack('<Q', len(keep))
                          + b''.join(struct.pack('<QI', *x) for x in keep), 0))
        else:
            edits.append((occ_off, row[0] - 4, row[1] - (row[0] - 4), b'', 0))
    raw_off, _c2, _x2, raw_rows = oc._seq_region(sess, 'raw_cell_occupation', 'cells')
    rrow = next(((a, b) for k, a, b, _i in raw_rows if k == target), None)
    if target is not None and rrow:
        a = rrow[0]
        v = bytearray(sess.buf[a:rrow[1]])
        v[0] = v[0] & ~oc.BIT_VEHICLE & 0xFF
        v[1] = v[1] & ~oc.BIT_OBJECT & 0xFF
        edits.append((0, a, rrow[1] - a, bytes(v), 0))
    counts = []                       # (计数偏移, 新元素数)
    for name, idx in (('logic', None), ('display', 2)):
        if idx is None:
            a, cnt, _el = oc._sub_seq(sess, name)
        else:
            a, cnt, _el = oc._sub_tuple_seq(sess, name, idx)
        o = a + 8
        for _k in range(cnt):
            if struct.unpack_from('<Q', sess.buf, o)[0] == eid:
                edits.append((a, o, 8, b'', cnt - 1))   # ★计数要一起减
                counts.append((a, cnt - 1))
                break
            o += 8
    if not edits:
        return
    # 计数：整格被删掉时 occupancy 的条目数要减一
    patches = []
    for a_off, cnt_new in counts:
        patches.append((a_off, struct.pack('<Q', cnt_new)))
    gone = (target is not None and row is not None
            and len(occ.get(target, [])) == 1)
    if gone:
        patches.append((occ_off, struct.pack('<Q', max(len(occ_rows) - 1, 0))))
    _apply(sess, sorted(edits, key=lambda x: -x[1]), patches)


def _cargo_body(passengers, sizes, capacity, total):
    b = struct.pack('<Q', len(passengers))
    b += b''.join(struct.pack('<Q', p) for p in passengers)
    b += struct.pack('<Q', len(sizes))
    b += b''.join(struct.pack('<d', s) for s in sizes)
    b += struct.pack('<I', int(capacity)) + struct.pack('<d', float(total))
    b += struct.pack('<i', int(total))
    b += struct.pack('<I', 0)                     # carrier_relation = Outside
    return b


def detach(sess, passenger, cell=None):
    """把乘客从车里**放出来**：清链接 + 落到附近的空格。

    · 乘客侧：`role=None`、`transporter=None`；
    · 运载侧：从 `cargo.passengers` / `passenger_sizes` 摘掉，`total_size` 跟着减；
    · 落地：占位表、原始位、显示层、logic、坐标与海拔都补齐（它原本不在这些表里）。
    """
    import vera_occupancy as oc
    import vera_edit
    pid = passenger['id']
    kind, info = role_of(sess, pid)
    if kind != 'inside':
        raise ValueError('%s（实体 %d）不在任何运载工具里' % (passenger['type'], pid))
    cid = info['transport']
    ck, cinfo = role_of(sess, cid)
    if ck != 'transport':
        raise ValueError('运载工具 %d 的 cargo 读不出来（%s）' % (cid, ck))
    pids = list(cinfo.get('passengers', []))
    if pid not in pids:
        raise ValueError('运载工具 %d 的货单里没有 %d' % (cid, pid))
    # 落点：不给就找运载工具旁边第一个空格
    occ, _n = oc.occupancy(sess)
    if cell is None:
        car = next(o for o in oc._objects_cache(sess) if o['id'] == cid)
        base = (car['rx'], car['ry'])
        bd = oc.placement_bounds(sess)
        rawg, _r = oc.raw(sess)
        # ★卸载落点不要求"整数格"（车本身常常就在半格上），只要在图内、空格、
        #   地形可通行。按"距车最近"顺延找。
        # 两档：先要"空 + 图内 + 地形可通行"；实在没有就退到"空 + 图内"。
        # ★`movement_classes` 是引擎**运行时**的通行类（有人/有建筑就是 0），
        #   当"地形"用并不可靠，所以它只做优先档，不做硬门槛。
        fallback = None
        for r in range(1, 8):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    c2 = (base[0] + dx, base[1] + dy)
                    if c2 in occ:
                        continue
                    rv = rawg.get(c2) or {}
                    if (rv.get('ground') or 0) or (rv.get('deck') or 0):
                        continue
                    if not oc.cell_ok(bd, [c2]):
                        continue
                    if fallback is None:
                        fallback = c2
                    try:
                        oc.check_terrain(sess, [c2])
                    except ValueError:
                        continue
                    cell = c2
                    break
                if cell:
                    break
            if cell:
                break
        if cell is None:
            cell = fallback
        if cell is None:
            raise ValueError('运载工具周围 7 格里没有能落脚的空地')
    if occ.get(cell):
        raise ValueError('落点 %s 已经有对象' % (cell,))
    # ★卸载落点不要求"整数格"（车常在半格上），只要在图内
    oc.check_placement(sess, [cell])

    edits = []
    # ① 乘客：role=None + transporter=None
    off = _role_off(sess, pid)
    edits.append((0, off, _role_len(sess, off),
                  struct.pack('<I', 0) + struct.pack('<Q', 0)
                  + struct.pack('<i', 0) + b'\x00', 0))
    # ② 运载：cargo 摘掉一个
    idx = pids.index(pid)
    new_p = [x for x in pids if x != pid]
    sizes = cinfo.get('sizes') or [1.0] * len(pids)
    new_s = [s for i, s in enumerate(sizes) if i != idx]
    coff = _role_off(sess, cid)
    c_len = _role_len(sess, coff)
    cocc_n = struct.unpack_from('<Q', sess.buf, coff + 4)[0]
    cocc_body = bytes(sess.buf[coff + 4:coff + 4 + 8 + 8 * cocc_n + 4])
    ctrans = coff + 4 + 8 + 8 * cocc_n + 4
    cargo = (_cargo_body(new_p, new_s, max(len(new_p), 1), sum(new_s)) if new_p
             else struct.pack('<Q', 0) + struct.pack('<Q', 0) + struct.pack('<I', 0)
             + struct.pack('<d', 0.0) + struct.pack('<i', 0) + struct.pack('<I', 0))
    cbody = (struct.pack('<I', 1) + cargo + cocc_body
             + (b'\x01' + struct.pack('<Q', sess.buf[ctrans + 1:ctrans + 9])
                if sess.buf[ctrans] else b'\x00'))
    edits.append((0, coff, c_len, cbody, 0))
    # ③ 落地：占位 / 原始位 / 显示层 / logic / 坐标
    occ_off, _c, _x, occ_rows = oc._seq_region(sess, 'occupancy', 'cells')
    edits.append((occ_off, occ_rows[-1][2] if occ_rows else occ_off + 8, 0,
                  struct.pack('<HH', cell[0], cell[1]) + struct.pack('<Q', 1)
                  + struct.pack('<QI', pid, 0), len(occ_rows) + 1))
    raw_off, _c2, _x2, raw_rows = oc._seq_region(sess, 'raw_cell_occupation', 'cells')
    bit = oc.BIT_VEHICLE if passenger['cat'] == 'Unit' else (
        oc.BIT_OBJECT if passenger['cat'] == 'Aircraft' else 0)
    edits.append((raw_off, raw_rows[-1][2] if raw_rows else raw_off + 8, 0,
                  struct.pack('<HH', cell[0], cell[1]) + bytes([bit, 0, 0, 0]),
                  len(raw_rows) + 1))
    # logic / 显示层：**已经在了就别重复追加**（重复会让引擎的显示层校验变脏）
    l_off, l_n, _le = oc._sub_seq(sess, 'logic')
    in_logic = any(struct.unpack_from('<Q', sess.buf, l_off + 8 + 8 * k)[0] == pid
                   for k in range(l_n))
    if not in_logic:
        edits.append((l_off, l_off + 8 + 8 * l_n, 0, struct.pack('<Q', pid), l_n + 1))
    d_off, d_n, _de = oc._sub_tuple_seq(sess, 'display', 2)
    in_disp = any(struct.unpack_from('<Q', sess.buf, d_off + 8 + 8 * k)[0] == pid
                  for k in range(d_n))
    if not in_disp:
        edits.append((d_off, d_off + 8 + 8 * d_n, 0, struct.pack('<Q', pid), d_n + 1))

    patches = []
    fo = oc.entity_field_offsets(sess, pid)
    # ★★★必须清 `lifecycle.in_limbo` 并置 `cell_marked`：
    #   在车里的乘客是"limbo 状态"（不在世界），引擎既不画也不让它被选中。
    #   玩家实测：只清挂接、不改这两个标志 ⇒ 车空了但 9 个 E1 一个都找不到。
    try:
        ef, _x = sess.walker.struct_fields('GameEntity', fo['start'])
        em = {n: (a, b, t) for n, a, b, t in ef}
        lf, _x2 = sess.walker.struct_fields('ObjectLifecycle', em['lifecycle'][0])
        lm = {n: (a, b, t) for n, a, b, t in lf}
        patches.append((lm['in_limbo'][0], b'\x00'))
        patches.append((lm['cell_marked'][0], b'\x01'))
        # 任务号：在车里常是 "Enter(7)/滚回"，出来以后应当"守卫(5)"，
        # 否则一卸车就往别处跑，玩家会以为放错地方了。
        mo = em.get('mission')
        if mo is not None:
            moff = mo[0]
            cur = struct.unpack_from('<i', sess.buf, moff)[0]
            if cur != 5:
                patches.append((moff, struct.pack('<i', 5)))
    except Exception:                                  # noqa: BLE001
        _swallow()
    patches.append((fo['start'] + fo['rx'], struct.pack('<H', cell[0])))
    patches.append((fo['start'] + fo['ry'], struct.pack('<H', cell[1])))
    lvl = oc.terrain_level_at(sess, cell[0], cell[1])
    if lvl is not None:
        patches.append((fo['start'] + fo['z'], bytes([lvl & 0xFF])))
        if fo.get('exact_z') is not None:
            patches.append((fo['start'] + fo['exact_z'], struct.pack('<i', lvl * 104)))

    oc.apply_batch(sess, sorted(edits, key=lambda x: -x[1]), patches)
    for o in oc._objects_cache(sess):
        if o['id'] == pid:
            o['rx'], o['ry'] = cell
    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '卸载后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return {'passenger': pid, 'carrier': cid, 'cell': cell}
