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
    """→ {格子: (值起, 值止)}，与 `_ordered_cells` 共用同一份缓存。"""
    rows = _ordered_cells(sess, name, field)
    return {k: (a, b) for k, a, b, _i in rows}, len(rows)


# ---------------- 三套主要网格的解析 ----------------
_PARSE_CACHE = {}


def occupancy(sess):
    """格子 → [(entity_id, layer)]，顺序就是存档里的顺序（= 原版链表序）。

    ★按 walker 缓存解析结果：一次操作里 `occupancy()` 通常被调 3 次以上，
      每次都重新解 1.1 万格（80MB 档约 8 秒）纯属浪费。
    """
    ck = (id(sess.walker), 'occupancy')
    hit = _PARSE_CACHE.get(ck)
    if hit is not None:
        return hit[1], hit[2]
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
    if len(_PARSE_CACHE) > 8:
        _PARSE_CACHE.clear()
    _PARSE_CACHE[ck] = (sess.walker, out, n)
    return out, n


def raw(sess):
    """格子 → {'ground','deck','ground_owner','deck_owner',...偏移}（同样带缓存）"""
    ck = (id(sess.walker), 'raw')
    hit = _PARSE_CACHE.get(ck)
    if hit is not None:
        return hit[1], hit[2]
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
    if len(_PARSE_CACHE) > 8:
        _PARSE_CACHE.clear()
    _PARSE_CACHE[ck] = (sess.walker, out, n)
    return out, n


def hidden(sess):
    cells, n = _grid(sess, 'hidden_occupation', 'cells')
    return {k: struct.unpack_from('<I', sess.buf, a)[0] for k, (a, b) in cells.items()}, n


def air(sess):
    ck = (id(sess.walker), 'air')
    hit = _PARSE_CACHE.get(ck)
    if hit is not None:
        return hit[1], hit[2]
    cells, n = _grid(sess, 'air_slots', 'cells')
    out = {k: struct.unpack_from('<Q', sess.buf, a)[0] for k, (a, b) in cells.items()}
    if len(_PARSE_CACHE) > 8:
        _PARSE_CACHE.clear()
    _PARSE_CACHE[ck] = (sess.walker, out, n)
    return out, n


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
    warnings = []
    bit_issues = []
    layer_map = {}
    unknown_ids = set()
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
            # ★位掩码与占位列表不一致 ⇒ **只记提示**，不算载入错误：
            #   引擎从不校验这两位（它只校验"格子→对象"的引用完整性），
            #   实测玩家正式存档里就有 18 格"多了位"、1 格"少了位"，游戏照进。
            #   位错了会影响寻路/建造的观感，但不拦载入。
            if miss:
                bit_issues.append('格子 %s %s 少了位 0x%02X（有对象但没置位）'
                                  % (cell, plane, miss))
            if extra:
                bit_issues.append('格子 %s %s 多了位 0x%02X（没有对应对象却置了位）'
                                  % (cell, plane, extra))

    # ④ 坐标与占位格是否一致（1×1 才成立；建筑占多格，跳过）
    where = {}
    for cell, items in occ.items():
        for eid, _l in items:
            where.setdefault(eid, []).append(cell)
    for o in objects:
        if o['cat'] not in ('Unit', 'Infantry', 'Aircraft'):
            continue
        cells = where.get(o['id'], [])
        if len(cells) == 1 and cells[0] != (o['rx'], o['ry']):
            problems.append('对象 %d（%s）坐标 (%d,%d) 与占位格 %s 不一致'
                            % (o['id'], o['type'], o['rx'], o['ry'], cells[0]))

    # 反向：有对象但在格网里没有登记
    #   ★**空中单位本来就不在占位列表里**：悬停的（JUMPJET/浮空盘/飞艇）只占
    #   `air_slots` 的 AltObject，或者干脆只活在 logic 里；引擎的
    #   `validate_memberships` 只查"格子→对象"，不要求"对象→格子"。
    slot_ids = {v for v in airg.values()}
    # ★只对**活动对象**（在 `logic` 表里）要求占位登记。
    #   实测 80MB 正式包存档：1173 个"没登记"的对象**全部不在 logic 里** ——
    #   墙（GAFWLL/GAWALL/NAWALL 上千个）、待命奴隶（SLAV）、飞行中的 V3 火箭，
    #   都是静态/待命对象，引擎本来就不要求它们占格。不加这条，体检会误报上千条。
    active = set()
    try:
        a0, cnt0, _elem = _sub_seq(sess, 'logic')
        o = a0 + 8
        for _k in range(cnt0):
            active.add(struct.unpack_from('<Q', sess.buf, o)[0])
            o += 8
    except Exception:                                  # noqa: BLE001
        active = None
    for o in objects:
        if o['id'] in refs:
            continue
        if o['id'] in slot_ids:
            continue
        # `air_spatial_bucket` 有值 ⇒ 真的在天上，本来就不在占位列表里
        if o.get('airborne') or o.get('passenger') or o['cat'] == 'Aircraft':
            continue
        if active is not None and o['id'] not in active:
            continue                    # 非活动对象（墙/待命/飞行中），不要求占位
        problems.append('对象 %d（%s）在占用格里没有登记' % (o['id'], o['type']))

    # ⑤ 建筑动画槽：同一个动画不能挂两座建筑（引擎 DuplicateBuildingSlotAnim 直接拒载）
    try:
        anims_in_store = set()
        aoff, _ae, at = sess.walker.resolve(['sim', 'substrate', 'anims'])
        ao = aoff + 8
        for _k in range(struct.unpack_from('<Q', sess.buf, aoff)[0]):
            anims_in_store.add(struct.unpack_from('<Q', sess.buf, ao)[0])
            ao = sess.walker._value(at.b, ao + 8, 1)
        seen = {}
        for (bid, slot), aid in building_anim_refs(sess).items():
            if aid not in anims_in_store:
                problems.append('建筑 %d 槽 %d 指向不存在的动画 %d（载入会被拒）'
                                % (bid, slot, aid))
            if aid in seen:
                problems.append('动画 %d 同时属于 建筑%d槽%d 和 建筑%d槽%d（载入会被拒）'
                                % (aid, seen[aid][0], seen[aid][1], bid, slot))
            seen[aid] = (bid, slot)
    except Exception as e:
        problems.append('动画槽检查失败：%s' % e)

    # ⑥ 空中槽位：引用的对象必须存在，且对象坐标必须就是那格（AltObject 是按格记的）
    for cell, aid in airg.items():
        o = by_id.get(aid)
        if o is None:
            problems.append('空中槽位 %s 引用了不存在的对象 %d（载入会被拒）' % (cell, aid))
        elif (o['rx'], o['ry']) != cell:
            problems.append('对象 %d（%s）占了空中槽位 %s，但它的坐标是 (%d,%d)'
                            % (aid, o['type'], cell, o['rx'], o['ry']))

    # ⑦ 显示层：引用的对象必须存在；同一对象不该跨两层
    #   ★显示层放的是**全局对象 id**，不只实体 —— 动画（anims）也在里面
    #   （实测：某档 display[2] 里 194/196/200 全是 AnimStore 的动画）。
    import struct as _st
    known_ids = set(by_id)
    #   只查动画库（实体 + 动画就覆盖了绝大多数显示对象）；地形/抛射体/波那些
    #   定位一次要 8 秒，而认不出的 id 本来就只记"提示"，不值这个代价。
    for store in ('anims', 'voxel_anims'):
        try:
            a2, n2, _k2, v2 = _sub_map(sess, store)
            o2 = a2 + 8
            for _k in range(n2):
                known_ids.add(_st.unpack_from('<Q', sess.buf, o2)[0])
                o2 = sess.walker._value(v2, o2 + 8, 1)
        except Exception:                                  # noqa: BLE001
            _swallow()
    for layer in range(5):
        try:
            d0, n, _et = _sub_tuple_seq(sess, 'display', layer)
        except Exception:                                  # noqa: BLE001
            continue
        o = d0 + 8
        for k in range(n):
            did = _st.unpack_from('<Q', sess.buf, o + 8 * k)[0]
            if did not in known_ids:
                unknown_ids.add(did)
            elif False:
                # ★不当成硬错误：显示层放的是全局对象 id，我们只能枚举出
                #   实体/动画/地形/抛射体/波这几类；引擎还会认别的注册表
                #   （实测某档 display[2] 里的 186 就查不到，游戏却载得进）。
                #   所以这里只记"可疑"，真正致命的（比如删对象忘了清层）由
                #   `delete_object` 的用例守着。
                warnings.append('显示层 [%d] 引用了本工具认不出的对象 %d'
                                % (layer, did))
            elif did in layer_map.setdefault(did, []):
                pass
            else:
                layer_map[did].append(layer)
    if bit_issues:
        warnings.append('位掩码与占位列表有 %d 处不一致（引擎不校验，不影响载入）；前几条：%s'
                        % (len(bit_issues), ' / '.join(bit_issues[:3])))
    if unknown_ids:
        warnings.append('显示层里有 %d 个本工具认不出的 id（地形/抛射体/波等），不作判断'
                        % len(unknown_ids))
    for did, ls in layer_map.items():
        if len(ls) > 1:
            problems.append('对象 %d 同时出现在显示层 %r' % (did, ls))

    # ⑧ 实体之间的引用不能悬空（引擎 `EntityStore` 校验，实测报
    #    `object N field slave.owner references missing EntityStore object M`）
    for o in objects:
        for field in ('slave_owner', 'transporter', 'bunker_occupant', 'spawn_owner'):
            v = o.get(field)
            if v is not None and v not in by_id:
                problems.append('对象 %d（%s）的 %s 指向不存在的对象 %d（载入会被拒）'
                                % (o['id'], o['type'], field, v))
        for v in o.get('slave_nodes') or []:
            if v not in by_id:
                problems.append('对象 %d 的奴隶登记指向不存在的对象 %d（载入会被拒）'
                                % (o['id'], v))

    stats = {'occupancy_cells': n_occ, 'raw_cells': n_raw, 'hidden_cells': n_hid,
             'air_cells': n_air, 'base_cells': n_base, 'objects': len(objects),
             'problems': len(problems), 'warnings': warnings}
    return problems, stats


# ---------------- 单元格级写入（挪位的底座） ----------------
_GRID_CACHE = {}


def _ordered_cells(sess, grid, field):
    """→ [(键, 值起, 值止, 索引)]，顺序 = 文件顺序（map 的插入序）。

    ★按 walker 缓存：同一个操作里要查好几次（旧格/新格/位掩码/实体坐标…），
      每次都从根 locate 的话，80MB 档一次查 8 秒。缓存后只有第一次付钱。
      任何拼接/改写都会重建 walker ⇒ 键变了 ⇒ 自动失效。
    """
    ck = (id(sess.walker), grid, field)
    hit = _GRID_CACHE.get(ck)
    if hit is not None:
        return hit[1]
    w = sess.walker
    a, _b, t = substrate_fields(sess)[grid]
    if t.kind != 'name':
        raise ValueError('%s 不是结构体' % grid)
    fields, _e = w.struct_fields(t.a, a)
    m = {n: (x, y, tt) for n, x, y, tt in fields}
    off, _b2, ot = m[field]
    key_t, val_t = ot.a, ot.b
    o = off + 8
    out = []
    for i in range(struct.unpack_from('<Q', sess.buf, off)[0]):
        key, o = _read(w, key_t, o)
        start = o
        o = w._value(val_t, o, 1)
        out.append((key, start, o, i))
    if len(_GRID_CACHE) > 8:
        _GRID_CACHE.clear()
    _GRID_CACHE[ck] = (w, out)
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


def move_unit(sess, obj, rx, ry, verify_after=True):
    """把 1×1 的**载具**挪到另一个空格（同层）。返回新的 (rx, ry)。

    ★只做载具：
      · 建筑占多格，格子集合来自 foundation，得先拿到尺寸（下一步）；
      · 步兵不占类别位，而是写"子格掩码 + 业主"，还要跟着 sub_x/sub_y 算（下一步）；
      · 飞机在 air_slots 里另有账（下一步）。
    挪的时候要把账同时改三处：占位列表（两层都查）、位掩码、实体坐标；
    改完整份走查 + `check()` 体检，任何一项不过就抛错、由调用方丢弃。
    """
    import vera_edit
    if obj['cat'] not in ('Unit', 'Aircraft'):
        raise ValueError('挪位请走 move_object（载具/建筑/飞机分派）；这里是 1×1 专用')
    if (obj['rx'], obj['ry']) == (rx, ry):
        return rx, ry
    occ, _n = occupancy(sess)
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 上已经有 %d 个对象，先挑个空格'
                         % (rx, ry, len(occ[(rx, ry)])))
    if obj.get('airborne'):
        return _move_airborne(sess, obj, rx, ry, verify_after=verify_after)
    # 原来在哪一层
    layer = 0
    for l_cell, items in occ.items():
        for eid, lay in items:
            if eid == obj['id'] and l_cell == (obj['rx'], obj['ry']):
                layer = lay
    plane = 'Bridge' if layer == 1 else 'Ground'
    bit = BIT_VEHICLE if obj['cat'] == 'Unit' else BIT_OBJECT
    # 空中槽位（CellClass +0xE0 AltObject）：悬停的步兵/浮空单位不在占位列表里，
    # 只在这个槽里登记。挪位要把它一起带走。
    slots, _sn = air(sess)
    had_slot = slots.get((obj['rx'], obj['ry'])) == obj['id']
    if had_slot and (rx, ry) in slots:
        raise ValueError('目标格 (%d,%d) 的空中槽位已经被对象 %d 占了'
                         % (rx, ry, slots[(rx, ry)]))

    _drop_membership(sess, (obj['rx'], obj['ry']), obj['id'], layer)
    _add_membership(sess, (rx, ry), obj['id'], layer)
    # 旧格的位：只有"这一格同层还有**同类**对象"时才保留位
    #   ★踩过：只判断"那层还有人"是不够的 —— 同格留着一个步兵，0x20 就不会被清，
    #     体检会报"多了位 0x20（没有对应对象却置了位）"。
    occ2, _n = occupancy(sess)
    others = [eid for eid, lay in occ2.get((obj['rx'], obj['ry']), []) if lay == layer]
    cat_of = {x['id']: x['cat'] for x in _objects_cache(sess)}
    still = any(cat_of.get(eid) == obj['cat'] for eid in others)
    _set_raw_bit(sess, (obj['rx'], obj['ry']), plane, bit, still)
    _set_raw_bit(sess, (rx, ry), plane, bit, True)
    if had_slot:
        _remove_grid_entry(sess, 'air_slots', 'cells', (obj['rx'], obj['ry']))
        _write_grid_entry(sess, 'air_slots', 'cells', (rx, ry),
                          struct.pack('<Q', obj['id']))

    # 实体坐标（Position.rx / ry 都是 u16）—— ★偏移必须现场重算，拼接已经让旧偏移失效
    fo = entity_field_offsets(sess, obj['id'])
    buf = bytearray(sess.buf)
    buf[fo['start'] + fo['rx']:fo['start'] + fo['rx'] + 2] = struct.pack('<H', rx)
    buf[fo['start'] + fo['ry']:fo['start'] + fo['ry'] + 2] = struct.pack('<H', ry)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    # ★整份走查在 80MB 档要 10 秒；界面里一步一验就是"卡死"的观感。
    #   保存前 `vera_check` 会统一走查 + 体检，这里按需跳过。
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '挪位后长度对不上（%d / %d）' % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    return rx, ry


