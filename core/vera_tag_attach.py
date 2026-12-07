# -*- coding: utf-8 -*-
"""标签挂接（`sim.trigger_runtime.attachments`）：对象 / 小队 → 标签。

表形状：`map<TagAttachment, u64>`
  · 键 `TagAttachment` = 枚举 `Object(u64) | Team(u64)`；
  · 值 = 标签下标（对应 `trigger_runtime.tag_types` 里的定义序号）。

★注意：`cell_tags: map<NativeCellIdentity, u64>` 我也能读，但它的键是**打包索引**
  （不是直接的 (x,y)），解码规则还没定死 —— 所以本模块只做"对象/小队"这一半，
  单元格标记先按"共 N 条"呈现，不做编辑。
"""

import struct


def _rt(sess):
    off, _e, _t = sess.walker.resolve(['sim', 'trigger_runtime'])
    f, _e2 = sess.walker.struct_fields('TriggerRuntime', off)
    return {n: (a, b, t) for n, a, b, t in f}


def _rows(sess, name):
    """→ [(键起, 键止, 值起, 值止)]，顺序 = 文件顺序。"""
    a, _b, t = _rt(sess)[name]
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    o = a + 8
    w = sess.walker
    out = []
    for _ in range(n):
        k0 = o
        o = w._value(t.a, o, 1)
        v0 = o
        o = w._value(t.b, o, 1)
        out.append((k0, o, v0))
    return out


def attachments(sess):
    """→ [{'kind': 'object'|'team', 'id': u64, 'tag': 下标, 'tag_id': '0100000X'}]。"""
    import vera_trigger
    ids = [t[1] for t in vera_trigger.trigger_ids(sess)]
    tag_ids = [t[1] for t in vera_trigger.tag_ids(sess)]
    out = []
    for k0, kend, v0 in _rows(sess, 'attachments'):
        variant = struct.unpack_from('<I', sess.buf, k0)[0]
        ident = struct.unpack_from('<Q', sess.buf, k0 + 4)[0]
        tag = struct.unpack_from('<Q', sess.buf, v0)[0]
        out.append({
            'kind': 'object' if variant == 0 else ('team' if variant == 1 else '?%d' % variant),
            'id': ident,
            'tag': tag,
            'tag_id': tag_ids[tag] if tag < len(tag_ids) else '#%d' % tag,
        })
    return out


def cell_tag_count(sess):
    a, _b, _t = _rt(sess)['cell_tags']
    return struct.unpack_from('<Q', sess.buf, a)[0]


def detach(sess, row):
    """解除一条挂接（整条删掉，计数减一）。"""
    import vera_occupancy as oc
    a, _b, t = _rt(sess)['attachments']
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    for k0, kend, _v0 in _rows(sess, 'attachments'):
        variant = struct.unpack_from('<I', sess.buf, k0)[0]
        ident = struct.unpack_from('<Q', sess.buf, k0 + 4)[0]
        if variant == (0 if row['kind'] == 'object' else 1) and ident == row['id']:
            oc.apply_batch(sess, [(a, k0, kend - k0, b'', 0)],
                           [(a, struct.pack('<Q', n - 1))])
            return True
    return False
