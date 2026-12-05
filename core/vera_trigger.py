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

    path = _trigger_types_path()
    elems = _elements(sess, path)
    a, b = elems[src_idx][0], elems[src_idx][1]
    raw = bytes(sess.buf[a:b])
    w = sess.walker
    fields, _e = w.struct_fields('TriggerType', a)
    m = {n: (x, y, t) for n, x, y, t in fields}
    rel_a, rel_b = m['id'][0] - a, m['id'][1] - a
    new_raw = raw[:rel_a] + _str_blob(new_id) + raw[rel_b:]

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

    # ④ 挂接
    if tag_index is None:
        for k, _tid, _nm, main in _tag_rows(sess):
            got = _live_tag_triggers(sess, k)
            if main == src_idx or (got and src_idx in got):
                tag_index = k
                break
    if tag_index is not None:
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
