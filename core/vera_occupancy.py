"""VERA20K 占用格模型（只读体检 + 单元格级编辑的基础设施）。

★★ 存档里到底有哪几套"格子账"
    `sim.substrate` 下五个稀疏 map，键都是格子坐标 (u16,u16)：

    · `occupancy.cells`        格子 → 占位对象列表 [(entity_id, layer)]，
                               layer 是 `MovementLayer`（Ground / Bridge）。
                               等价于原版 CellClass 的 FirstObject / AltObject 链表。
    · `raw_cell_occupation.cells`  格子 → { ground:u8, deck:u8,
                               ground_infantry_owner, deck_infantry_owner }。
                               两个位面各自的**类别位掩码** + 步兵按格记的业主。
    · `hidden_occupation.cells`    格子 → u32（隐形/潜水那类"看不见但仍占着"的掩码）
    · `air_slots.cells`            格子 → u64（空中槽位占用）
    · `base_reservations.masks`    格子 → u32（基地建造预留）

★★ 类别位（`sim/occupancy.rs`）
    0x20 = 载具（UnitClass::Put/Remove），0x40 = 落地的飞机（ObjectClass），
    0x80 = 建筑（BuildingClass）。步兵不占位掩码，而是按子格写
    `infantry_raw_occupation_mask(sub_x, sub_y)` + 业主。

★★ 为什么先做"体检"而不是直接写
    载入时 `OccupancyGrid::validate_memberships()`（`sim/occupancy.rs`）会逐个格子检查：
    引用的对象必须存在、同一个 (layer, id) 不能重复 —— 违反了就直接
    "載入遊戲發生錯誤"。而占位**位掩码**没人校验，写错了游戏照进，但寻路/建造/踩踏
    全乱。所以任何"挪位/克隆/删除"之前，先能把这些账对上，再谈改。
"""

import struct

import vera_walk
from vera_layout import Type

BIT_VEHICLE = 0x20
BIT_OBJECT = 0x40     # 落地的飞机
BIT_BUILDING = 0x80

LAYER_NAMES = ('Ground', 'Bridge')

GRIDS = (
    ('occupancy', 'cells'),
    ('raw_cell_occupation', 'cells'),
    ('hidden_occupation', 'cells'),
    ('air_slots', 'cells'),
    ('base_reservations', 'masks'),
)


def _u16(buf, off):
    return struct.unpack_from('<H', buf, off)[0]


def _read(w, t, off):
    """在偏移处读一个"键"值（叶子或元组），返回 (值, 新偏移)。"""
    if t.kind == 'leaf':
        return w.read_at(t, off)
    if t.kind == 'tuple':
        vals = []
        for ft in t.a:
            v, off = _read(w, ft, off)
            vals.append(v)
        return tuple(vals), off
    raise vera_walk.Desync(off, '这个网格的键不是 (u16,u16)（%r）' % (t,))


def _grid(sess, name, field):
    """→ {格子: {'start','end','value_t','raw'}}。raw 是该值在文件里的起止。"""
    path = ['sim', 'substrate', name, field]
    w = sess.walker
    info = w.locate(path)
    if info['type'].kind != 'map':
        raise vera_walk.Desync(info['start'], '%s.%s 不是 map' % (name, field))
    ot = info['type']
    key_t, val_t = ot.a, ot.b
    o = info['start'] + 8
    out = {}
    meta = {}
    for _ in range(info['count']):
        key, o = _read(w, key_t, o)
        start = o
        o = w._value(val_t, o, 1)
        out[key] = (start, o)
        meta[key] = val_t
    return out, info['count']


# ---------------- 三套主要网格的解析 ----------------
def occupancy(sess):
    """格子 → [(entity_id, layer)]，顺序就是存档里的顺序（= 原版链表序）。"""
    cells, n = _grid(sess, 'occupancy', 'cells')
    w = sess.walker
    out = {}
    for key, (a, b) in cells.items():
        fields, _e = w.struct_fields('CellOccupancy', a)
        occ_off = fields[0][1]                    # 只有 occupants 一个字段
        cnt = struct.unpack_from('<Q', sess.buf, occ_off)[0]
        o = occ_off + 8
        items = []
        for _ in range(cnt):
            ef, o = w.struct_fields('CellOccupant', o)
            m = {n: (x, y, t) for n, x, y, t in ef}
            eid = struct.unpack_from('<Q', sess.buf, m['entity_id'][0])[0]
            layer = struct.unpack_from('<I', sess.buf, m['layer'][0])[0]
            items.append((eid, layer))
        out[key] = items
    return out, n