def entity_field_offsets(sess, eid):
    """按 id 现场走一遍，返回实体在**当前缓冲区**里的字段偏移（相对实体起点）。

    ★为什么必须现场算：挪位/克隆会插入/删除字节，`vera_read.objects()` 里记下的绝对
    偏移立刻过期。拿过期偏移去写，就是把数据写到别人身上（还不会被任何校验发现）。
    """
    w = sess.walker
    for key, start, _end in entity_rows(sess):
        if key == eid:
            fields, _e = w.struct_fields('GameEntity', start)
            m = {n: (a, b, t) for n, a, b, t in fields}
            pos, _pe = w.struct_fields('Position', m['position'][0])
            pm = {n: (a, b, t) for n, a, b, t in pos}
            hp, _he = w.struct_fields('Health', m['health'][0])
            hm = {n: (a, b, t) for n, a, b, t in hp}
            return {
                'start': start,
                'stable_id': 0,
                'rx': pm['rx'][0] - start, 'ry': pm['ry'][0] - start,
                'z': pm['z'][0] - start,
                # ★+1 跳过 Option 的 tag 字节：这里要的是**值**的偏移，
                #   写成 tag 偏移会把 4 字节覆盖到 tag 上，整条 Position 就歪了（踩过）
                'exact_z': (pm['exact_z_leptons'][0] - start + 1
                            if sess.buf[pm['exact_z_leptons'][0]] else None),
                'health': hm['current'][0] - start,
                'owner': m['owner'][0] - start,
            }
    raise ValueError('在 entities 里找不到对象 %d' % eid)


def _entity_index(sess, eid):
    """在 `substrate.entities`（map<u64, GameEntity>）里找这个 id 是第几条。"""
    for i, (key, start, _end) in enumerate(entity_rows(sess)):
        if key == eid:
            return i, start
    return None, None


def clone_unit(sess, obj, rx, ry):
    """把 1×1 载具复制一份到 (rx, ry)。返回新实体 id。

    ★要同时补的四处账（少一处就"有对象但没登记"或"不显示"）：
      1. `entities` map 追加一条（id 换新、坐标换新）；
      2. `logic`（LogicClass 活动顺序，引擎的 AI 访问顺序）尾部追加；
      3. `display` 第 2 层（GROUND，地面显示层）追加 —— 这一层**不会**从 logic 重建；
      4. 占位列表 + 位掩码（跟挪位同一套）。
    另外把 `next_stable_object_id` 抬到 新id+1，否则引擎之后自己发号会撞车。
    """
    import vera_edit
    if obj['cat'] not in ('Unit', 'Aircraft'):
        raise ValueError('这里只克隆 1×1 的载具/飞机（这个对象是 %s）' % obj['cat'])
    if obj.get('airborne'):
        raise ValueError('离地单位暂不支持克隆（空中槽位是每格唯一的，'
                         '而且 foot_air 的跟踪状态没法凭空造出来）')
    occ, _n = occupancy(sess)
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 上已经有 %d 个对象' % (rx, ry, len(occ[(rx, ry)])))
    idx, estart = _entity_index(sess, obj['id'])
    if idx is None:
        raise ValueError('在 entities 里找不到对象 %d' % obj['id'])
    info = sess.walker.locate(['sim', 'substrate', 'entities'])
    key_t, val_t = info['type'].a, info['type'].b
    # 原实体的原始字节
    o = info['start'] + 8
    w = sess.walker
    for _ in range(idx):
        o = w._value(key_t, o, 1)
        o = w._value(val_t, o, 1)
    o = w._value(key_t, o, 1)                     # 跳过 key
    e_start = o
    e_end = w._value(val_t, o, 1)
    raw = bytearray(sess.buf[e_start:e_end])

    # 新 id = 当前最大 + 1（同时抬计数器）
    cursor_off, _ce, _ct = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    cursor = int.from_bytes(sess.buf[cursor_off:cursor_off + 8], 'little')
    max_id = max(o2['id'] for o2 in _all_ids(sess))
    new_id = max(max_id, cursor) + 1

    # 就地改副本：stable_id（第一个字段）+ 坐标。相对偏移现场算，不用缓存
    fo = entity_field_offsets(sess, obj['id'])
    struct.pack_into('<Q', raw, 0, new_id)
    struct.pack_into('<H', raw, fo['rx'], rx)
    struct.pack_into('<H', raw, fo['ry'], ry)
    _level_in_copy(sess, raw, terrain_level_at(sess, rx, ry), fo)

    path_ent = ['sim', 'substrate', 'entities']
    n_ent = sess.walker.locate(path_ent)['count']
    vera_edit.insert_element(sess, path_ent, n_ent,
                             struct.pack('<Q', new_id) + bytes(raw), check=False)

    n_logic = sess.walker.locate(['sim', 'substrate', 'logic'])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'logic'], n_logic,
                             struct.pack('<Q', new_id), check=False)

    n_disp = sess.walker.locate(['sim', 'substrate', 'display', 2])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'display', 2], n_disp,
                             struct.pack('<Q', new_id), check=False)

    _add_membership(sess, (rx, ry), new_id, 0)
    _set_raw_bit(sess, (rx, ry), 'Ground',
                 BIT_VEHICLE if obj['cat'] == 'Unit' else BIT_OBJECT, True)

    # 计数器抬到 new_id + 1（写的是绝对偏移，但上面的插入都在它之前 —— 重新定位）
    off2, _e2, _t2 = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    buf = bytearray(sess.buf)
    buf[off2:off2 + 8] = struct.pack('<Q', new_id + 1)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '克隆后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_id


def _all_ids(sess):
    info = sess.walker.locate(['sim', 'substrate', 'entities'])
    o = info['start'] + 8
    w = sess.walker
    out = []
    for _ in range(info['count']):
        key = struct.unpack_from('<Q', sess.buf, o)[0]
        out.append({'id': key})
        o = w._value(info['type'].a, o, 1)
        o = w._value(info['type'].b, o, 1)
    return out


def _cells_of(sess, eid):
    """这个对象在占位格里登记的所有 (格子, 层)。"""
    occ, _n = occupancy(sess)
    return [(cell, lay) for cell, items in occ.items() for (i, lay) in items if i == eid]


def _copy_grid_entry(sess, grid, field, src_cell, dst_cell, size):
    """把 src 格在某个格网里的值**原样抄**到 dst 格（不存在就新建）。

    建筑那几本账（hidden / base_reservations）的语义是"进入即累计、退出只抵消一次"，
    从位置和类型重构不出来；克隆同类型、同业主的建筑时，把模板格的掩码抄过去
    是最省事也最一致的做法。
    """
    import vera_edit
    src_val = None
    for key, start, _end, _i in _ordered_cells(sess, grid, field):
        if key == src_cell:
            src_val = sess.buf[start:start + size]
            break
    if src_val is None:
        return False
    for key, start, _end, _i in _ordered_cells(sess, grid, field):
        if key == dst_cell:
            buf = bytearray(sess.buf)
            buf[start:start + size] = src_val
            sess.buf = bytes(buf)
            sess.walker = vera_walk.Walker(sess.schema, sess.buf)
            return True
    info = sess.walker.locate(['sim', 'substrate', grid, field])
    key_b = struct.pack('<HH', dst_cell[0], dst_cell[1])
    vera_edit.insert_element(sess, ['sim', 'substrate', grid, field],
                             info['count'], key_b + src_val, check=False)
    return True


def clone_building(sess, obj, rx, ry, copy_extras=True, clone_anims=True):
    """把一座建筑按**同样的地基形状**复制到 (rx,ry)（rx/ry = 新锚点，通常是左下角）。

    建筑跟载具的差别：
      · 占 **多格**（地基），每格都要登记 + 置 0x80；
      · 还有两本额外账：`hidden_occupation`（进入即累计）与 `base_reservations`
        （基地预留掩码）。它们从位置/类型重构不出来，所以这里**照抄模板格的值**；
      · 形状取自模板自己：把模板的每个占位格减去模板锚点，就是相对偏移。
    """
    import vera_edit
    if obj['cat'] != 'Structure':
        raise ValueError('这不是建筑（%s）' % obj['cat'])
    cells = _cells_of(sess, obj['id'])
    if not cells:
        raise ValueError('建筑 %d 在占位格里没有登记，无法确定地基' % obj['id'])
    base = (obj['rx'], obj['ry'])
    rel = [(c[0] - base[0], c[1] - base[1], lay) for c, lay in cells]
    occ, _n = occupancy(sess)
    targets = []
    for dx, dy, lay in rel:
        t = (rx + dx, ry + dy)
        if occ.get(t):
            raise ValueError('目标格 %s 已经有对象（地基放不下）' % (t,))
        targets.append((t, lay))

    idx, estart = _entity_index(sess, obj['id'])
    info = sess.walker.locate(['sim', 'substrate', 'entities'])
    ot = info['type']
    w = sess.walker
    o = info['start'] + 8
    for _ in range(idx):
        o = w._value(ot.a, o, 1)
        o = w._value(ot.b, o, 1)
    e_start = w._value(ot.a, o, 1)
    e_end = w._value(ot.b, e_start, 1)
    raw = bytearray(sess.buf[e_start:e_end])

    cursor_off, _c1, _c2 = w.resolve(['sim', 'substrate', 'next_stable_object_id'])
    cursor = int.from_bytes(sess.buf[cursor_off:cursor_off + 8], 'little')
    new_id = max(max(o2['id'] for o2 in _all_ids(sess)), cursor) + 1

    # ★动画：两种做法
    #   ① clone_anims=True（默认）：把每个动画**复制**一份（新 id / 新 owner / 坐标平移），
    #      副本的槽指向新动画 —— 原建筑与新建筑各自独立，和玩家看到的"两座塔各转各的"一致；
    #   ② clone_anims=False：把槽清空 —— 老办法，建筑能看见但没有装饰动画。
    if clone_anims:
        slots = building_slot_offsets(sess, obj['id'])
        slot_map = {sl: aid for sl, _t, _v, aid in slots if aid is not None}
        raw = bytearray(raw)
        if slot_map:
            mapping = _clone_anims(sess, obj['id'], new_id, slot_map,
                                   rx - base[0], ry - base[1])
            for sl, _t, rel_v, aid in slots:
                if aid is not None and aid in mapping:
                    struct.pack_into('<Q', raw, rel_v, mapping[aid])
    else:
        raw = bytearray(_strip_building_anims(sess, obj['id'], bytes(raw), e_start))

    fo = entity_field_offsets(sess, obj['id'])
    struct.pack_into('<Q', raw, 0, new_id)
    struct.pack_into('<H', raw, fo['rx'], rx)
    struct.pack_into('<H', raw, fo['ry'], ry)
    _level_in_copy(sess, raw, terrain_level_at(sess, rx, ry), fo)

    path_ent = ['sim', 'substrate', 'entities']
    n_ent = sess.walker.locate(path_ent)['count']
    vera_edit.insert_element(sess, path_ent, n_ent,
                             struct.pack('<Q', new_id) + bytes(raw), check=False)
    n_logic = sess.walker.locate(['sim', 'substrate', 'logic'])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'logic'], n_logic,
                             struct.pack('<Q', new_id), check=False)
    n_disp = sess.walker.locate(['sim', 'substrate', 'display', 2])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'display', 2], n_disp,
                             struct.pack('<Q', new_id), check=False)

    for (dx, dy, lay), (t, _l2) in zip(rel, targets):
        _add_membership(sess, t, new_id, lay)
        _set_raw_bit(sess, t, 'Ground' if lay == 0 else 'Bridge', BIT_BUILDING, True)
        if copy_extras:
            _copy_grid_entry(sess, 'hidden_occupation', 'cells',
                             (base[0] + dx, base[1] + dy), t, 4)
            _copy_grid_entry(sess, 'base_reservations', 'masks',
                             (base[0] + dx, base[1] + dy), t, 4)

    off2, _e2, _t2 = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    buf = bytearray(sess.buf)
    buf[off2:off2 + 8] = struct.pack('<Q', new_id + 1)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '克隆建筑后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_id


def clone_object(sess, obj, rx, ry):
    """按类别分派：载具 → clone_unit；建筑 → clone_building（多格 + 两本额外账）。"""
    if obj['cat'] in ('Unit', 'Aircraft'):
        return clone_unit_fast(sess, obj, rx, ry)
    if obj['cat'] == 'Structure':
        return clone_building_fast(sess, obj, rx, ry)
    if obj['cat'] == 'Infantry':
        return clone_infantry(sess, obj, rx, ry)
    raise ValueError('%s 还不支持克隆（现在支持载具/建筑/步兵/飞机）' % obj['cat'])


