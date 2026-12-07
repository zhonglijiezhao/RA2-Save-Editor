"""VERA20K 存档的只读浏览：对象（单位/步兵/建筑/飞机）与地图触发。

★★ 数据从哪来（都在类型表里，能顺着字段名走）
    · 对象：`sim.substrate.entities` = `map<u64, GameEntity>`。每个实体有
      `stable_id / owner / type_ref / category / position(rx,ry) / health.current`。
      名字来自 `sim.interner`（`InternedId` 就是它的下标）——**类型名和阵营名都在存档里**，
      不需要读 rules。VERA 运行时没有"指针"，全是值语义，所以这里能老老实实列出来。
    · 触发：`sim.trigger_runtime`。`definitions.trigger_types` 是定义表，
      `triggers` 是与之对齐的 `seq<opt<LiveTrigger>>`（存档期的启用/计时/完成数）。
      `TriggerType.events[].condition.kind` 与 `actions[].entry.kind` 就是原版
      TriggerEventType / ActionType 的编号，所以能直接借 `fa2_tables` 的中文名。

★★ 只读
    这里一个字节都不写。要改值请走 `vera_edit`（目前只有阵营金钱）——
    对象/触发的结构里带 `seq`/`map`，改它们会改变长度，得重新编码整条值流，不在这一版里。
"""

import struct

import vera_walk
from vera_layout import Type


def _u64(buf, off):
    return struct.unpack_from('<Q', buf, off)[0]


def interner(sess):
    """`sim.interner` 那份字符串表（`InternedId` 的下标就是它）。"""
    w = sess.walker
    off, _end, t = w.resolve(['sim', 'interner'])
    cnt = _u64(sess.buf, off)
    off += 8
    elem = t.a
    out = []
    for _ in range(cnt):
        s, off = w.read_at(elem, off)
        out.append(s)
    return out


def _name(names, i):
    if isinstance(i, int) and 0 <= i < len(names):
        return names[i]
    return '#%r' % (i,)


