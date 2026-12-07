# -*- coding: utf-8 -*-
"""VERA20K 作战小队（`sim.team_script_vm`）只读视图。

数据结构（引擎 `TeamScriptVm`）：

| 表 | 内容 |
|---|---|
| `team_types: map<InternedId, TeamTypeDefinition>` | 小队类型：脚本 / 特遣 / 优先级 / 基防 / 自杀式 / 进攻性 |
| `team_type_ini: map<InternedId, TeamTypeIniMetadata>` | 地图 INI 那半：所属 / 老兵等级 / 出生路径点 / 运输入口 / Max |
| `task_forces: map<InternedId, TeamTaskForceDefinition>` | 特遣队：成员（类别 + 类型）与数量 |
| `scripts: map<InternedId, TeamScriptDefinition>` | 动作脚本：`(action_id, argument)` 序列 |
| `teams: map<u64, TeamScriptState>` | 运行中的小队实例（读档时通常为空） |
| `ai_triggers: map<InternedId, TeamAiTriggerDefinition>` | AI 触发（谁在什么条件下造哪支小队） |

★名称都是 `InternedId`，要用 `sim.interner` 解成字符串。
"""

import struct


def _vm_fields(sess):
    off, _e, _t = sess.walker.resolve(['sim', 'team_script_vm'])
    f, _e2 = sess.walker.struct_fields('TeamScriptVm', off)
    return {n: (a, b, t) for n, a, b, t in f}


def _name(sess, iid):
    """InternedId → 字符串（解不出来就返回 '#id'）。"""
    try:
        return sess.walker.read_str(['sim', 'interner', iid])
    except Exception:                                   # noqa: BLE001
        return '#%s' % iid


def _iter_map(sess, name):
    """→ [(key, 值起, 值止, 值类型)]，按文件顺序。"""
    a, _b, t = _vm_fields(sess)[name]
    n = struct.unpack_from('<Q', sess.buf, a)[0]
    o = a + 8
    out = []
    w = sess.walker
    for _ in range(n):
        key, o = w.read_at(t.a, o)
        start = o
        o = w._value(t.b, start, 1)
        out.append((key, start, o, t.b))
    return out


def team_types(sess):
    """→ [{id, name, script, task_force, priority, base_defense, suicide,
           house, waypoint, max_teams, veteran}]（按文件顺序）。

    `team_types` 与 `team_type_ini` 是**两张同键的表**：前者是脚本侧、后者是 INI 侧，
    这里按 id 合并成一行给人看。
    """
    ini = {}
    for key, start, _e, _t in _iter_map(sess, 'team_type_ini'):
        f, _e2 = sess.walker.struct_fields('TeamTypeIniMetadata', start)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        house = None
        ha, _hb, ht = m['house']
        if sess.buf[ha]:
            # `TeamTypeHouse` 是**枚举**：Country(CountryIdx) | PlayerAt(u8)
            tag = struct.unpack_from('<I', sess.buf, ha + 1)[0]
            if tag == 0:
                cidx = struct.unpack_from('<I', sess.buf, ha + 5)[0]
                house = '国家 #%d' % cidx
            elif tag == 1:
                slot = sess.buf[ha + 5]
                house = '玩家 %d' % slot
            else:
                house = '?%d' % tag
        ini[key] = {
            'house': house,
            'veteran': struct.unpack_from('<i', sess.buf, m['veteran_level'][0])[0],
            'waypoint': struct.unpack_from('<i', sess.buf, m['waypoint'][0])[0],
            'max_teams': struct.unpack_from('<i', sess.buf, m['max_teams'][0])[0],
        }
    out = []
    for key, start, _e, _t in _iter_map(sess, 'team_types'):
        f, _e2 = sess.walker.struct_fields('TeamTypeDefinition', start)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        sid = struct.unpack_from('<I', sess.buf, m['script_id'][0])[0]
        tid = struct.unpack_from('<I', sess.buf, m['task_force_id'][0])[0]
        row = {
            'id': key,
            'name': _name(sess, key),
            'script': _name(sess, sid),
            'script_id': sid,
            'task_force': _name(sess, tid),
            'task_force_id': tid,
            'priority': struct.unpack_from('<i', sess.buf, m['priority'][0])[0],
            'base_defense': bool(sess.buf[m['is_base_defense'][0]]),
            'suicide': bool(sess.buf[m['suicide'][0]]),
        }
        row.update(ini.get(key, {}))
        out.append(row)
    return out


def task_force(sess, tf_id):
    """→ [(类别, 类型名, 数量)]；找不到返回 None。"""
    for key, start, _e, _t in _iter_map(sess, 'task_forces'):
        if key != tf_id:
            continue
        f, _e2 = sess.walker.struct_fields('TeamTaskForceDefinition', start)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        a, n = m['entries'][0], struct.unpack_from('<Q', sess.buf, m['entries'][0])[0]
        o = a + 8
        out = []
        for _k in range(n):
            ef, eo = sess.walker.struct_fields('TeamTaskForceEntry', o)
            em = {x: (p, q, tt) for x, p, q, tt in ef}
            ident, eo2 = sess.walker.struct_fields(
                'TeamMemberTypeIdentity', em['member_type'][0])
            im = {x: (p, q, tt) for x, p, q, tt in ident}
            cat = struct.unpack_from('<I', sess.buf, im['category'][0])[0]
            tid = struct.unpack_from('<I', sess.buf, im['id'][0])[0]
            cnt = struct.unpack_from('<i', sess.buf, em['count'][0])[0]
            out.append((cat, _name(sess, tid), cnt))
            o = eo
        return out
    return None


def script_actions(sess, sc_id):
    """→ [(动作号, 参数)]；找不到返回 None。"""
    for key, start, _e, _t in _iter_map(sess, 'scripts'):
        if key != sc_id:
            continue
        f, _e2 = sess.walker.struct_fields('TeamScriptDefinition', start)
        m = {n: (a, b, tt) for n, a, b, tt in f}
        a, n = m['actions'][0], struct.unpack_from('<Q', sess.buf, m['actions'][0])[0]
        o = a + 8
        out = []
        for _k in range(n):
            af, o2 = sess.walker.struct_fields('TeamScriptAction', o)
            am = {x: (p, q, tt) for x, p, q, tt in af}
            aid = struct.unpack_from('<i', sess.buf, am['action_id'][0])[0]
            arg = struct.unpack_from('<i', sess.buf, am['argument'][0])[0]
            out.append((aid, arg))
            o = o2
        return out
    return None


def summary(sess):
    """→ (小队数, 特遣数, 脚本数) —— 给界面标题用。"""
    def _cnt(name):
        a, _b, _t = _vm_fields(sess)[name]
        return struct.unpack_from('<Q', sess.buf, a)[0]
    return _cnt('team_types'), _cnt('task_forces'), _cnt('scripts')