def building_slot_offsets(sess, eid):
    """→ [(槽号, tag 相对偏移, 值相对偏移, 旧动画 id or None)]（相对实体起点）。"""
    w = sess.walker
    for key, start, _end in entity_rows(sess):
        if key == eid:
            fields, _e = w.struct_fields('GameEntity', start)
            m = {n: (a, b, t) for n, a, b, t in fields}
            art, _e2 = w.struct_fields('BuildingArt', m['building_art'][0])
            am = {n: (a, b, t) for n, a, b, t in art}
            a_off, _s1, a_t = am['anim_slots']
            out = []
            p = a_off
            for slot, ft in enumerate(a_t.a):
                aid = struct.unpack_from('<Q', sess.buf, p + 1)[0] if sess.buf[p] else None
                out.append((slot, p - start, p + 1 - start, aid))
                p = w._value(ft, p, 1)
            return out
    raise ValueError('entities 里找不到 %d' % eid)


def _strip_building_anims(sess, eid, raw, e_start):
    """把副本里的建筑动画槽**全部清空**（Some→None），返回新的实体字节。

    ★为什么：`BuildingArt.anim_slots` 是 21 个 `opt<u64>`，指着 `AnimStore` 里的动画；
      引擎载入时校验"一个动画只能属于一座建筑的某一个槽"（`DuplicateBuildingSlotAnim`），
      照抄引用会让原建筑和克隆体抢同一个动画，直接拒载（实测日志：
      `animation 154 belongs to both Building 153 slot 3 and Building 171 slot 3`）。
      完整做法是连动画一起复制（改 stable_id / owner_entity / world_coord，
      再加进 display[2]）；那需要把 AnimObject 的坐标与反向引用都搬对，
      风险比"先没有动画"大得多，所以这一版先清空 —— 建筑本体、地基、发电都正常，
      只是少了那些动态装饰动画。
    """
    w = sess.walker
    fields, _e = w.struct_fields('GameEntity', e_start)
    m = {n: (a, b, t) for n, a, b, t in fields}
    art_off = m['building_art'][0]
    art, _e2 = w.struct_fields('BuildingArt', art_off)
    am = {n: (a, b, t) for n, a, b, t in art}
    slots_a, _s1, slots_t = am['anim_slots']
    replay_a, _s2, replay_t = am['anim_effect_replay']

    drop = []          # [(相对起, 相对止)] 要整段删掉的
    nulls = []         # [相对偏移] 只要把 tag 置 0 的
    o = slots_a
    for ft in slots_t.a:                     # 21 个 opt<u64>
        if sess.buf[o]:
            drop.append((o - e_start, o - e_start + 9))   # tag + u64 一起删
            nulls.append((o - e_start,))
        o = w._value(ft, o, 1)
    o = replay_a
    for _ in range(len(replay_t.a)):         # 21 个 bool
        nulls.append((o - e_start,))
        o = w._value(Type('leaf', 'bool'), o, 1)

    out = bytearray()
    i = 0
    drops = dict(drop)
    n = len(raw)
    while i < n:
        if i in drops:
            out.append(0)                    # Some → None：留一个 tag=0
            i = drops[i]
            continue
        out.append(raw[i])
        i += 1
    for (off,) in nulls:                     # bool 清 0
        if off < len(out):
            out[off] = 0
    return bytes(out)


def building_anim_refs(sess):
    """→ {(建筑id, 槽号): 动画id}；用来查"一个动画被两座建筑抢"（引擎会拒载）。"""
    w = sess.walker
    info = w.locate(['sim', 'substrate', 'entities'])
    ot = info['type']
    o = info['start'] + 8
    out = {}
    for _ in range(info['count']):
        bid = struct.unpack_from('<Q', sess.buf, o)[0]
        start = o + 8
        o = w._value(ot.b, start, 1)
        fields, _e = w.struct_fields('GameEntity', start)
        m = {n: (a, b, t) for n, a, b, t in fields}
        cat_idx = struct.unpack_from('<I', sess.buf, m['category'][0])[0]
        if cat_idx != 2:                      # 0 载具 / 1 步兵 / 2 建筑 / 3 飞机
            continue
        art, _e2 = w.struct_fields('BuildingArt', m['building_art'][0])
        am = {n: (a, b, t) for n, a, b, t in art}
        slots_a, _s1, slots_t = am['anim_slots']
        p = slots_a
        for slot, ft in enumerate(slots_t.a):
            if sess.buf[p]:
                aid = struct.unpack_from('<Q', sess.buf, p + 1)[0]
                out[(bid, slot)] = aid
            p = w._value(ft, p, 1)
    return out


def clone_infantry(sess, obj, rx, ry):
    """克隆一名步兵到 (rx, ry)。返回新实体 id。

    步兵和载具的区别（`sim/movement/walk_head.rs::raw_at`）：
      · **不置 0x20/0x40/0x80**，而是在位面字节里写"子格掩码" `1 << 子格`（bit0..3 =
        一个格子的四个象限，`infantry_raw_occupation_mask`），外加该位面的 `*_infantry_owner`；
      · 占位列表同样要登记 (id, layer)；
      · 子格位置来自 `Position.sub_x/sub_y`（格内坐标），克隆时原样保留即可。
    这里要求目标格**完全干净**（既没占位登记、也没原始位记录），省掉"往别人的字节里
    OR 进去还得给业主槽扩容"的复杂度。
    """
    import vera_edit
    if obj['cat'] != 'Infantry':
        raise ValueError('这不是步兵（%s）' % obj['cat'])
    occ, _n = occupancy(sess)
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 已经有对象' % (rx, ry))
    rawg, _rn = raw(sess)
    if (rx, ry) in rawg:
        raise ValueError('目标格 (%d,%d) 已有原始位记录（挑个干净的格子）' % (rx, ry))

    cells = _cells_of(sess, obj['id'])
    if not cells:
        raise ValueError('步兵 %d 在占位格里没有登记' % obj['id'])
    src_cell, layer = cells[0]
    plane = 'Ground' if layer == 0 else 'Bridge'
    template = rawg.get(src_cell, {})
    bits = (template.get('ground' if layer == 0 else 'deck', 0) & 0x0F) or 0x01
    owner = template.get('ground_owner' if layer == 0 else 'deck_owner')
    if owner is None:
        owner = obj['owner_id']

    idx, _es = _entity_index(sess, obj['id'])
    info = sess.walker.locate(['sim', 'substrate', 'entities'])
    ot = info['type']
    w = sess.walker
    o = info['start'] + 8
    for _ in range(idx):
        o = w._value(ot.a, o, 1)
        o = w._value(ot.b, o, 1)
    e_start = w._value(ot.a, o, 1)
    e_end = w._value(ot.b, e_start, 1)
    raw_bytes = bytearray(sess.buf[e_start:e_end])

    cursor_off, _c1, _c2 = w.resolve(['sim', 'substrate', 'next_stable_object_id'])
    cursor = int.from_bytes(sess.buf[cursor_off:cursor_off + 8], 'little')
    new_id = max(max(o2['id'] for o2 in _all_ids(sess)), cursor) + 1
    fo = entity_field_offsets(sess, obj['id'])
    struct.pack_into('<Q', raw_bytes, 0, new_id)
    struct.pack_into('<H', raw_bytes, fo['rx'], rx)
    struct.pack_into('<H', raw_bytes, fo['ry'], ry)

    path_ent = ['sim', 'substrate', 'entities']
    n_ent = sess.walker.locate(path_ent)['count']
    vera_edit.insert_element(sess, path_ent, n_ent,
                             struct.pack('<Q', new_id) + bytes(raw_bytes), check=False)
    n_logic = sess.walker.locate(['sim', 'substrate', 'logic'])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'logic'], n_logic,
                             struct.pack('<Q', new_id), check=False)
    n_disp = sess.walker.locate(['sim', 'substrate', 'display', 2])['count']
    vera_edit.insert_element(sess, ['sim', 'substrate', 'display', 2], n_disp,
                             struct.pack('<Q', new_id), check=False)
    _add_membership(sess, (rx, ry), new_id, layer)

    # 原始位记录：地面/桥面各 1 字节 + 两位面业主（Option<InternedId>）
    g = bits if layer == 0 else 0
    d = bits if layer == 1 else 0
    go = struct.pack('<BI', 1, owner) if layer == 0 else b'\x00'
    do = struct.pack('<BI', 1, owner) if layer == 1 else b'\x00'
    val = bytes([g, d]) + go + do
    key_b = struct.pack('<HH', rx, ry)
    info2 = sess.walker.locate(['sim', 'substrate', 'raw_cell_occupation', 'cells'])
    vera_edit.insert_element(sess, ['sim', 'substrate', 'raw_cell_occupation', 'cells'],
                             info2['count'], key_b + val, check=False)

    off2, _e2, _t2 = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    buf = bytearray(sess.buf)
    buf[off2:off2 + 8] = struct.pack('<Q', new_id + 1)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '克隆步兵后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_id


def _seq_values(sess, path):
    info = sess.walker.locate(path)
    if info['type'].kind != 'seq':
        raise ValueError('%r 不是 seq' % (path,))
    o = info['start'] + 8
    out = []
    for _ in range(info['count']):
        v, o = sess.walker.read_at(info['type'].a, o)
        out.append(v)
    return out


def _remove_value(sess, path, value, check=False):
    """从 seq<u64> 里删掉第一个等于 value 的元素；返回是否删到。"""
    import vera_edit
    vals = _seq_values(sess, path)
    for i, v in enumerate(vals):
        if v == value:
            vera_edit.remove_element(sess, path, i, check=check)
            return True
    return False


def delete_object(sess, obj, verify_after=True):
    """删对象。载具/步兵/飞机走"一趟拼完"的快路径；建筑仍走老路径（要多清两本额外账）。

    ★80MB 档上老路径每个对象 60 秒起步、级联删 5 个奴隶要 336 秒；
      快路径把所有删除攒成一次拼接，实测 8.3 秒（含 2 个奴隶的级联）。
    """
    # 全类别都走"一趟拼完"（建筑多清 hidden/base 两本账，已在快路径里处理）
    return delete_object_fast(sess, obj, verify_after=verify_after)