def objects(sess):
    """→ ({'objects': [...], 'by_category': {...}}, )；每个对象带位置与血量。"""
    w = sess.walker
    names = interner(sess)
    off, _end, t = w.resolve(['sim', 'substrate', 'entities'])
    if t.kind != 'map':
        raise vera_walk.Desync(off, 'sim.substrate.entities 不是 map')
    cnt = _u64(sess.buf, off)
    off += 8
    key_t, val_t = t.a, t.b
    label = val_t.a if val_t.kind == 'name' else None
    cats = ('Unit', 'Infantry', 'Structure', 'Aircraft')
    out = []
    by_cat = {}
    for _ in range(cnt):
        oid, off = w.read_at(key_t, off)
        fields, off = w.struct_fields(label, off)
        fmap = {f: (a, b, ft) for f, a, b, ft in fields}
        owner_id, _ = w.read_at(fmap['owner'][2], fmap['owner'][0])
        type_id, _ = w.read_at(fmap['type_ref'][2], fmap['type_ref'][0])
        cat_off = fmap['category'][0]
        cat_idx = struct.unpack_from('<I', sess.buf, cat_off)[0]
        cat = cats[cat_idx] if cat_idx < len(cats) else '?%d' % cat_idx
        pf, _pe = w.struct_fields('Position', fmap['position'][0])
        pmap = {f: (a, b, ft) for f, a, b, ft in pf}
        rx, _ = w.read_at(pmap['rx'][2], pmap['rx'][0])
        ry, _ = w.read_at(pmap['ry'][2], pmap['ry'][0])
        # ★实体之间的引用（删除/体检都要用）：都在 seldom 里或旁路字段
        #   · seldom.slave.owner：奴隶指向主人
        #   · seldom.slave_manager.nodes[].slave：主人登记着它的奴隶
        #   · passenger_role.transporter：乘客指向运载工具
        #   · bunker.occupant：进驻者
        #   · seldom.spawn_owner_id：谁生成的（航母/单位释放）
        refs = {}
        try:
            sf, _se = w.struct_fields('Seldom', fmap['seldom'][0])
            sm = {n: (a, b_, tt) for n, a, b_, tt in sf}
            so = sm['slave'][0]
            refs['slave_owner'] = (struct.unpack_from('<Q', sess.buf, so + 1)[0]
                                   if sess.buf[so] else None)
            sp = sm.get('spawn_owner_id')
            if sp is not None:
                refs['spawn_owner'] = (struct.unpack_from('<Q', sess.buf, sp[0] + 1)[0]
                                       if sess.buf[sp[0]] else None)
            mgr = sm.get('slave_manager')
            nodes = []
            if mgr is not None and sess.buf[mgr[0]]:
                mf, _me = w.struct_fields('SlaveManager', mgr[0] + 1)
                mm = {n: (a, b_, tt) for n, a, b_, tt in mf}
                ns_off, ns_cnt, ns_el = None, 0, None
                for n, a, b_, tt in mf:
                    if n == 'nodes':
                        ns_off = a
                        break
                if ns_off is not None:
                    ns_cnt = struct.unpack_from('<Q', sess.buf, ns_off)[0]
                    o2 = ns_off + 8
                    for _k in range(ns_cnt):
                        nf, o2 = w.struct_fields('SlaveNode', o2)
                        nm = {n: (a, b_, tt) for n, a, b_, tt in nf}
                        no = nm['slave'][0]
                        if sess.buf[no]:
                            nodes.append(struct.unpack_from('<Q', sess.buf, no + 1)[0])
            refs['slave_nodes'] = nodes
            pr = fmap['passenger_role'][0]
            if sess.buf[pr]:
                pf, _pe = w.struct_fields('PassengerRole', pr + 1)
                pm = {n: (a, b_, tt) for n, a, b_, tt in pf}
                to = pm['transporter'][0]
                refs['transporter'] = (struct.unpack_from('<Q', sess.buf, to + 1)[0]
                                       if sess.buf[to] else None)
            bk = fmap['bunker'][0]
            bf, _be = w.struct_fields('BunkerLinks', bk)
            bm = {n: (a, b_, tt) for n, a, b_, tt in bf}
            oc_off = bm['occupant'][0]
            refs['bunker_occupant'] = (struct.unpack_from('<Q', sess.buf, oc_off + 1)[0]
                                       if sess.buf[oc_off] else None)
        except Exception:                                  # noqa: BLE001
            refs = {'slave_owner': None, 'slave_nodes': [], 'transporter': None,
                    'bunker_occupant': None, 'spawn_owner': None}

        # ★P1-3：朝向 / 任务 / 精英等级 / 冻结 —— 全是定长字段，记下偏移便于原地改
        extra = {}
        try:
            bf, _b1 = w.struct_fields('FacingClass', fmap['body_facing'][0])
            bm = {n: (a, b_, tt) for n, a, b_, tt in bf}
            extra['facing'] = struct.unpack_from('<H', sess.buf, bm['current'][0])[0]
            extra['facing_off'] = bm['current'][0]
            mc = fmap['mission'][0]
            extra['mission'] = struct.unpack_from('<i', sess.buf, mc)[0]
            extra['mission_off'] = mc
            vf, _b2 = w.struct_fields('Veterancy', fmap['veterancy'][0])
            vm = {n: (a, b_, tt) for n, a, b_, tt in vf}
            extra['veterancy'] = struct.unpack_from('<f', sess.buf, vm['raw'][0])[0]
            extra['veterancy_off'] = vm['raw'][0]
            extra['deactivated'] = bool(sess.buf[fmap['deactivated'][0]])
            extra['deactivated_off'] = fmap['deactivated'][0]
        except Exception:                              # noqa: BLE001
            extra = {}

        # ★离地判定：`FootAirState.air_spatial_bucket` 是 opt<u16>，有值 = 在空中
        #   （悬停步兵/飞艇/浮空盘都靠这个标记，而不是占位列表）
        fa_a, _fa_b, fa_t = fmap['foot_air']
        airborne = bool(sess.buf[fa_a])
        # 乘客（在运输工具/建筑里）也不在占位列表里 —— `passenger_role: Sparse<..>`，
        # 首字节 0 = 没有角色，非 0 = 有（= 正被谁装着）
        passenger = bool(sess.buf[fmap['passenger_role'][0]])
        hf, _he = w.struct_fields('Health', fmap['health'][0])
        hmap = {f: (a, b, ft) for f, a, b, ft in hf}
        hp, _ = w.read_at(hmap['current'][2], hmap['current'][0])
        item = {'id': oid, 'cat': cat, 'type': _name(names, type_id),
                'owner': _name(names, owner_id), 'rx': rx, 'ry': ry,
                'health': hp, 'off': fmap['stable_id'][0],
                # ★改值要用的偏移（都是定长，原地写就行）
                'type_id': type_id, 'owner_id': owner_id,
                'owner_off': fmap['owner'][0], 'health_off': hmap['current'][0],
                'rx_off': pmap['rx'][0], 'ry_off': pmap['ry'][0],
                'airborne': airborne, 'foot_air_off': fa_a,
                'passenger': passenger,
                'slave_owner': refs.get('slave_owner'),
                'slave_nodes': refs.get('slave_nodes') or [],
                'transporter': refs.get('transporter'),
                'bunker_occupant': refs.get('bunker_occupant'),
                'spawn_owner': refs.get('spawn_owner'),
                'facing': extra.get('facing'), 'facing_off': extra.get('facing_off'),
                'mission': extra.get('mission'), 'mission_off': extra.get('mission_off'),
                'veterancy': extra.get('veterancy'),
                'veterancy_off': extra.get('veterancy_off'),
                'deactivated': extra.get('deactivated'),
                'deactivated_off': extra.get('deactivated_off')}
        out.append(item)
        by_cat[cat] = by_cat.get(cat, 0) + 1
    return out, by_cat