def raw(sess):
    """格子 → {'ground','deck','ground_owner','deck_owner',...偏移}"""
    cells, n = _grid(sess, 'raw_cell_occupation', 'cells')
    w = sess.walker
    out = {}
    for key, (a, b) in cells.items():
        f, _e = w.struct_fields('RawCellOccupation', a)
        m = {name: (x, y, t) for name, x, y, t in f}
        item = {'start': a, 'end': b,
                'ground': sess.buf[m['ground'][0]],
                'deck': sess.buf[m['deck'][0]],
                'ground_off': m['ground'][0], 'deck_off': m['deck'][0],
                'ground_owner': None, 'deck_owner': None}
        for fld, slot in (('ground_infantry_owner', 'ground_owner'),
                          ('deck_infantry_owner', 'deck_owner')):
            o, _y, t = m[fld]
            if t.kind == 'opt' and sess.buf[o]:
                item[slot] = struct.unpack_from('<I', sess.buf, o + 1)[0]
        out[key] = item
    return out, n


def hidden(sess):
    cells, n = _grid(sess, 'hidden_occupation', 'cells')
    return {k: struct.unpack_from('<I', sess.buf, a)[0] for k, (a, b) in cells.items()}, n


def air(sess):
    cells, n = _grid(sess, 'air_slots', 'cells')
    return {k: struct.unpack_from('<Q', sess.buf, a)[0] for k, (a, b) in cells.items()}, n


def base(sess):
    cells, n = _grid(sess, 'base_reservations', 'masks')
    return {k: struct.unpack_from('<I', sess.buf, a)[0] for k, (a, b) in cells.items()}, n


# ---------------- 体检 ----------------
def check(sess, objects=None):
    """把"实体 ↔ 格网"的账对一遍 → (问题列表, 统计 dict)。

    查的是**引擎自己会拒载或会乱**的三类：
      ① 格子引用了不存在的对象（`validate_memberships` 直接拒载）
      ② 同一格里同一层出现两次同一个对象（同样拒载）
      ③ 位掩码与占位列表不一致：格里有载具/飞机/建筑却没置位，或置了位却没有对应对象
         （引擎不查，但寻路、建造、踩踏都会错）
    """
    import vera_edit  # 只为拿 houses/objects 的现有实现，避免循环依赖
    import vera_read

    problems = []
    if objects is None:
        objects, _cats = vera_read.objects(sess)
    by_id = {o['id']: o for o in objects}

    occ, n_occ = occupancy(sess)
    rawg, n_raw = raw(sess)
    hid, n_hid = hidden(sess)
    airg, n_air = air(sess)
    baseg, n_base = base(sess)

    # ① ② 占位列表
    refs = {}
    for cell, items in occ.items():
        seen = set()
        for eid, layer in items:
            if eid not in by_id:
                problems.append('格子 %s 引用了不存在的对象 %d（载入会被拒）' % (cell, eid))
                continue
            key = (layer, eid)
            if key in seen:
                problems.append('格子 %s 同一层重复登记对象 %d' % (cell, eid))
            seen.add(key)
            refs.setdefault(eid, []).append((cell, layer))

    # ③ 位掩码 vs 列表
    cat_bit = {'Unit': BIT_VEHICLE, 'Aircraft': BIT_OBJECT, 'Structure': BIT_BUILDING}
    for cell, item in rawg.items():
        items = occ.get(cell, [])
        want = {'Ground': 0, 'Bridge': 0}
        for eid, layer in items:
            o = by_id.get(eid)
            if o and o['cat'] in cat_bit:
                name = LAYER_NAMES[layer] if layer < len(LAYER_NAMES) else 'Ground'
                want[name] |= cat_bit[o['cat']]
        for plane, idx_field in (('Ground', 'ground'), ('Bridge', 'deck')):
            have = item[idx_field]
            miss = want[plane] & ~have
            extra = have & ~want[plane] & (BIT_VEHICLE | BIT_OBJECT | BIT_BUILDING)
            if miss:
                problems.append('格子 %s %s 少了位 0x%02X（有对象但没置位）'
                                % (cell, plane, miss))
            if extra:
                problems.append('格子 %s %s 多了位 0x%02X（没有对应对象却置了位）'
                                % (cell, plane, extra))

    # 反向：有对象但在格网里没有登记
    for o in objects:
        if o['id'] not in refs:
            problems.append('对象 %d（%s）在占用格里没有登记' % (o['id'], o['type']))

    stats = {'occupancy_cells': n_occ, 'raw_cells': n_raw, 'hidden_cells': n_hid,
             'air_cells': n_air, 'base_cells': n_base, 'objects': len(objects),
             'problems': len(problems)}
    return problems, stats