def delete_object_slow(sess, obj, verify_after=True):
    """删掉一个对象（载具/步兵；建筑多格也能删，但先只让载具与步兵走这条路）。

    ★删除是"拆引用"，比克隆危险得多。载入时 `OccupancyGrid::validate_memberships()`
      会抓"格子引用了不存在的对象"，所以必须清：
        ① 每个格子的占位登记（空了连格子删）；
        ② 该格位掩码里这个类别位（只有这一格**没有同类对象**了才清）；
        ③ 步兵还要清位面业主槽（没有步兵了才清）；
        ④ `logic`（活动顺序）与 `display[2]`（显示层）里的 id；
        ⑤ 最后才从 `entities` map 里删本体。
    其它子系统（作战小队、进驻、武器目标）里如果还留着这个 id，本工具没法全查，
    所以删完再做一次 `check()`，并且**只删没有任何依附关系的对象**（调用方负责挑）。
    """
    import vera_edit
    eid = obj['id']
    cat = obj['cat']
    bit = {'Unit': BIT_VEHICLE, 'Structure': BIT_BUILDING,
           'Aircraft': BIT_OBJECT}.get(cat)
    # ★先把"依赖它的对象"查出来：奴隶的 `slave.owner` 指向它，删了主人不处理，
    #   引擎报 `field slave.owner references missing EntityStore object`（实测踩过）。
    dependents = []
    for o2 in _objects_cache(sess):
        if o2.get('slave_owner') == eid:
            dependents.append(o2)
        elif o2.get('transporter') == eid or o2.get('bunker_occupant') == eid:
            raise ValueError('对象 %d（%s）还载着/进驻着 %d，先把它放出来再删'
                             % (eid, obj['type'], o2['id']))
    for dep in dependents:
        # 奴隶跟着主人一起删（先递归处理它自己的依赖，再删本体）
        delete_object(sess, next(x for x in _objects_cache(sess) if x['id'] == dep['id']))

    cells = _cells_of(sess, eid)
    if not cells:
        # 空中单位 / 乘客：本来就不在占位列表里，只清槽位与本体
        slot_cell = next((c for c, v in air(sess)[0].items() if v == eid), None)
        if slot_cell is not None:
            _remove_grid_entry(sess, 'air_slots', 'cells', slot_cell)
        _remove_value(sess, ['sim', 'substrate', 'logic'], eid)
        for layer in range(5):          # ★五个显示层都要清（空中单位在 [4]）
            _remove_value(sess, ['sim', 'substrate', 'display', layer], eid)
        idx2, _s2 = _entity_index(sess, eid)
        if idx2 is None:
            raise ValueError('entities 里找不到 %d' % eid)
        vera_edit.remove_element(sess, ['sim', 'substrate', 'entities'], idx2)
        end0 = vera_edit.verify(sess.schema, sess.buf)
        if end0 != len(sess.buf):
            raise vera_walk.Desync(end0, '删除空中对象后长度对不上')
        return eid

    # ① 占位登记
    for cell, layer in cells:
        _drop_membership(sess, cell, eid, layer)

    # ②③ 位掩码与步兵业主
    occ2, _n = occupancy(sess)
    for cell, layer in cells:
        plane = 'Ground' if layer == 0 else 'Bridge'
        remain = [i2 for i2, l2 in occ2.get(cell, []) if l2 == layer]
        if bit is not None:
            still = False
            for i2 in remain:
                o2 = next((x for x in _objects_cache(sess) if x['id'] == i2), None)
                if o2 is not None and o2['cat'] == cat:
                    still = True
                    break
            _set_raw_bit(sess, cell, plane, bit, still)
        else:                                   # 步兵：没有同类了就清子格位与业主
            others = [i2 for i2 in remain]
            if not others:
                _clear_infantry_marks(sess, cell, plane)

    # ③b 空中槽位（如果这个对象占了某格的 AltObject）
    slot_cell = next((c for c, v in air(sess)[0].items() if v == eid), None)
    if slot_cell is not None:
        _remove_grid_entry(sess, 'air_slots', 'cells', slot_cell)

    # ④ logic / display（★五个层都清：离地单位在 [4]，普通单位在 [2]）
    _remove_value(sess, ['sim', 'substrate', 'logic'], eid)
    for layer in range(5):
        _remove_value(sess, ['sim', 'substrate', 'display', layer], eid)

    # ⑤ 本体
    idx, _st = _entity_index(sess, eid)
    if idx is None:
        raise ValueError('entities 里找不到 %d' % eid)
    vera_edit.remove_element(sess, ['sim', 'substrate', 'entities'], idx)

    end = vera_edit.verify(sess.schema, sess.buf)
    if end != len(sess.buf):
        raise vera_walk.Desync(end, '删除后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return eid


def _objects_cache(sess):
    import vera_read
    return vera_read.objects(sess)[0]


def _clear_infantry_marks(sess, cell, plane):
    """把某格某位面的步兵子格位与业主槽清掉（该格已经没有步兵了）。"""
    grid, _n = raw(sess)
    item = grid.get(cell)
    if item is None:
        return
    buf = bytearray(sess.buf)
    off = item['ground_off'] if plane == 'Ground' else item['deck_off']
    buf[off] = buf[off] & 0xF0
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def _grid_value_bytes(sess, grid, field, cell, size):
    for key, start, _end, _i in _ordered_cells(sess, grid, field):
        if key == cell:
            return sess.buf[start:start + size]
    return None


def _write_grid_entry(sess, grid, field, cell, val):
    """把某格在某格网里的值写成 val（有就覆盖，没有就新建）。"""
    import vera_edit
    for key, start, _end, _i in _ordered_cells(sess, grid, field):
        if key == cell:
            buf = bytearray(sess.buf)
            buf[start:start + len(val)] = val
            sess.buf = bytes(buf)
            sess.walker = vera_walk.Walker(sess.schema, sess.buf)
            return
    info = sess.walker.locate(['sim', 'substrate', grid, field])
    vera_edit.insert_element(sess, ['sim', 'substrate', grid, field], info['count'],
                             struct.pack('<HH', cell[0], cell[1]) + val, check=False)


def _remove_grid_entry(sess, grid, field, cell):
    import vera_edit
    for key, _start, _end, i in _ordered_cells(sess, grid, field):
        if key == cell:
            vera_edit.remove_element(sess, ['sim', 'substrate', grid, field], i, check=False)
            return True
    return False


def move_building(sess, obj, rx, ry, verify_after=True):
    """整座建筑挪到新锚点（rx,ry）：地基整体平移，位掩码与两本额外账跟着走。

    做法：先把旧格在 hidden / base_reservations 里的值抄下来，再把旧格的账全部拆掉
    （占位登记、0x80、两本额外账），然后按同样的相对地基在新位置重建，最后改坐标。
    """
    import vera_edit
    if obj['cat'] != 'Structure':
        raise ValueError('这不是建筑（%s）' % obj['cat'])
    base = (obj['rx'], obj['ry'])
    cells = _cells_of(sess, obj['id'])
    if not cells:
        raise ValueError('建筑 %d 在占位格里没有登记' % obj['id'])
    rel = [(c[0] - base[0], c[1] - base[1], lay) for c, lay in cells]
    occ, _n = occupancy(sess)
    for dx, dy, _l in rel:
        t = (rx + dx, ry + dy)
        if occ.get(t):
            raise ValueError('目标格 %s 已经有对象（地基放不下）' % (t,))

    # 抄旧格的额外账
    extras = {}
    for c, _l in cells:
        extras[c] = (_grid_value_bytes(sess, 'hidden_occupation', 'cells', c, 4),
                     _grid_value_bytes(sess, 'base_reservations', 'masks', c, 4))

    # 拆旧
    for c, lay in cells:
        _drop_membership(sess, c, obj['id'], lay)
    objs_now = {o['id']: o for o in _objects_cache(sess)}
    occ2, _n2 = occupancy(sess)
    struct_cells = {}
    for cell, items in occ2.items():
        struct_cells[cell] = any(objs_now.get(i, {}).get('cat') == 'Structure'
                                 for i, _l in items)
    for c, lay in cells:
        plane = 'Ground' if lay == 0 else 'Bridge'
        _set_raw_bit(sess, c, plane, BIT_BUILDING, struct_cells.get(c, False))
        _remove_grid_entry(sess, 'hidden_occupation', 'cells', c)
        _remove_grid_entry(sess, 'base_reservations', 'masks', c)

    # 落新
    for (dx, dy, lay), (c, _l) in zip(rel, cells):
        t = (rx + dx, ry + dy)
        _add_membership(sess, t, obj['id'], lay)
        _set_raw_bit(sess, t, 'Ground' if lay == 0 else 'Bridge', BIT_BUILDING, True)
        hid, bs = extras.get(c, (None, None))
        if hid is not None:
            _write_grid_entry(sess, 'hidden_occupation', 'cells', t, hid)
        if bs is not None:
            _write_grid_entry(sess, 'base_reservations', 'masks', t, bs)

    # ★建筑的动态动画是独立对象、坐标是绝对的 —— 必须一起搬，否则旧位置还在转
    my_anims = [aid for (bid, _slot), aid in building_anim_refs(sess).items()
                if bid == obj['id']]
    if my_anims:
        shift_anims(sess, my_anims, rx - base[0], ry - base[1])

    fo = entity_field_offsets(sess, obj['id'])
    buf = bytearray(sess.buf)
    buf[fo['start'] + fo['rx']:fo['start'] + fo['rx'] + 2] = struct.pack('<H', rx)
    buf[fo['start'] + fo['ry']:fo['start'] + fo['ry'] + 2] = struct.pack('<H', ry)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '挪建筑后长度对不上（%d / %d）'
                                   % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    obj['anims_shifted'] = len(my_anims)
    return rx, ry


def move_object(sess, obj, rx, ry, verify_after=True):
    """按类别分派挪位：载具 → move_unit；建筑 → move_building。"""
    if obj['cat'] in ('Unit', 'Aircraft'):
        # ★一趟拼完（原路径每次拼接都重建 walker，80MB 上要 33 秒）
        return move_unit_fast(sess, obj, rx, ry, verify_after=verify_after)
    if obj['cat'] == 'Structure':
        return move_building_fast(sess, obj, rx, ry, verify_after=verify_after)
    raise ValueError('%s 还不支持挪位（现在支持载具/建筑/飞机；悬停步兵见 air_slots）'
                     % obj['cat'])


def anim_world_coord(sess, aid):
    """读一个动画的世界坐标（lepton，256/格）。"""
    w = sess.walker
    info = w.locate(['sim', 'substrate', 'anims'])
    ot = info['type']
    o = info['start'] + 8
    for _ in range(info['count']):
        cur = struct.unpack_from('<Q', sess.buf, o)[0]
        start = o + 8
        if cur == aid:
            fields, _e = w.struct_fields('AnimObject', start)
            m = {n: (a, b, t) for n, a, b, t in fields}
            wc, _e2 = w.struct_fields('AnimWorldCoord', m['world_coord'][0])
            wm = {n: (a, b, t) for n, a, b, t in wc}
            x = struct.unpack_from('<i', sess.buf, wm['x'][0])[0]
            y = struct.unpack_from('<i', sess.buf, wm['y'][0])[0]
            return x, y, wm['x'][0], wm['y'][0]
        o = w._value(ot.a, o, 1)
        o = w._value(ot.b, start, 1)
    return None


def shift_anims(sess, anim_ids, dx_cells, dy_cells):
    """把一批动画的世界坐标按格子数平移（lepton = 256/格）。

    ★建筑的动态动画是**独立对象**，坐标是绝对的：只挪建筑不挪动画，动画会留在原地
      （旧位置还在转、新位置空着）。所以挪建筑时必须把它们一起搬。
    """
    done = []
    for aid in anim_ids:
        got = anim_world_coord(sess, aid)
        if got is None:
            continue
        x, y, xo, yo = got
        buf = bytearray(sess.buf)
        struct.pack_into('<i', buf, xo, x + dx_cells * 256)
        struct.pack_into('<i', buf, yo, y + dy_cells * 256)
        sess.buf = bytes(buf)
        sess.walker = vera_walk.Walker(sess.schema, sess.buf)
        done.append((aid, x, y))
    return done


def _move_airborne(sess, obj, rx, ry, verify_after=True):
    """空中单位的挪位：**不碰占位列表与位掩码**，只改坐标 + 空中跟踪格 + 槽位。

    ★它本来就不在 CellClass 的地面列表里（`foot_air.air_spatial_bucket` 有值），
      硬加一条占位登记等于凭空"落地"，进游戏会变成压着地面的幽灵单位。
    """
    import vera_edit
    w = sess.walker
    eid = obj['id']
    fa_off = obj['foot_air_off']
    f, _e = w.struct_fields('FootAirState', fa_off)
    m = {n: (a, b, t) for n, a, b, t in f}
    slots, _sn = air(sess)
    had_slot = slots.get((obj['rx'], obj['ry'])) == eid
    if had_slot and (rx, ry) in slots and slots[(rx, ry)] != eid:
        raise ValueError('目标格 (%d,%d) 的空中槽位已被对象 %d 占'
                         % (rx, ry, slots[(rx, ry)]))

    fo = entity_field_offsets(sess, eid)
    buf = bytearray(sess.buf)
    struct.pack_into('<H', buf, fo['start'] + fo['rx'], rx)
    struct.pack_into('<H', buf, fo['start'] + fo['ry'], ry)
    for name in ('air_tracker_cell', 'air_slot_cell'):
        off = m[name][0]
        struct.pack_into('<hh', buf, off, rx, ry)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)

    if had_slot:
        _remove_grid_entry(sess, 'air_slots', 'cells', (obj['rx'], obj['ry']))
        _write_grid_entry(sess, 'air_slots', 'cells', (rx, ry),
                          struct.pack('<Q', eid))
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '挪空中单位后长度对不上（%d / %d）'
                                   % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    return rx, ry


def _anim_layer(sess, aid):
    """这个动画在哪个显示层（0..4）；找不到返回 None。"""
    import struct as _st
    w = sess.walker
    for L in range(5):
        info = w.locate(['sim', 'substrate', 'display', L])
        n = _st.unpack_from('<Q', sess.buf, info['start'])[0]
        o = info['start'] + 8
        for k in range(n):
            if _st.unpack_from('<Q', sess.buf, o + 8 * k)[0] == aid:
                return L
    return None


def _clone_anims(sess, src_bid, new_bid, slot_map, dx, dy):
    """把源建筑的动画**逐个复制**，返回 {旧动画id: 新动画id}。

    ★动画是独立对象（`AnimObject`），里面有三个必须改的字段：
      · `stable_id`：新 id（与实体共用一个 id 游标）；
      · `owner_entity: opt<u64>`：指向**新的**建筑，否则引擎认为它属于原来那座；
      · `world_coord: (i32,i32,i32)`：**绝对** lepton 坐标（256/格），按建筑位移平移。
      另外 `native_unique_id` 取自 `sim.native_unique_ids` 游标，重复会撞校验。
    """
    import struct as _st
    import vera_edit
    if not slot_map:
        return {}
    cursor_off, _ce, _ct = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    next_id = _st.unpack_from('<Q', sess.buf, cursor_off)[0]
    nat_off, _ne, nt = sess.walker.resolve(['sim', 'native_unique_ids'])
    nat_tag = sess.buf[nat_off]
    nat_value_off = None
    if nat_tag:
        f, _e = sess.walker.struct_fields('NativeUniqueIdCursor', nat_off + 1)
        nm = {n: (a, b, tt) for n, a, b, tt in f}
        nat_value_off = nm['value'][0]
    next_native = (_st.unpack_from('<I', sess.buf, nat_value_off)[0]
                   if nat_value_off is not None else None)

    mapping = {}
    for old_aid in sorted(set(slot_map.values())):
        info = sess.walker.locate(['sim', 'substrate', 'anims'])
        ot = info['type']
        o = info['start'] + 8
        raw = None
        for _k in range(info['count']):
            cur = _st.unpack_from('<Q', sess.buf, o)[0]
            start = o + 8
            if cur == old_aid:
                f, _e = sess.walker.struct_fields('AnimObject', start)
                m = {n: (a, b, tt) for n, a, b, tt in f}
                end = sess.walker._value(ot.b, start, 1)
                raw = bytearray(sess.buf[start:end])
                break
            o = sess.walker._value(ot.a, o, 1)
            o = sess.walker._value(ot.b, start, 1)
        if raw is None:
            continue
        new_aid = next_id
        next_id += 1
        _st.pack_into('<Q', raw, 0, new_aid)                      # stable_id
        if nat_value_off is not None and next_native is not None:
            rel = m['native_unique_id'][0] - start
            _st.pack_into('<i', raw, rel, next_native)
            next_native += 1
        rel_w = m['world_coord'][0] - start
        wx, wy, wz = _st.unpack_from('<iii', raw, rel_w)
        _st.pack_into('<iii', raw, rel_w, wx + dx * 256, wy + dy * 256, wz)
        # ★owner_entity 是 opt<u64>：None 占 1 字节、Some 占 9 字节。原来没 owner 时必须
        #   **插进 8 个字节**（且放在最后做，否则后面的 world_coord 偏移全歪）。
        rel_o = m['owner_entity'][0] - start
        if sess.buf[m['owner_entity'][0]]:
            _st.pack_into('<Q', raw, rel_o + 1, new_bid)
        else:
            raw = (raw[:rel_o] + b'\x01' + _st.pack('<Q', new_bid)
                   + raw[rel_o + 1:])
        vera_edit.insert_element(sess, ['sim', 'substrate', 'anims'],
                                 sess.walker.locate(['sim', 'substrate', 'anims'])['count'],
                                 _st.pack('<Q', new_aid) + bytes(raw), check=False)
        layer = _anim_layer(sess, old_aid)
        if layer is None:
            layer = 2
        vera_edit.insert_element(sess, ['sim', 'substrate', 'display', layer],
                                 sess.walker.locate(['sim', 'substrate', 'display', layer])['count'],
                                 _st.pack('<Q', new_aid), check=False)
        mapping[old_aid] = new_aid

    # 两个游标抬到用过的最大值之后
    off2, _e2, _t2 = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    buf = bytearray(sess.buf)
    _st.pack_into('<Q', buf, off2, next_id)
    if nat_value_off is not None and next_native is not None:
        off3, _e3, _t3 = sess.walker.resolve(['sim', 'native_unique_ids'])
        f2, _e4 = sess.walker.struct_fields('NativeUniqueIdCursor', off3 + 1)
        nm2 = {n: (a, b, tt) for n, a, b, tt in f2}
        _st.pack_into('<I', buf, nm2['value'][0], next_native)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return mapping


