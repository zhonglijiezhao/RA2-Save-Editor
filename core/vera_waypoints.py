# -*- coding: utf-8 -*-
"""VERA20K 路径点表（`ScenarioSession.waypoints: map<u32,(i16,i16)>`）。

★★存档自足：路径点**就存在存档里**（不是地图里）。
   把 `.map` 移走，巡逻小队照样按路径点走 —— 因为引擎读的是这张表。
   实测：SOV01UMD 562 条、ALL01UMD 8 条（另有 `mp_start_waypoints` 8 条，
   是多人开局点，跟 `[Map]` 里的 Start 点对应）。

★两套用途：
   · 触发动作的 `ActionEntry.waypoint_index`（+ `params[6]` 的字母）**指向**这里的编号；
   · 小队 AI 的 `TeamTypeIniMetadata.waypoint` 也指向这里。
   所以改坐标之后，用它的动作/小队自动跟着变 —— 不需要再改别处。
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


def _session_map_off(sess, name):
    """→ (计数偏移, 元素数, 元素类型)。`session` 里的 map 字段。"""
    off, _e, _t = sess.walker.resolve(['sim', 'session'])
    f, _e2 = sess.walker.struct_fields('ScenarioSession', off)
    m = {n: (a, b, t) for n, a, b, t in f}
    if name not in m:
        raise ValueError('ScenarioSession 没有 %s' % name)
    a, _b, t = m[name]
    return a, struct.unpack_from('<Q', sess.buf, a)[0], t


def waypoints(sess, start=False):
    """→ {编号: (x, y)}。`start=True` 读 `mp_start_waypoints`（多人开局点）。"""
    name = 'mp_start_waypoints' if start else 'waypoints'
    a, n, t = _session_map_off(sess, name)
    o = a + 8
    out = {}
    for _ in range(n):
        wid = struct.unpack_from('<I', sess.buf, o)[0]
        out[wid] = struct.unpack_from('<hh', sess.buf, o + 4) if not start else \
            struct.unpack_from('<HH', sess.buf, o + 4)
        o += 8
    return out


def _entry_off(sess, wid, start=False):
    """→ (计数偏移, 该条目偏移) 或 (计数偏移, None)。"""
    name = 'mp_start_waypoints' if start else 'waypoints'
    a, n, _t = _session_map_off(sess, name)
    o = a + 8
    for _ in range(n):
        if struct.unpack_from('<I', sess.buf, o)[0] == wid:
            return a, o
        o += 8
    return a, None


def set_waypoint(sess, wid, x, y, start=False):
    """改一条路径点的坐标（原位 4 字节，长度不变）。"""
    a, off = _entry_off(sess, wid, start)
    if off is None:
        raise ValueError('没有编号 %d 的路径点' % wid)
    buf = bytearray(sess.buf)
    struct.pack_into('<hh' if not start else '<HH', buf, off + 4, x, y)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return wid


def add_waypoint(sess, x, y, wid=None):
    """新增一条路径点（编号默认取"最大 + 1"）。"""
    a, n, _t = _session_map_off(sess, 'waypoints')
    used = set(waypoints(sess))
    if wid is None:
        wid = (max(used) + 1) if used else 0
    if wid in used:
        raise ValueError('编号 %d 已被占用' % wid)
    body = struct.pack('<Ihh', wid, x, y)
    buf = bytearray(sess.buf)
    end = a + 8 + 8 * n
    buf[end:end] = body
    struct.pack_into('<Q', buf, a, n + 1)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return wid


def remove_waypoint(sess, wid, start=False):
    """删一条路径点。★先确认没有动作/小队还在用它（本函数不替你检查）。"""
    a, off = _entry_off(sess, wid, start)
    if off is None:
        raise ValueError('没有编号 %d 的路径点' % wid)
    name = 'mp_start_waypoints' if start else 'waypoints'
    _a, n, _t = _session_map_off(sess, name)
    buf = bytearray(sess.buf)
    del buf[off:off + 8]
    struct.pack_into('<Q', buf, a, n - 1)
    sess.buf = bytes(buf)
    sess.walker = vera_walk.Walker(sess.schema, sess.buf)
    return wid


def users_of(sess, wid):
    """→ 谁在用这条路径点：[(种类, 说明)]。删之前拿它做提示用。"""
    import vera_read
    import vera_trigger
    out = []
    try:
        for i, t in enumerate(vera_read.triggers(sess)):
            for j, a in enumerate(t['actions']):
                if a.get('waypoint') == wid:
                    out.append(('动作', '%s 的动作 #%d（%s）' % (t['id'], j, a['name'])))
    except Exception:                                   # noqa: BLE001
        _swallow()
    try:
        sc = vera_trigger.scan(sess)
        for tid, name, wp in _team_waypoints(sess):
            if wp == wid:
                out.append(('小队', '%s（%s）' % (tid, name)))
    except Exception:                                   # noqa: BLE001
        _swallow()
    return out


def _team_waypoints(sess):
    """→ [(小队ID, 名字, 路径点)]，来自 `TeamScriptVm.team_type_ini`。"""
    import struct as _st
    off, _e, _t = sess.walker.resolve(['sim', 'team_script_vm'])
    f, _e2 = sess.walker.struct_fields('TeamScriptVm', off)
    m = {n: (a, b, t) for n, a, b, t in f}
    a, _b, t = m['team_type_ini']
    n = _st.unpack_from('<Q', sess.buf, a)[0]
    o = a + 8
    out = []
    for _ in range(n):
        key = _st.unpack_from('<I', sess.buf, o)[0]
        start = o + 8
        fields, _e3 = sess.walker.struct_fields('TeamTypeIniMetadata', start)
        mm = {x: (p, q, tt) for x, p, q, tt in fields}
        wp = _st.unpack_from('<i', sess.buf, mm['waypoint'][0])[0]
        out.append((key, '', wp))
        o = sess.walker._value(t.b, start, 1)
    return out