# ---------------- 单元格级写入（挪位的底座） ----------------
def _ordered_cells(sess, grid, field):
    """→ [(键, 值起, 值止, 索引)]，顺序 = 文件顺序（也就是 map 的插入序）。"""
    path = ['sim', 'substrate', grid, field]
    w = sess.walker
    info = w.locate(path)
    ot = info['type']
    key_t, val_t = ot.a, ot.b
    o = info['start'] + 8
    out = []
    for i in range(info['count']):
        key, o = _read(w, key_t, o)
        start = o
        o = w._value(val_t, o, 1)
        out.append((key, start, o, i))
    return out


def _cell_index(sess, grid, field, cell):
    for key, _a, _b, i in _ordered_cells(sess, grid, field):
        if key == cell:
            return i
    return None


def _occupant_index(sess, cell, eid, layer=None):
    """→ (格子索引, 占位列表里的下标)；不在就 None。"""
    for key, start, _end, i in _ordered_cells(sess, 'occupancy', 'cells'):
        if key != cell:
            continue
        path = ['sim', 'substrate', 'occupancy', 'cells', i, 'occupants']
        w = sess.walker
        cnt = struct.unpack_from('<Q', sess.buf, w.locate(path)['start'])[0]
        o = start
        fields, _e = w.struct_fields('CellOccupancy', start)
        o = fields[0][1] + 8
        for j in range(cnt):
            ef, o = w.struct_fields('CellOccupant', o)
            m = {n: (x, y, t) for n, x, y, t in ef}
            this_id = struct.unpack_from('<Q', sess.buf, m['entity_id'][0])[0]
            this_layer = struct.unpack_from('<I', sess.buf, m['layer'][0])[0]
            if this_id == eid and (layer is None or this_layer == layer):
                return i, j
    return None


def _drop_membership(sess, cell, eid, layer):
    """从格子的占位列表里去掉 (eid, layer)；空了就把整个格子从 map 里删掉。"""
    import vera_edit
    hit = _occupant_index(sess, cell, eid, layer)
    if hit is None:
        return False
    i, j = hit
    path = ['sim', 'substrate', 'occupancy', 'cells', i, 'occupants']
    n_before = sess.walker.locate(path)['count']
    vera_edit.remove_element(sess, path, j, check=False)
    if n_before == 1:                       # 空了：连格子一起删（引擎也会这么收拾）
        vera_edit.remove_element(sess, ['sim', 'substrate', 'occupancy', 'cells'], i,
                                 check=False)
    return True


def _add_membership(sess, cell, eid, layer):
    """把 (eid, layer) 追加到格子的占位列表；格子不存在就先建一个。"""
    import vera_edit
    idx = _cell_index(sess, 'occupancy', 'cells', cell)
    if idx is None:
        info = sess.walker.locate(['sim', 'substrate', 'occupancy', 'cells'])
        key = struct.pack('<HH', cell[0], cell[1])
        val = struct.pack('<Q', 1) + struct.pack('<QI', eid, layer)
        vera_edit.insert_element(sess, ['sim', 'substrate', 'occupancy', 'cells'],
                                 info['count'], key + val, check=False)
        return
    path = ['sim', 'substrate', 'occupancy', 'cells', idx, 'occupants']
    cnt = sess.walker.locate(path)['count']
    vera_edit.insert_element(sess, path, cnt, struct.pack('<QI', eid, layer), check=False)