# ---------------- 性能：substrate 字段偏移只解析一次 ----------------
_SUB_CACHE = {}


def substrate_fields(sess):
    """→ {字段名: (起, 止, 类型)}，按当前缓冲区算，**同一个 walker 只解析一次**。

    ★为什么：80MB 档上 `resolve(['sim','substrate',...])` 每次都要从根走一遍
      前面那几个大字段（interner 上千串、terrain_objects 上千条…），实测**每次 8 秒**。
      `check()` 里有 21 处定位 ⇒ 57 秒全花在重复走前缀上。
      这里只走一次，其余全部从 `sim.substrate` 的偏移顺序读。
    """
    # ★Session 有 __slots__，挂不上属性 ⇒ 用"模块级小缓存"，键是 walker 的 id，
    #   值里**同时存着 walker 本身**（防止对象被回收后 id 被复用，拿错偏移）。
    key = id(sess.walker)
    hit = _SUB_CACHE.get(key)
    if hit is not None:
        return hit[1]
    off, _e, _t = sess.walker.resolve(['sim', 'substrate'])
    f, _e2 = sess.walker.struct_fields('ObjectSubstrate', off)
    d = {n: (a, b, t) for n, a, b, t in f}
    if len(_SUB_CACHE) > 2:
        _SUB_CACHE.clear()
    _SUB_CACHE[key] = (sess.walker, d)
    return d


def _sub_seq(sess, name):
    """substrate 里某个 `seq<T>` 字段的（计数偏移, 元素数, 元素类型）。"""
    a, _b, t = substrate_fields(sess)[name]
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    return a, n, t.a


def _sub_tuple_seq(sess, name, index):
    """substrate 里某个元组字段（如 `display` 的 5 个 seq）的第 index 个 seq。"""
    a, _b, t = substrate_fields(sess)[name]
    o = a
    for i, ft in enumerate(t.a):
        if i == index:
            return o, struct.unpack_from('<Q', sess.buf, o)[0], ft.a
        o = sess.walker._value(ft, o, 1)
    raise ValueError('%s 没有第 %d 个元素' % (name, index))


def _sub_map(sess, name):
    """substrate 里某个 `map<K,V>` 字段的（计数偏移, 元素数, K, V）。"""
    a, _b, t = substrate_fields(sess)[name]
    t = _unwrap_type(sess, t)
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    return a, n, t.a, t.b


# ============================================================================
# 批量编辑原语：一趟拼接 + 一趟原位改写，只重建一次 walker
# ============================================================================
def _seq_region(sess, grid, field):
    """→ (计数偏移, 内容偏移, 原内容长度, 行列表)，用于"整段重写一个 map/seq"。"""
    rows = _ordered_cells(sess, grid, field)
    a, _b, t = substrate_fields(sess)[grid]
    fields, _e = sess.walker.struct_fields(t.a, a)
    m = {n: (x, y, tt) for n, x, y, tt in fields}
    count_off = m[field][0]
    content_off = count_off + 8
    end = rows[-1][2] if rows else content_off
    return count_off, content_off, end - content_off, rows


def apply_batch(sess, edits=(), patches=()):
    """一趟改完多处。**只重建一次 walker**。

    `edits   = [(计数偏移, 内容偏移, 原内容长度, 新内容字节, 新元素数)]`
    `patches = [(绝对偏移, 新字节)]`（等长原位改写）

    ★为什么：80MB 档上每重建一次 walker，下一次定位就要从根走 8 秒前面那些大字段。
      挪一个单位原来要拼 4 次 ⇒ 33 秒。这里把所有修改攒起来一次做完 ⇒ 只付一次。
    ★偏移修正：patches 的偏移按"在它之前发生的所有长度变化"平移。
    """
    buf = bytearray(sess.buf)
    for count_off, content_off, old_len, body, cnt in sorted(edits, key=lambda x: -x[1]):
        buf[content_off:content_off + old_len] = body
        # ★count_off 为 0/None = "只改内容、不动计数"。
        #   踩过的坑：没这个判断时会把计数写到**文件偏移 0**（把 product_magic 抹成 0）。
        if count_off:
            struct.pack_into('<Q', buf, count_off, cnt)
    for off, data in patches:
        shift = sum(len(body) - old_len
                    for _c, content_off, old_len, body, _n in edits
                    if content_off < off)
        buf[off + shift:off + shift + len(data)] = data
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)


def _occ_body(occ):
    """把 {格子: [(id, 层)]} 拼成 occupancy map 的内容字节（顺序 = 传入顺序）。"""
    out = []
    for cell, items in occ.items():
        out.append(struct.pack('<HH', cell[0], cell[1]))
        out.append(struct.pack('<Q', len(items)))
        for eid, lay in items:
            out.append(struct.pack('<QI', eid, lay))
    return b''.join(out)


def move_unit_fast(sess, obj, rx, ry, verify_after=True):
    """1×1 载具/飞机挪位：**一趟拼完**（占位表 + 原始位表 + 实体坐标）。

    与 `move_unit` 语义完全一致，只是把四次拼接压成一次。
    """
    import vera_edit
    if obj['cat'] not in ('Unit', 'Aircraft'):
        raise ValueError('这里只处理 1×1 载具/飞机')
    if obj.get('airborne'):
        return _move_airborne(sess, obj, rx, ry, verify_after=verify_after)
    old = (obj['rx'], obj['ry'])
    if old == (rx, ry):
        return rx, ry
    occ, _n = occupancy(sess)
    check_placement(sess, [(rx, ry)], anchor=(rx, ry), parity_of=old)
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 上已经有 %d 个对象'
                         % (rx, ry, len(occ[(rx, ry)])))
    layer = 0
    for eid, lay in occ.get(old, []):
        if eid == obj['id']:
            layer = lay
    bit = BIT_VEHICLE if obj['cat'] == 'Unit' else BIT_OBJECT
    plane = 'Ground' if layer == 0 else 'Bridge'
    slots, _sn = air(sess)
    had_slot = slots.get(old) == obj['id']
    if had_slot and (rx, ry) in slots:
        raise ValueError('目标格的空中槽位已被对象 %d 占' % slots[(rx, ry)])

    # ① 占位表：在内存里改好，整段重写
    new_occ = {c: list(v) for c, v in occ.items()}
    if old in new_occ:
        new_occ[old] = [(i, l) for i, l in new_occ[old] if not (i == obj['id'] and l == layer)]
        if not new_occ[old]:
            del new_occ[old]
    new_occ.setdefault((rx, ry), []).append((obj['id'], layer))

    # ② 原始位表：只改两个格子的字节（等长）
    raw_off, raw_cnt, _rx2, raw_rows = _seq_region(sess, 'raw_cell_occupation', 'cells')
    raw_vals = {}
    for key, a, b, _i in raw_rows:
        raw_vals[key] = bytearray(sess.buf[a:b])
    def _set_bit(cell, on):
        v = raw_vals.get(cell)
        if v is None:
            if not on:
                return
            # 新格子：两个位面字节 + 两个 None 业主
            v = bytearray([0, 0, 0, 0])
            v[0 if plane == 'Ground' else 1] = bit
            raw_vals[cell] = v
            return
        idx = 0 if plane == 'Ground' else 1
        cur = v[idx]
        v[idx] = (cur | bit) if on else (cur & ~bit & 0xFF)
    others = [i for i, l in occ.get(old, []) if l == layer and i != obj['id']]
    cat_of = {x['id']: x['cat'] for x in _objects_cache(sess)}
    _set_bit(old, any(cat_of.get(i) == obj['cat'] for i in others))
    _set_bit((rx, ry), True)
    raw_body = []
    for cell, v in raw_vals.items():
        raw_body.append(struct.pack('<HH', cell[0], cell[1]))
        raw_body.append(bytes(v))
    raw_body = b''.join(raw_body)

    # ③ 空中槽位（只对悬停对象）
    air_edits = []
    if had_slot:
        a_off, a_cnt, _ax, a_rows = _seq_region(sess, 'air_slots', 'cells')
        vals = {k: sess.buf[a:b] for k, a, b, _i in a_rows}
        del vals[old]
        vals[(rx, ry)] = struct.pack('<Q', obj['id'])
        body = b''.join(struct.pack('<HH', c[0], c[1]) + v for c, v in vals.items())
        air_edits.append((a_off, a_off + 8, a_rows[-1][2] - (a_off + 8) if a_rows else 0,
                          body, len(vals)))

    occ_off, occ_cnt, _ox, occ_rows = _seq_region(sess, 'occupancy', 'cells')
    edits = [(occ_off, occ_off + 8,
              occ_rows[-1][2] - (occ_off + 8) if occ_rows else 0,
              _occ_body(new_occ), len(new_occ)),
             (raw_off, raw_off + 8,
              raw_rows[-1][2] - (raw_off + 8) if raw_rows else 0,
              raw_body, len(raw_vals))]
    edits += air_edits

    fo = entity_field_offsets(sess, obj['id'])
    patches = [(fo['start'] + fo['rx'], struct.pack('<H', rx)),
               (fo['start'] + fo['ry'], struct.pack('<H', ry))]
    patches += _level_patches(sess, obj['id'], terrain_level_at(sess, rx, ry))
    apply_batch(sess, edits, patches)
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '挪位后长度对不上（%d / %d）' % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    return rx, ry


_ENT_CACHE = {}


def entity_rows(sess):
    """→ [(id, 值起, 值止)]，按文件顺序。★缓存：实体表 3683 条，每次定位 8 秒不值当。"""
    ck = id(sess.walker)
    hit = _ENT_CACHE.get(ck)
    if hit is not None:
        return hit[1]
    a, _b, t = substrate_fields(sess)['entities']
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    o = a + 8
    out = []
    w = sess.walker
    for _ in range(n):
        eid = struct.unpack_from('<Q', sess.buf, o)[0]
        start = o + 8
        o = w._value(t.b, start, 1)
        out.append((eid, start, o))
    if len(_ENT_CACHE) > 4:
        _ENT_CACHE.clear()
    _ENT_CACHE[ck] = (sess.walker, out)
    return out


def clone_unit_fast(sess, obj, rx, ry, verify_after=True):
    """克隆 1×1 载具/飞机：**一趟拼完**（实体追加 + logic/显示层追加 + 占位/原始位追加）。"""
    import vera_edit
    if obj['cat'] not in ('Unit', 'Aircraft'):
        raise ValueError('这里只克隆 1×1 载具/飞机')
    if obj.get('airborne'):
        raise ValueError('离地单位暂不支持克隆（空中槽位每格唯一）')
    occ, _n = occupancy(sess)
    check_placement(sess, [(rx, ry)], anchor=(rx, ry))
    if occ.get((rx, ry)):
        raise ValueError('目标格 (%d,%d) 上已经有 %d 个对象'
                         % (rx, ry, len(occ[(rx, ry)])))
    rows = entity_rows(sess)
    src = next((r for r in rows if r[0] == obj['id']), None)
    if src is None:
        raise ValueError('entities 里找不到 %d' % obj['id'])
    raw = bytearray(sess.buf[src[1]:src[2]])
    cursor_off, _ce, _ct = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    cursor = struct.unpack_from('<Q', sess.buf, cursor_off)[0]
    new_id = max(max(r[0] for r in rows), cursor) + 1
    fo = entity_field_offsets(sess, obj['id'])
    struct.pack_into('<Q', raw, 0, new_id)
    struct.pack_into('<H', raw, fo['rx'], rx)
    struct.pack_into('<H', raw, fo['ry'], ry)
    _level_in_copy(sess, raw, terrain_level_at(sess, rx, ry), fo)

    def _end_of(seq_path_offsets):
        return seq_path_offsets

    # 各表内容末尾（追加点）
    def _content_end_uint(sess, name_or_tuple):
        if isinstance(name_or_tuple, tuple):
            a, n, _el = _sub_tuple_seq(sess, name_or_tuple[0], name_or_tuple[1])
        else:
            a, n, _el = _sub_seq(sess, name_or_tuple)
        return a, a + 8 + 8 * n if n else a + 8, n

    l_off, l_end, l_n = _content_end_uint(sess, 'logic')
    d_off, d_end, d_n = _content_end_uint(sess, ('display', 2))
    ent_a, _b2, _t2 = substrate_fields(sess)['entities']
    ent_end = rows[-1][2] if rows else ent_a + 8
    occ_off, occ_cnt, _ox, occ_rows = _seq_region(sess, 'occupancy', 'cells')
    raw_off, raw_cnt, _rx2, raw_rows = _seq_region(sess, 'raw_cell_occupation', 'cells')
    raw_end = raw_rows[-1][2] if raw_rows else raw_off + 8
    occ_end = occ_rows[-1][2] if occ_rows else occ_off + 8

    edits = [
        (l_off, l_end, 0, struct.pack('<Q', new_id), l_n + 1),
        (d_off, d_end, 0, struct.pack('<Q', new_id), d_n + 1),
        (ent_a, ent_end, 0, struct.pack('<Q', new_id) + bytes(raw), len(rows) + 1),
        (occ_off, occ_end, 0,
         struct.pack('<HH', rx, ry) + struct.pack('<Q', 1) + struct.pack('<QI', new_id, 0),
         len(occ_rows) + 1),
        (raw_off, raw_end, 0,
         struct.pack('<HH', rx, ry)
         + bytes([BIT_VEHICLE if obj['cat'] == 'Unit' else BIT_OBJECT, 0, 0, 0]),
         len(raw_rows) + 1),
    ]
    patches = [(cursor_off, struct.pack('<Q', new_id + 1))]
    apply_batch(sess, edits, patches)
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '克隆后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_id