def triggers(sess):
    """→ [{'id','owner','enabled','events':[(kind,text)],'actions':[(kind,text)],
           'timer':(start,duration),'completed','live','index'}]"""
    w = sess.walker
    try:
        from fa2_tables import event_name, action_name
    except Exception:
        event_name = action_name = lambda k: str(k)
    off, _end, _t = w.resolve(['sim', 'trigger_runtime'])
    tf, _o = w.struct_fields('TriggerRuntime', off)
    fmap = {f: (a, b, ft) for f, a, b, ft in tf}

    df, _o2 = w.struct_fields('RuntimeDefinitions', fmap['definitions'][0])
    dmap = {f: (a, b, ft) for f, a, b, ft in df}

    # 定义表
    tt_off = dmap['trigger_types'][0]
    n_def = _u64(sess.buf, tt_off)
    o = tt_off + 8
    defs = []
    for _ in range(n_def):
        f, o = w.struct_fields('TriggerType', o)
        m = {n: (a, b, ft) for n, a, b, ft in f}
        tid, _ = w.read_at(m['id'][2], m['id'][0])
        owner = None
        if m['owner'][2].kind == 'opt':
            tag = sess.buf[m['owner'][0]]
            if tag:
                v, _ = w.read_at(m['owner'][2].a, m['owner'][0] + 1)
                owner = v
        enabled, _ = w.read_at(Type('leaf', 'bool'), m['enabled'][0])
        ev_off = m['events'][0]
        n_ev = _u64(sess.buf, ev_off)
        e = ev_off + 8
        evs = []
        for _i in range(n_ev):
            ef, e = w.struct_fields('RuntimeEvent', e)
            em = {n: (a, b, ft) for n, a, b, ft in ef}
            cond_fields, _ce = w.struct_fields('EventCondition', em['condition'][0])
            cm = {n: (a, b, ft) for n, a, b, ft in cond_fields}
            kind = struct.unpack_from('<i', sess.buf, cm['kind'][0])[0]
            val = struct.unpack_from('<i', sess.buf, cm['value'][0])[0]
            evs.append({'kind': kind, 'name': event_name(kind), 'value': val,
                        'kind_off': cm['kind'][0], 'value_off': cm['value'][0]})
        ac_off = m['actions'][0]
        n_ac = _u64(sess.buf, ac_off)
        a = ac_off + 8
        acs = []
        for _i in range(n_ac):
            af, a = w.struct_fields('RuntimeAction', a)
            am = {n: (x, y, z) for n, x, y, z in af}
            ent, _ae = w.struct_fields('ActionEntry', am['entry'][0])
            em = {n: (x, y, z) for n, x, y, z in ent}
            kind = struct.unpack_from('<i', sess.buf, em['kind'][0])[0]
            p_off = em['params'][0]
            p_cnt = _u64(sess.buf, p_off)
            po = p_off + 8
            params = []
            for _j in range(p_cnt):
                sv, po = w.read_at(Type('leaf', 'str'), po)
                params.append(sv)
            # ★以前这里把 Option 的**存在标记**当成路径点值返回了（永远显示 1），
            #   真正的是紧跟其后的 u32。
            w_off = em['waypoint_index'][0]
            waypoint = (struct.unpack_from('<I', sess.buf, w_off + 1)[0]
                        if sess.buf[w_off] else None)
            acs.append({'kind': kind, 'name': action_name(kind), 'params': params,
                        'kind_off': em['kind'][0], 'params_off': p_off,
                        'waypoint_off': w_off, 'waypoint': waypoint})
        defs.append({'id': tid, 'owner': owner, 'enabled': enabled,
                     'events': evs, 'actions': acs,
                     'enabled_off': m['enabled'][0]})

    # 存档期状态（与定义表对齐）
    live = []
    tr_off = fmap['triggers'][0]
    n_live = _u64(sess.buf, tr_off)
    o = tr_off + 8
    for _ in range(n_live):
        tag = sess.buf[o]
        o += 1
        if not tag:
            live.append(None)
            continue
        lf, o = w.struct_fields('LiveTrigger', o)
        lm = {n: (x, y, z) for n, x, y, z in lf}
        tf_, _te = w.struct_fields('CdTimer', lm['timer'][0])
        tmm = {n: (x, y, z) for n, x, y, z in tf_}
        start, _ = w.read_at(tmm['start_frame'][2], tmm['start_frame'][0])
        dur, _ = w.read_at(tmm['duration'][2], tmm['duration'][0])
        comp, _ = w.read_at(Type('leaf', 'u32'), lm['completed'][0])
        en, _ = w.read_at(Type('leaf', 'bool'), lm['enabled'][0])
        live.append({'timer': (start, dur), 'completed': comp, 'enabled': en,
                     'enabled_off': lm['enabled'][0]})

    out = []
    for i, d in enumerate(defs):
        st = live[i] if i < len(live) else None
        out.append({'index': i, 'id': d['id'], 'owner': d['owner'],
                    'enabled': d['enabled'] and (st['enabled'] if st else True),
                    'def_enabled': d['enabled'], 'enabled_off': d['enabled_off'],
                    'live_enabled_off': st['enabled_off'] if st else None,
                    'events': d['events'], 'actions': d['actions'],
                    'timer': st['timer'] if st else None,
                    'completed': st['completed'] if st else 0,
                    'live': st is not None})
    return out