def _set_raw_bit(sess, cell, plane, bit, on):
    """在 `raw_cell_occupation` 的某个位面上置/清一个类别位；格子不存在就建一个空记录。"""
    import vera_edit
    grid, _n = raw(sess)
    idx = None
    for key, start, _end, i in _ordered_cells(sess, 'raw_cell_occupation', 'cells'):
        if key == cell:
            idx = i
            break
    if idx is None:
        if not on:
            return
        # RawCellOccupation = ground:u8, deck:u8, 两个 Option<InternedId>（各 1 字节 tag=0）
        key = struct.pack('<HH', cell[0], cell[1])
        val = bytes([0, 0, 0, 0])
        if plane == 'Ground':
            val = bytes([bit, 0, 0, 0])
        else:
            val = bytes([0, bit, 0, 0])
        info = sess.walker.locate(['sim', 'substrate', 'raw_cell_occupation', 'cells'])
        vera_edit.insert_element(sess, ['sim', 'substrate', 'raw_cell_occupation', 'cells'],
                                 info['count'], key + val, check=False)
        return
    item = grid[cell]
    off = item['ground_off'] if plane == 'Ground' else item['deck_off']
    old = sess.buf[off]
    new = (old | bit) if on else (old & ~bit & 0xFF)
    if new == old:
        return
    buf = bytearray(sess.buf)
    buf[off] = new
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def move_unit(sess, obj, rx, ry):
    """把 1×1 的**载具**挪到另一个空格（同层）。返回新的 (rx, ry)。

    ★只做载具：
      · 建筑占多格，格子集合来自 foundation，得先拿到尺寸（下一步）；
      · 步兵不占类别位，而是写"子格掩码 + 业主"，还要跟着 sub_x/sub_y 算（下一步）；
      · 飞机在 air_slots 里另有账（下一步）。
    挪的时候要把账同时改三处：占位列表（两层都查）、位掩码、实体坐标；
    改完整份走查 + `check()` 体检，任何一项不过就抛错、由调用方丢弃。
    """
    import vera_edit
    if obj['cat'] != 'Unit':
        raise ValueError('现在只支持载具（这个对象是 %s）' % obj['cat'])
    if (obj['rx'], obj['ry']) == (rx, ry):
        return rx, ry
    occ, _n = occupancy(sess)
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 上已经有 %d 个对象，先挑个空格'
                         % (rx, ry, len(occ[(rx, ry)])))
    # 原来在哪一层
    layer = 0
    for l_cell, items in occ.items():
        for eid, lay in items:
            if eid == obj['id'] and l_cell == (obj['rx'], obj['ry']):
                layer = lay
    plane = 'Bridge' if layer == 1 else 'Ground'

    _drop_membership(sess, (obj['rx'], obj['ry']), obj['id'], layer)
    _add_membership(sess, (rx, ry), obj['id'], layer)
    # 旧格的位：如果已经没有同层载具了就清掉
    occ2, _n = occupancy(sess)
    still = any(True for eid, lay in occ2.get((obj['rx'], obj['ry']), [])
                if lay == layer)
    _set_raw_bit(sess, (obj['rx'], obj['ry']), plane, BIT_VEHICLE, still)
    _set_raw_bit(sess, (rx, ry), plane, BIT_VEHICLE, True)

    # 实体坐标（Position.rx / ry 都是 u16）
    buf = bytearray(sess.buf)
    buf[obj['rx_off']:obj['rx_off'] + 2] = struct.pack('<H', rx)
    buf[obj['ry_off']:obj['ry_off'] + 2] = struct.pack('<H', ry)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '挪位后长度对不上（%d / %d）' % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    return rx, ry