def delete_many(sess, objs, verify_after=True):
    """批量删除（**一趟拼完**）：把 N 个对象连同它们的奴隶一起删。

    ★为什么不是循环调 `delete_object_fast`：每次都要重解一遍占位表（80MB 上 8 秒），
      删 20 个就是 160 秒。这里一次收齐、一次拼接。
    """
    return _delete_set(sess, [o['id'] for o in objs], verify_after=verify_after)


def delete_object_fast(sess, obj, verify_after=True):
    """删对象（含级联删奴隶）：**一趟拼完**。

    收集所有要删的"行"（占位登记 / 原始位 / logic / 五个显示层 / 空中槽位 / 实体本体），
    全部按偏移从大到小一次性删掉，最后统一改各表计数。
    """
    return _delete_set(sess, [obj['id']], verify_after=verify_after)


def _delete_set(sess, root_ids, verify_after=True):
    import vera_edit
    objs = _objects_cache(sess)
    by_id = {o['id']: o for o in objs}
    # ① 收集：给定的一批 + 所有 slave_owner 指向它们的（递归）
    todo = {i: by_id[i] for i in root_ids if i in by_id}
    frontier = list(todo)
    while frontier:
        cur = frontier.pop()
        for o2 in objs:
            if o2.get('slave_owner') == cur and o2['id'] not in todo:
                todo[o2['id']] = o2
                frontier.append(o2['id'])
    for o2 in objs:
        if o2.get('transporter') in todo or o2.get('bunker_occupant') in todo:
            raise ValueError('对象 %d（%s）还载着/进驻着 %d，先把它放出来再删'
                             % (o2.get('transporter') or o2.get('bunker_occupant'),
                                o2['type'], o2['id']))
    ids = set(todo)
    # 建筑占的格子（删它自己的格子时用；载具/步兵这里为空）
    my_cells = {c for c, items in occupancy(sess)[0].items()
                for (i, _l) in items if i in ids}
    cat_of_all = {o['id']: o['cat'] for o in objs}
    if any(cat_of_all.get(i) == 'Structure' for i in ids):
        my_cells = {c for c, items in occupancy(sess)[0].items()
                    for (i, _l) in items if i in ids}

    edits = []
    patches = []
    counts = {}

    def _note_count(count_off, delta):
        counts[count_off] = counts.get(count_off, 0) + delta

    # ② 占位表：把要删的从各格里摘掉，空了的格子整条删
    occ, n_occ = occupancy(sess)
    occ_off, _oc, _ox, occ_rows = _seq_region(sess, 'occupancy', 'cells')
    cell_rows = {k: (a, b) for k, a, b, _i in occ_rows}
    for cell, items in occ.items():
        keep = [(i, l) for i, l in items if i not in ids]
        if len(keep) == len(items):
            continue
        a, b = cell_rows[cell]
        if keep:
            body = struct.pack('<Q', len(keep)) + b''.join(struct.pack('<QI', *x) for x in keep)
            edits.append((0, a, b - a, body, 0))          # 只换值，不改计数
        else:
            key_a = a - 4
            edits.append((occ_off, key_a, b - key_a, b'', 0))
            _note_count(occ_off, -1)

    # ③ 原始位表：清掉对应类别位（等长原地改）
    rawg, _rn = raw(sess)
    cat_of = {o['id']: o['cat'] for o in objs}
    bit_of = {'Unit': BIT_VEHICLE, 'Aircraft': BIT_OBJECT, 'Structure': BIT_BUILDING}
    left = {}
    for cell, items in occ.items():
        left[cell] = [i for i, _l in items if i not in ids]
    for cell, item in rawg.items():
        for plane, key, bitname in (('Ground', 'ground', 'ground_off'),
                                    ('Bridge', 'deck', 'deck_off')):
            for vid in ids:
                b = bit_of.get(cat_of.get(vid))
                if b is None:
                    continue
                same = any(cat_of.get(i) == cat_of.get(vid) for i in left.get(cell, []))
                cur = sess.buf[item[key]]
                if not same and (cur & b):
                    patches.append((item[bitname], bytes([cur & ~b & 0xFF])))
                break

    # ④ logic + 五个显示层：删元素
    for name, idx in (('logic', None),) + tuple(('display', L) for L in range(5)):
        if idx is None:
            a, cnt, _el = _sub_seq(sess, name)
        else:
            a, cnt, _el = _sub_tuple_seq(sess, name, idx)
        o = a + 8
        removed = 0
        for _k in range(cnt):
            v = struct.unpack_from('<Q', sess.buf, o)[0]
            if v in ids:
                edits.append((0, o, 8, b'', 0))
                removed += 1
            o += 8
        if removed:
            _note_count(a, -removed)

    # ④b 建筑的隐形 / 基地预留：把它占的格子整条删掉
    for grid, field in (('hidden_occupation', 'cells'), ('base_reservations', 'masks')):
        g_off, _gc, _gx, g_rows = _seq_region(sess, grid, field)
        for key, a, b, _i in g_rows:
            if key in my_cells:
                edits.append((g_off, a - 4, b - (a - 4), b'', 0))
                _note_count(g_off, -1)

    # ⑤ 空中槽位
    a_off, a_cnt, _ax, a_rows = _seq_region(sess, 'air_slots', 'cells')
    air_hits = [(k, a, b) for k, a, b, _i in a_rows if struct.unpack_from('<Q', sess.buf, a)[0] in ids]
    for k, a, b in air_hits:
        edits.append((a_off, a - 4, b - (a - 4), b'', 0))
        _note_count(a_off, -1)

    # ⑥ 实体本体
    ent_a, _eb, _et = substrate_fields(sess)['entities']
    rows = entity_rows(sess)
    ent_removed = 0
    for eid, a, b in rows:
        if eid in ids:
            edits.append((ent_a, a - 8, b - (a - 8), b'', 0))
            ent_removed += 1
    if ent_removed:
        _note_count(ent_a, -ent_removed)

    # ⑦ 计数：从"原值"算，而不是累加
    count_writes = []
    for count_off, delta in counts.items():
        cur = struct.unpack_from('<Q', sess.buf, count_off)[0]
        count_writes.append((count_off, struct.pack('<Q', cur + delta)))

    apply_batch(sess, edits, patches + count_writes)
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '删除后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return sorted(ids)


# ---------------- 建筑快路径用的缓存读取 ----------------

def _unwrap_type(sess, t):
    """把 `name → newtype/alias` 这层壳脱掉，拿到真正的 map/seq 类型。"""
    sch = sess.schema
    for _ in range(8):
        if t.kind == 'name':
            sh = sch.structs.get(t.a)
            if sh is not None and sh[0] in ('newtype', 'alias'):
                t = sh[1]
                continue
            return t
        if t.kind in ('newtype', 'alias'):
            t = t.a
            continue
        return t
    return t

_ANIM_CACHE = {}


def anim_rows(sess):
    """→ {动画id: (值起, 值止)}，缓存。建筑挪位要平移动画坐标，逐个 locate 太贵。"""
    ck = id(sess.walker)
    hit = _ANIM_CACHE.get(ck)
    if hit is not None:
        return hit[1]
    a, _b, t = substrate_fields(sess)['anims']
    t = _unwrap_type(sess, t)                  # AnimStore → map<u64,AnimObject>
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    o = a + 8
    out = {}
    for _ in range(n):
        aid = struct.unpack_from('<Q', sess.buf, o)[0]
        start = o + 8
        o = sess.walker._value(t.b, start, 1)
        out[aid] = (start, o)
    if len(_ANIM_CACHE) > 4:
        _ANIM_CACHE.clear()
    _ANIM_CACHE[ck] = (sess.walker, out)
    return out


def grid_values(sess, grid, field):
    """→ {格子: 值的原始字节}（按文件顺序），用于整段重建 body。"""
    out = {}
    for key, a, b, _i in _ordered_cells(sess, grid, field):
        out[key] = bytes(sess.buf[a:b])
    return out


def _body_from_values(vals):
    return b''.join(struct.pack('<HH', c[0], c[1]) + v for c, v in vals.items())


def move_building_fast(sess, obj, rx, ry, verify_after=True):
    """整座建筑挪位：地基整体平移，一趟拼完（占位/原始位/隐形/预留/坐标/动画）。"""
    import vera_edit
    if obj['cat'] != 'Structure':
        raise ValueError('这不是建筑（%s）' % obj['cat'])
    base = (obj['rx'], obj['ry'])
    if base == (rx, ry):
        return rx, ry
    occ, _n = occupancy(sess)
    cells = [(c, l) for c, items in occ.items() for (i, l) in items if i == obj['id']]
    if not cells:
        raise ValueError('建筑 %d 在占位格里没有登记' % obj['id'])
    rel = [(c[0] - base[0], c[1] - base[1], l) for c, l in cells]
    for dx, dy, _l in rel:
        t = (rx + dx, ry + dy)
        if occ.get(t):
            raise ValueError('目标格 %s 已经有对象（地基放不下）' % (t,))

    # ① 占位表整段重建
    new_occ = {}
    for c, items in occ.items():
        keep = [(i, l) for (i, l) in items if i != obj['id']]
        if keep:
            new_occ[c] = keep
    for dx, dy, l in rel:
        new_occ.setdefault((rx + dx, ry + dy), []).append((obj['id'], l))

    # ② 原始位表整段重建（旧格清 0x80 除非还有别的建筑）
    raw_vals = grid_values(sess, 'raw_cell_occupation', 'cells')
    struct_left = {}
    for c, items in new_occ.items():
        struct_left[c] = any(_cat_of(sess, i) == 'Structure' for i, _l in items)
    for c, l in cells:
        if c in raw_vals:
            v = bytearray(raw_vals[c])
            idx = 0 if l == 0 else 1
            if not struct_left.get(c):
                v[idx] = v[idx] & ~BIT_BUILDING & 0xFF
            raw_vals[c] = bytes(v)
    for dx, dy, l in rel:
        t = (rx + dx, ry + dy)
        v = bytearray(raw_vals.get(t, b'\x00\x00\x00\x00'))
        v[0 if l == 0 else 1] = v[0 if l == 0 else 1] | BIT_BUILDING
        raw_vals[t] = bytes(v)

    # ③ 隐形 / 基地预留：把老格的值搬到新格
    extras = {}
    for grid, field in (('hidden_occupation', 'cells'), ('base_reservations', 'masks')):
        vals = grid_values(sess, grid, field)
        extra = {c: vals[c] for c, _l in cells if c in vals}
        for c, _l in cells:
            vals.pop(c, None)
        for dx, dy, _l in rel:
            src = (base[0] + dx, base[1] + dy)
            if src in extra:
                vals[(rx + dx, ry + dy)] = extra[src]
        extras[grid] = vals

    edits = []
    occ_off, _oc, _ox, occ_rows = _seq_region(sess, 'occupancy', 'cells')
    edits.append((occ_off, occ_off + 8, occ_rows[-1][2] - (occ_off + 8) if occ_rows else 0,
                  _occ_body(new_occ), len(new_occ)))
    for grid, field, vals in (('raw_cell_occupation', 'cells', raw_vals),
                              ('hidden_occupation', 'cells', extras['hidden_occupation']),
                              ('base_reservations', 'masks', extras['base_reservations'])):
        off, _c, _x, rows = _seq_region(sess, grid, field)
        edits.append((off, off + 8, rows[-1][2] - (off + 8) if rows else 0,
                      _body_from_values(vals), len(vals)))

    # ④ 实体坐标 + 动画坐标（等长原位改）
    patches = []
    fo = entity_field_offsets(sess, obj['id'])
    patches.append((fo['start'] + fo['rx'], struct.pack('<H', rx)))
    patches.append((fo['start'] + fo['ry'], struct.pack('<H', ry)))
    patches += _level_patches(sess, obj['id'], terrain_level_at(sess, rx, ry))
    ddx, ddy = rx - base[0], ry - base[1]
    anims = {aid for (bid, _s), aid in building_anim_refs(sess).items() if bid == obj['id']}
    if anims:
        rows = anim_rows(sess)
        for aid in anims:
            if aid not in rows:
                continue
            start, _end = rows[aid]
            f, _e = sess.walker.struct_fields('AnimObject', start)
            m = {n: (a, b, tt) for n, a, b, tt in f}
            wx, wy, wz = struct.unpack_from('<iii', sess.buf, m['world_coord'][0])
            patches.append((m['world_coord'][0],
                            struct.pack('<iii', wx + ddx * 256, wy + ddy * 256, wz)))

    apply_batch(sess, edits, patches)
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '挪建筑后长度对不上（%d / %d）' % (end, len(sess.buf)))
    obj['rx'], obj['ry'] = rx, ry
    return rx, ry


_CAT_CACHE = {}


def _cat_of(sess, eid):
    """对象 id → 类别。★缓存里必须**同时存 walker**，否则 id 被回收复用后会拿到
    上一份存档的类别表（踩过：批量改所属的用例偶发失败）。"""
    ck = id(sess.walker)
    hit = _CAT_CACHE.get(ck)
    if hit is None:
        hit = (sess.walker, {o['id']: o['cat'] for o in _objects_cache(sess)})
        if len(_CAT_CACHE) > 4:
            _CAT_CACHE.clear()
        _CAT_CACHE[ck] = hit
    return hit[1].get(eid)


def _display_rows(sess):
    """→ {层: [对象id...]}（内层用缓存偏移，不再逐个 locate）。"""
    out = {}
    for L in range(5):
        a, n, _el = _sub_tuple_seq(sess, 'display', L)
        o = a + 8
        out[L] = [struct.unpack_from('<Q', sess.buf, o + 8 * k)[0] for k in range(n)]
    return out


def clone_building_fast(sess, obj, rx, ry, verify_after=True):
    """克隆建筑：**一趟拼完**，连动画一起复制。

    与 `clone_building` 语义一致（地基按模板形状、每格 0x80、hidden/base 照抄、
    动画逐个复制并改 owner/坐标），但把所有追加攒成一批：
      anims / 实体 / logic / display / 占位 / 原始位 / 隐形 / 基地预留 各只拼一次。
    """
    import vera_edit
    if obj['cat'] != 'Structure':
        raise ValueError('这不是建筑（%s）' % obj['cat'])
    base = (obj['rx'], obj['ry'])
    occ, _n = occupancy(sess)
    cells = [(c, l) for c, items in occ.items() for (i, l) in items if i == obj['id']]
    if not cells:
        raise ValueError('建筑 %d 在占位格里没有登记（墙/装饰类不占格，不能克隆）'
                         % obj['id'])
    rel = [(c[0] - base[0], c[1] - base[1], l) for c, l in cells]
    blocked = [(rx + dx, ry + dy) for dx, dy, _l in rel
               if occ.get((rx + dx, ry + dy))]
    if blocked:
        raise ValueError(_fit_message(sess, obj, rel, (rx, ry), blocked))
    check_placement(sess, [(rx + dx, ry + dy) for dx, dy, _l in rel], '地基',
                    anchor=(rx, ry))
    check_terrain(sess, [(rx + dx, ry + dy) for dx, dy, _l in rel], '地基')
    targets = []
    for dx, dy, l in rel:
        t = (rx + dx, ry + dy)
        if occ.get(t):
            blocked.append(t)
        targets.append((t, l))

    # ① 分配 id：建筑本体 + 每个要复制的动画
    rows = entity_rows(sess)
    cursor_off, _ce, _ct = sess.walker.resolve(['sim', 'substrate', 'next_stable_object_id'])
    next_id = max(max(r[0] for r in rows),
                  struct.unpack_from('<Q', sess.buf, cursor_off)[0]) + 1
    new_bid = next_id
    next_id += 1
    nat_off, _ne, nt = sess.walker.resolve(['sim', 'native_unique_ids'])
    nat_value_off = None
    next_native = None
    if sess.buf[nat_off]:
        f, _e = sess.walker.struct_fields('NativeUniqueIdCursor', nat_off + 1)
        nm = {n: (a, b, tt) for n, a, b, tt in f}
        nat_value_off = nm['value'][0]
        next_native = struct.unpack_from('<I', sess.buf, nat_value_off)[0]

    # ② 实体副本（id / 坐标）
    src_row = next(r for r in rows if r[0] == obj['id'])
    raw = bytearray(sess.buf[src_row[1]:src_row[2]])
    fo = entity_field_offsets(sess, obj['id'])
    struct.pack_into('<Q', raw, 0, new_bid)
    struct.pack_into('<H', raw, fo['rx'], rx)
    struct.pack_into('<H', raw, fo['ry'], ry)
    _level_in_copy(sess, raw, terrain_level_at(sess, rx, ry), fo)

    # ③ 动画副本：逐个复制，改 id / native / owner / 坐标；槽位指回新动画
    slots = building_slot_offsets(sess, obj['id'])
    anims = anim_rows(sess)
    disp = _display_rows(sess)
    ddx, ddy = rx - base[0], ry - base[1]
    anim_body = b''
    disp_add = {L: [] for L in range(5)}
    mapping = {}
    for _sl, _t, rel_v, old_aid in slots:
        if old_aid is None or old_aid not in anims:
            continue
        a0, b0 = anims[old_aid]
        ab = bytearray(sess.buf[a0:b0])
        f, _e = sess.walker.struct_fields('AnimObject', a0)
        m = {n: (x, y, tt) for n, x, y, tt in f}
        new_aid = next_id
        next_id += 1
        struct.pack_into('<Q', ab, 0, new_aid)
        if nat_value_off is not None:
            struct.pack_into('<i', ab, m['native_unique_id'][0] - a0, next_native)
            next_native += 1
        rel_w = m['world_coord'][0] - a0
        wx, wy, wz = struct.unpack_from('<iii', ab, rel_w)
        struct.pack_into('<iii', ab, rel_w, wx + ddx * 256, wy + ddy * 256, wz)
        rel_o = m['owner_entity'][0] - a0
        if sess.buf[m['owner_entity'][0]]:
            struct.pack_into('<Q', ab, rel_o + 1, new_bid)
        else:
            ab = ab[:rel_o] + b'\x01' + struct.pack('<Q', new_bid) + ab[rel_o + 1:]
        anim_body += struct.pack('<Q', new_aid) + bytes(ab)
        mapping[old_aid] = new_aid
        layer = next((L for L, ids in disp.items() if old_aid in ids), 2)
        disp_add[layer].append(new_aid)
    for _sl, _t, rel_v, old_aid in slots:
        if old_aid is not None and old_aid in mapping:
            struct.pack_into('<Q', raw, rel_v, mapping[old_aid])

    # ④ 四张格网的追加内容
    hidden_vals = grid_values(sess, 'hidden_occupation', 'cells')
    base_vals = grid_values(sess, 'base_reservations', 'masks')
    occ_add = b''
    for (t, l) in targets:
        occ_add += struct.pack('<HH', t[0], t[1]) + struct.pack('<Q', 1) + struct.pack('<QI', new_bid, l)
    raw_add = b''
    hid_add = b''
    bas_add = b''
    for (dx, dy, l), (t, _l2) in zip(rel, targets):
        src_cell = (base[0] + dx, base[1] + dy)
        raw_add += (struct.pack('<HH', t[0], t[1])
                    + bytes([BIT_BUILDING if l == 0 else 0,
                             BIT_BUILDING if l == 1 else 0, 0, 0]))
        if src_cell in hidden_vals:
            hid_add += struct.pack('<HH', t[0], t[1]) + hidden_vals[src_cell]
        if src_cell in base_vals:
            bas_add += struct.pack('<HH', t[0], t[1]) + base_vals[src_cell]

    # ⑤ 各表末尾追加（每张表只拼一次）
    def add_edit(seq_off, seq_end, n, body):
        return (seq_off, seq_end, 0, body, n + 1) if body else None

    l_off, l_n, _le = _sub_seq(sess, 'logic')
    l_end = l_off + 8 + 8 * l_n
    ent_a, _eb, _et = substrate_fields(sess)['entities']
    ent_end = rows[-1][2] if rows else ent_a + 8
    edits = []
    edits.append((l_off, l_end, 0, struct.pack('<Q', new_bid), l_n + 1))
    edits.append((ent_a, ent_end, 0, struct.pack('<Q', new_bid) + bytes(raw), len(rows) + 1))
    # 显示层：[2] 放建筑本体，动画进它们原来所在的层
    for L in range(5):
        ids = list(disp_add[L])
        if L == 2:
            ids.append(new_bid)
        if not ids:
            continue
        a, n, _el = _sub_tuple_seq(sess, 'display', L)
        edits.append((a, a + 8 + 8 * n, 0, b''.join(struct.pack('<Q', v) for v in ids), n + len(ids)))
    for grid, field, body in (('occupancy', 'cells', occ_add),
                              ('raw_cell_occupation', 'cells', raw_add),
                              ('hidden_occupation', 'cells', hid_add),
                              ('base_reservations', 'masks', bas_add)):
        if not body:
            continue
        off, _c, _x, grows = _seq_region(sess, grid, field)
        edits.append((off, grows[-1][2] if grows else off + 8, 0, body,
                      len(grows) + len(targets)))
    if anim_body:
        an_a, _ab, _at = substrate_fields(sess)['anims']
        an_n = struct.unpack_from('<Q', sess.buf, an_a)[0]
        an_end = an_a + 8
        for aid, (a0, b0) in anims.items():
            an_end = max(an_end, b0)
        edits.append((an_a, an_end, 0, anim_body, an_n + len(mapping)))

    patches = [(cursor_off, struct.pack('<Q', next_id))]
    if nat_value_off is not None:
        patches.append((nat_value_off, struct.pack('<I', next_native)))
    apply_batch(sess, edits, patches)
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '克隆建筑后长度对不上（%d / %d）' % (end, len(sess.buf)))
    return new_bid


# ============================================================================
# 坐标合法性：RA2 的地图是**等距菱形**，不是矩形
# ============================================================================
_BOUNDS_CACHE = {}


def map_dims(sess):
    """→ (W, H, S)：地图的格子宽、高，以及等距网格边长 S=W+H。

    · `W` = `sim.playfield_bounds.base`（就是地图 `[Map] Size=` 的第 3 个数，
      实测 all01umd.map 是 `Size=0,0,80,80`、sov01umd.map 是 `Size=0,0,110,400`）；
    · `S` = `sim.map.overlay_grid.width`（实测 160 / 510，正好等于 W+H）；
    · `H` = S - W（存档里没有单独存地图高度，只能这么反推）。
    """
    W = H = S = None
    try:
        off, _e, _t = sess.walker.resolve(['sim', 'playfield_bounds'])
        if sess.buf[off]:
            f, _e2 = sess.walker.struct_fields('PlayfieldBounds', off + 1)
            m = {n: (a, b, t) for n, a, b, t in f}
            W = struct.unpack_from('<i', sess.buf, m['base'][0])[0]
    except Exception:                                  # noqa: BLE001
        _swallow()
    try:
        off, _e, _t = sess.walker.resolve(['sim', 'map', 'overlay_grid'])
        if sess.buf[off]:
            f, _e2 = sess.walker.struct_fields('OverlayGrid', off + 1)
            m = {n: (a, b, t) for n, a, b, t in f}
            S = struct.unpack_from('<H', sess.buf, m['width'][0])[0]
    except Exception:                                  # noqa: BLE001
        _swallow()
    # ★权威来源：`session.map_width/map_height` 就是等距网格边长（SOV 实测 510×510，
    #   而地图文件是 `Size=0,0,110,400` —— 110+400=510 ✓）。
    #   有它就优先用它，`overlay_grid` 只当兜底。
    try:
        off, _e, _t = sess.walker.resolve(['sim', 'session'])
        f, _e2 = sess.walker.struct_fields('ScenarioSession', off)
        m = {n: (a, b, t) for n, a, b, t in f}
        mw = struct.unpack_from('<H', sess.buf, m['map_width'][0])[0]
        mh = struct.unpack_from('<H', sess.buf, m['map_height'][0])[0]
        if 0 < mw < 4096 and mw == mh:
            S = mw
    except Exception:                                  # noqa: BLE001
        _swallow()
    if W and S and S > W:
        H = S - W
    return W, H, S


def iso_to_cell(x, y, W):
    """存档坐标 → **FA2 的格子坐标**。不是整数格就返回 None。

    ★★★ 这是本轮的关键：
      存档里的 `Position.rx/ry` 是**半格精度**的等距坐标（0..W+H），
      而 FA2 的「全局搜索▸坐标」用的是**整数格** (cx, cy) ∈ [0,W)×[0,H)。
      换算：`cx = (x - y + W) / 2`、`cy = (x + y - W) / 2` —— **必须整除**。
      玩家实测：`(20,20)`、`(221,202)` 在 FA2 里都报「无效坐标」，
      因为这两个点换算后都落在半格上（`x+y-W` 是奇数）。
    """
    t = x + y - W
    u = x - y + W
    if t % 2 or u % 2:
        return None
    return u // 2, t // 2


def cell_to_iso(cx, cy, W):
    """FA2 格子坐标 → 存档坐标：`x = cx + cy`、`y = W + cy - cx`。"""
    return cx + cy, W + cy - cx


def placement_bounds(sess):
    """→ 落点合法范围（带缓存）。**与 FA2 一致：必须是整数格且在 [0,W)×[0,H)。**"""
    ck = id(sess.walker)
    hit = _BOUNDS_CACHE.get(ck)
    if hit is not None:
        return hit[1]
    W, H, S = map_dims(sess)
    cells = list(occupancy(sess)[0])
    env = None
    if cells:
        sums = [c[0] + c[1] for c in cells]
        diffs = [c[0] - c[1] for c in cells]
        env = {'x': (min(c[0] for c in cells), max(c[0] for c in cells)),
               'y': (min(c[1] for c in cells), max(c[1] for c in cells)),
               'sum': (min(sums), max(sums)), 'diff': (min(diffs), max(diffs))}
    b = {'W': W, 'H': H, 'S': S, 'envelope': env,
         'mode': 'cells' if (W and H) else 'envelope'}
    if len(_BOUNDS_CACHE) > 4:
        _BOUNDS_CACHE.clear()
    _BOUNDS_CACHE[ck] = (sess.walker, b)
    return b


def cell_ok(b, cells, anchor=None):
    """不抛异常的快速判断：这批格子在不在**地图菱形**里（引擎口径）。

    ★只有**锚点**需要是"整数格"（FA2 能显示的坐标）；地基其它格子随锚点走，
      它们的 `x+y` 奇偶会交替 —— 要求每格都整数是错的（一栋 2×2 建筑必然一半奇一半偶）。
    """
    if b['mode'] == 'cells':
        W, H = b['W'], b['H']
        for (x, y) in cells:
            if not (W < x + y <= W + 2 * H and abs(x - y) < W):
                return False
        if anchor is not None:
            c = iso_to_cell(anchor[0], anchor[1], W)
            if c is None or not (0 <= c[0] < W and 0 <= c[1] < H):
                return False
        return True
    e = b.get('envelope')
    if not e:
        return True
    for (x, y) in cells:
        if not (e['x'][0] <= x <= e['x'][1] and e['y'][0] <= y <= e['y'][1]):
            return False
    return True


def check_placement(sess, cells, what='目标', anchor=None, parity_of=None):
    """检查落点是否在图上。判据 = **FA2 口径的整数格坐标**。

    `cx = (x-y+W)/2`、`cy = (x+y-W)/2` 必须整除，且 cx∈[0,W)、cy∈[0,H)。
    """
    b = placement_bounds(sess)
    if b['mode'] != 'cells':
        if cell_ok(b, cells):
            return
        raise ValueError('%s 落在本档已有格点范围之外。' % what)
    W, H = b['W'], b['H']
    for (x, y) in cells:
        if not (W < x + y <= W + 2 * H and abs(x - y) < W):
            c = iso_to_cell(x, y, W)
            raise ValueError(
                '%s (%d,%d) 在图外（菱形判据：%d < x+y ≤ %d 且 |x-y| < %d）。'
                '\n该点%s。'
                % (what, x, y, W, W + 2 * H, W,
                   '本身也不满足 FA2 的整数格要求（x+y-W 为奇数）' if c is None else ''))
    if anchor is not None and parity_of is not None:
        # ★挪动**已有对象**时只要求"奇偶跟原来一致"：实测现役单位本来就站在半格上
        #   （(55,84) → x+y-W=59 是奇数），要求整数格会让它们全都挪不动。
        #   FA2 的整数格限制只针对"新放置/输入坐标"。
        if (anchor[0] + anchor[1]) % 2 != (parity_of[0] + parity_of[1]) % 2:
            raise ValueError(
                '%s (%d,%d) 与原点 (%d,%d) 不在同一套格线上（奇偶不一致）：'
                '挪动已有对象请保持 dx+dy 为偶数（如 (2,2)、(0,2)），'
                '否则它会挪到"半格"上、和邻格错开。'
                % (what, anchor[0], anchor[1], parity_of[0], parity_of[1]))
    elif anchor is not None:
        c = iso_to_cell(anchor[0], anchor[1], W)
        if c is None:
            raise ValueError(
                '%s (%d,%d) 是"半格"：FA2 的坐标输入只认 x+y-W 为**偶数**的格子'
                '（这里 x+y-W=%d 是奇数）⇒ FA2 会报「无效坐标」，虽然引擎能载入。\n'
                '本图 Size=%d×%d；相邻的整数格通常把 x 或 y 挪 1 就是。'
                % (what, anchor[0], anchor[1], anchor[0] + anchor[1] - W, W, H))
        if not (0 <= c[0] < W and 0 <= c[1] < H):
            raise ValueError(
                '%s (%d,%d) 超出地图：FA2 坐标是 (%d,%d)，本图只有 %d×%d 格（0..%d / 0..%d）。'
                % (what, anchor[0], anchor[1], c[0], c[1], W, H, W - 1, H - 1))
    return


# ============================================================================
# 地形合法性：能不能"站"在这块地上（水域/悬崖/高度不齐）
# ============================================================================
_TERRAIN_CACHE = {}


def terrain_grid(sess):
    """→ {'w','h','mc','level'} 的数组偏移；没有 zone_grid 时返回 None（带缓存）。

    `zone_grid.base_topology` 里：
      · `movement_classes: seq<u8>` 每格一个位掩码，**bit0 = 地面可通行**
        （实测：陆地 7；水面 6/2；不可通行 0）；
      · `levels: seq<u8>` 每格高度（0/4/8/12…），同一块地基必须齐平，否则是斜坡/悬崖。
    """
    ck = id(sess.walker)
    hit = _TERRAIN_CACHE.get(ck)
    if hit is not None:
        return hit[1]
    out = None
    try:
        off, _e, _t = sess.walker.resolve(['sim', 'map', 'zone_grid'])
        if sess.buf[off]:
            f, _e1 = sess.walker.struct_fields('RetainedZoneGrid', off + 1)
            m = {n: (a, b, tt) for n, a, b, tt in f}
            w = struct.unpack_from('<H', sess.buf, m['width'][0])[0]
            h = struct.unpack_from('<H', sess.buf, m['height'][0])[0]
            bf, _e2 = sess.walker.struct_fields('BaseZoneTopology', m['base_topology'][0])
            bm = {n: (a, b, tt) for n, a, b, tt in bf}

            def _arr(name):
                a = bm[name][0]
                return a + 8, struct.unpack_from('<Q', sess.buf, a)[0]
            mc, _nmc = _arr('movement_classes')
            lv, _nlv = _arr('levels')
            if 0 < w < 4096 and 0 < h < 4096 and _nmc >= w * h and _nlv >= w * h:
                out = {'w': w, 'h': h, 'mc': mc, 'level': lv}
    except Exception:                                  # noqa: BLE001
        out = None
    if len(_TERRAIN_CACHE) > 4:
        _TERRAIN_CACHE.clear()
    _TERRAIN_CACHE[ck] = (sess.walker, out)
    return out


def check_terrain(sess, cells, what='目标'):
    """检查这批格子能不能站建筑：地面可通行 + 同一地基高度一致。"""
    g = terrain_grid(sess)
    if g is None:
        return                                   # 没有地形网格（老档/异常），跳过
    w, h = g['w'], g['h']
    bad_water = []
    levels = {}
    for (x, y) in cells:
        if not (0 <= x < w and 0 <= y < h):
            bad_water.append(((x, y), '超出地形网格'))
            continue
        i = y * w + x
        mc = sess.buf[g['mc'] + i]
        lvl = sess.buf[g['level'] + i]
        if not (mc & 1):
            bad_water.append(((x, y), '地格不可通行（水面/悬崖，movement_class=0x%02X）' % mc))
        levels[(x, y)] = lvl
    if bad_water:
        (x, y), why = bad_water[0]
        raise ValueError('%s (%d,%d) 不能放建筑：%s。' % (what, x, y, why))
    if len(set(levels.values())) > 1:
        lo = min(levels.values())
        hi = max(levels.values())
        raise ValueError('%s 跨了不同高度（%d..%d），是斜坡/悬崖边，整块地基必须齐平。'
                         % (what, lo, hi))


def fa2_coord(sess, x, y):
    """给人看的坐标标签。

    ★★★**FA2 显示的坐标就是存档里的 (x,y)**（玩家截图里「当前坐标: 210, 226」
      与存档里的 210,226 完全一致）—— 不存在第二套"格子坐标"。我上一版推的
      (cx,cy) 换算是错的，这里只做"是不是整数格"的提示。
    """
    W, _H, _S = map_dims(sess)
    if not W:
        return '(%d,%d)' % (x, y)
    return '(%d,%d)' % (x, y) if iso_to_cell(x, y, W) else '(%d,%d)［半格］' % (x, y)


def terrain_level_at(sess, x, y):
    """该格的地形高度（`levels[]`）；没有地形网格时返回 None。"""
    g = terrain_grid(sess)
    if not g or not (0 <= x < g['w'] and 0 <= y < g['h']):
        return None
    return sess.buf[g['level'] + y * g['w'] + x]


def _level_patches(sess, eid, level):
    """把对象的**海拔**改到目标格的高度：`position.z` 与 `exact_z_leptons`。

    ★★"向上了一格"的根因：克隆建筑时只改了 `rx/ry`，`z` 还是模板的（YAPOWR 模板在
      高度 8 的台地上），新位置是高度 0 ⇒ 建筑浮起 8 层，等距视角里就像往上偏了一格。
      引擎的 `exact_z_leptons` 与 `z` 的关系实测是 `exact = level * 104`。
    """
    if level is None:
        return []
    fo = entity_field_offsets(sess, eid)
    out = [(fo['start'] + fo['z'], bytes([level & 0xFF]))]
    if fo.get('exact_z') is not None:
        out.append((fo['start'] + fo['exact_z'], struct.pack('<i', level * 104)))
    return out


def _level_in_copy(sess, raw, level, fo):
    """克隆副本里就地改海拔（用 `entity_field_offsets` 给的**相对**偏移）。

    ★踩过：这里一开始写了硬编码 4/5/6 —— 那是实体头部的 emp/stage 字段，
      不是 `position.z`，结果把副本头部改坏、海拔没变。
    """
    if level is None or fo.get('z') is None:
        return
    struct.pack_into('<B', raw, fo['z'], level & 0xFF)
    if fo.get('exact_z') is not None:
        struct.pack_into('<i', raw, fo['exact_z'], level * 104)


def move_many(sess, objs, dx, dy, verify_after=True):
    """把一批对象**整体平移** (dx, dy)：一次拼接改完占位表、原始位表与坐标。

    只处理 1×1 的载具/飞机（建筑要整块地基，另走 `move_building`）。
    ★做法与 `move_unit_fast` 一样，只是"移动集"从 1 个变成 N 个：
      先在内存里把占位表改成最终形态、原始位表按最终占位重算，再一次 `apply_batch`。
    """
    import vera_edit
    objs = [o for o in objs if o['cat'] in ('Unit', 'Aircraft')]
    if not objs:
        raise ValueError('批量挪位只支持载具/飞机')
    if any(o.get('airborne') for o in objs):
        raise ValueError('批量挪位不支持离地单位（空中槽位是每格唯一的，得逐个挪）')
    if dx == 0 and dy == 0:
        return 0
    occ, _n = occupancy(sess)
    ids = {o['id'] for o in objs}
    # ① 目标格：必须空，或者空出来的也是本批要走的格子
    targets = {}
    for o in objs:
        t = (o['rx'] + dx, o['ry'] + dy)
        check_placement(sess, [t], anchor=t, parity_of=(o['rx'], o['ry']))
        targets[o['id']] = t
    leaves = {(o['rx'], o['ry']) for o in objs}
    for o in objs:
        t = targets[o['id']]
        if occ.get(t) and not all(i in ids for i, _l in occ[t]):
            raise ValueError('目标格 %s 被别的对象占着，整批平移放不下' % (t,))
        if len(targets.values()) != len(set(targets.values())):
            raise ValueError('平移后有对象重叠，检查 dx/dy 是否与间距冲突')

    # ② 占位表：先摘掉本批，再按目标格放回
    new_occ = {}
    for c, items in occ.items():
        keep = [(i, l) for (i, l) in items if i not in ids]
        if keep:
            new_occ[c] = keep
    for o in objs:
        t = targets[o['id']]
        layer = 0
        for eid, lay in occ.get((o['rx'], o['ry']), []):
            if eid == o['id']:
                layer = lay
        new_occ.setdefault(t, []).append((o['id'], layer))

    # ③ 原始位表：按"最终占位"重算这两批格子的位
    raw_vals = grid_values(sess, 'raw_cell_occupation', 'cells')
    cat_of = {x['id']: x['cat'] for x in _objects_cache(sess)}
    touched = set(targets.values()) | leaves
    for cell in touched:
        items = new_occ.get(cell, [])
        for plane_idx, cat in ((0, 'Unit'), (1, 'Aircraft')):
            bit = BIT_VEHICLE if cat == 'Unit' else BIT_OBJECT
            v = bytearray(raw_vals.get(cell, b'\x00\x00\x00\x00'))
            if any(cat_of.get(i) == cat for i, _l in items):
                v[plane_idx] = v[plane_idx] | bit
            else:
                v[plane_idx] = v[plane_idx] & ~bit & 0xFF
            raw_vals[cell] = bytes(v)

    edits = []
    occ_off, _c, _x, occ_rows = _seq_region(sess, 'occupancy', 'cells')
    edits.append((occ_off, occ_off + 8,
                  occ_rows[-1][2] - (occ_off + 8) if occ_rows else 0,
                  _occ_body(new_occ), len(new_occ)))
    raw_off, _c2, _x2, raw_rows = _seq_region(sess, 'raw_cell_occupation', 'cells')
    edits.append((raw_off, raw_off + 8,
                  raw_rows[-1][2] - (raw_off + 8) if raw_rows else 0,
                  _body_from_values(raw_vals), len(raw_vals)))

    patches = []
    for o in objs:
        fo = entity_field_offsets(sess, o['id'])
        t = targets[o['id']]
        patches.append((fo['start'] + fo['rx'], struct.pack('<H', t[0])))
        patches.append((fo['start'] + fo['ry'], struct.pack('<H', t[1])))
        lvl = terrain_level_at(sess, t[0], t[1])
        if lvl is not None:
            patches.append((fo['start'] + fo['z'], bytes([lvl & 0xFF])))
            if fo.get('exact_z') is not None:
                patches.append((fo['start'] + fo['exact_z'],
                                struct.pack('<i', lvl * 104)))
    apply_batch(sess, edits, patches)
    for o in objs:
        o['rx'], o['ry'] = targets[o['id']]
    if verify_after:
        end = vera_edit.verify(sess.schema, sess.buf)
        if end != len(sess.buf):
            raise vera_walk.Desync(end, '批量挪位后长度对不上（%d / %d）'
                                   % (end, len(sess.buf)))
    return len(objs)


def occupant_desc(sess, cell):
    """→ 'GAPOWR（实体 171）' 或 ''（空格）。用于"放不下"的说明。"""
    occ, _n = occupancy(sess)
    items = occ.get(cell) or []
    if not items:
        return ''
    cat = {o['id']: o for o in _objects_cache(sess)}
    parts = []
    for eid, _l in items[:3]:
        o = cat.get(eid)
        parts.append('%s（实体 %d）' % (o['type'] if o else '?', eid))
    if len(items) > 3:
        parts.append('等 %d 个' % len(items))
    return '、'.join(parts)


def find_spot(sess, rel, near, max_r=24):
    """在 `near` 周围找一块能放下"整块地基"（`rel` 形状）的空地 → (x,y) 或 None。

    只挑**整数格锚点**（FA2 能输入），并且过地形判据（水面/悬崖/高度不齐一律跳过）。
    """
    occ, _n = occupancy(sess)
    rawg, _r = raw(sess)
    bd = placement_bounds(sess)
    W = bd.get('W')
    if not W:
        return None
    nx, ny = near
    best = None
    for r in range(0, max_r + 1):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                x, y = nx + dx, ny + dy
                if iso_to_cell(x, y, W) is None:
                    continue
                cells = [(x + ex, y + ey) for ex, ey in rel]
                if any(c in occ or c in rawg for c in cells):
                    continue
                if not cell_ok(bd, cells, anchor=(x, y)):
                    continue
                try:
                    check_terrain(sess, cells)
                except ValueError:
                    continue
                cand = (abs(dx) + abs(dy), (x, y))
                if best is None or cand[0] < best[0]:
                    best = cand
        if best is not None:
            return best[1]
    return None


def _fit_message(sess, obj, rel, anchor, blocked):
    """"地基放不下"的详细说明：占多少格、哪几格被谁占、附近哪里能放。"""
    lines = ['%s 的地基（%d 格）在 (%d,%d) 放不下：%d 格被占。'
             % (obj['type'], len(rel), anchor[0], anchor[1], len(blocked))]
    for c in blocked[:6]:
        lines.append('  · (%d,%d) ← %s' % (c[0], c[1], occupant_desc(sess, c)))
    if len(blocked) > 6:
        lines.append('  · …共 %d 格被占' % len(blocked))
    spot = find_spot(sess, [(dx, dy) for dx, dy, _l in rel], anchor)
    if spot:
        lines.append('附近能放整块地基的位置：(%d,%d)' % spot)
    return '\n'.join(lines)
