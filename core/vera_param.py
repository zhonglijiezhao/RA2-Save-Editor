# -*- coding: utf-8 -*-
"""VERA20K 触发器参数的「人话层」：ptype 名字、控件类型、候选列表、路径点字母。

★★ 为什么需要这一层
    存档里的事件/动作参数是**已经解析好的字符串**（`RuntimeEvent.value` /
    `ActionEntry.params: seq<str>`），没有 ptype 字段。ptype 只存在于地编 UI
    （`FAData.ini [ParamTypes]`），但**翻人话、给下拉候选**必须靠它。
    ⇒ 本模块就是那张表的 Python 版 + 候选来源分派。

★★ 参数槽的布局（2026-12-05 在 SOV01UMD 253 条触发 / 685 个动作上实测）
    动作 `params` 恒为 **7 槽**，和原生 `TActionClass::Read` 的 chunk 对齐：

        [0] ParamType 字段   —— 该行为自带的前置值（多为 0；触发型是 2、文本型是 4…）
        [1] Param3 字段      —— ★**主参数**，`ptype` 描述的就是这一槽
        [2..5] 四个 dword    —— 原生写 +0x34..+0x40（如 40 调整视野大小 用满这四槽）
        [6] 路径点字母       —— A=0 / AB=27 / KM=298（双射 26 进制）

    证据：`src/sim/trigger_runtime/actions.rs::ACTION_CHANGE_VISIBLE_MAP_AREA`
    的注释「ActionEntry.params is chunk[1..], so these are exactly indices 2..5」；
    以及全档 685/685 满足 `params[6] == waypoint_letter(waypoint_index)`。
    ⇒ 改路径点时**必须**同时改 `params[6]`，否则两个副本互相打架（不报错，但引擎读哪个不好说）。

★★ ptype 表来源（一手，别再靠猜）
    地编 `FAData.ini` 的 `[ParamTypes]`（GBK，本机
    `Desktop/WorkBuddy/红警MOD制作素材工具与教程/mod/Resource/map/FAData.ini`；
    新版 FinalAlert2SP 1.4.0.1 那份多了 50..64 的 Phobos 扩展）。
    知识库对照页：`RA2-Wiki/wiki/concepts/c14-触发系统运行机制.md` §ParamTypes。
    ⚠ 知识库那一页写「ptype 2 的 0 恒为玩家自己」是**旧结论**，已被 2026-11-09 实测推翻：
      ptype 2 = 地图 `[Countries]` 的**国家序号**（0 美 / 1 韩 / 2 法 / 3 德 / 4 英 /
      5 利比亚 / 6 伊拉克 / 7 古巴 / **8 苏俄** / 9 尤里 / 10 GDI / 11 Nod / 12 中立 / 13 特殊）。
"""

import struct

import fa2_tables

# ---------------------------------------------------------------------------
# [ParamTypes] 原表（FAData.ini，按 2026-12-05 那份 GBK 原文抄；括号里是补充说明）
# ---------------------------------------------------------------------------
PTYPE_NAMES = {
    0: '未使用', 1: '未知', 2: '所属方', 3: '局部变量', 4: '时间', 5: '资金', 6: '数值',
    7: '小队类型', 8: '建筑物', 9: '飞行器', 10: '步兵', 11: '单位', 12: '影片',
    13: '文本', 14: '触发', 15: '布尔', 16: '音效', 17: '背景音乐', 18: 'EVA语音',
    19: '步骤', 20: '超级武器', 21: '左', 22: '上', 23: '宽', 24: '高', 25: '动画',
    26: '粒子', 27: '持续时间', 28: '卷动速度', 29: 'VXL动画', 30: '路径点',
    31: '奖励箱类型', 32: '对话气泡', 33: '字符串', 34: '行为', 35: '全局变量',
    36: '超级武器(索引)', 37: '播放建造动画', 38: '标签', 39: '科技类型',
    40: '建造栏页面', 41: '武器', 42: '光照行为', 43: '雷达事件', 44: '阵雨',
    45: '小数', 46: '科技类型', 47: '建筑物(索引)', 48: '数值', 49: '路径点',
    50: 'EVA类型', 51: '编队', 52: '局部变量A', 53: '局部变量B', 54: '全局变量A',
    55: '全局变量B', 56: '变量', 57: '运算类型', 58: '是否为全局变量', 59: '最小值',
    60: '最大值', 61: '变量A', 62: '变量B', 63: '变量A是否为全局变量',
    64: '变量B是否为全局变量', 66: '变量间计算',
    208: '兰博玩占位(未使用)', 211: '兰博玩占位(未使用)',
}

# 控件类型：none / int / float / country / team / trigger / tag / waypoint /
#           crate / type:<Category> / game:<表名> / free
PTYPE_INPUT = {
    0: 'none',
    2: 'country',
    3: 'int', 52: 'int', 53: 'int',            # 局部变量索引
    35: 'int', 54: 'int', 55: 'int',           # 全局变量索引
    6: 'int', 48: 'int', 4: 'int', 5: 'int', 19: 'int', 27: 'int', 28: 'int',
    59: 'int', 60: 'int', 51: 'int',
    45: 'float', 46: 'int',
    7: 'team',
    8: 'type:Structure', 47: 'type:Structure',
    9: 'type:Aircraft', 10: 'type:Infantry', 11: 'type:Unit', 39: 'type:any',
    12: 'game:Movies', 16: 'game:SoundList', 17: 'game:Themes', 18: 'game:DialogList',
    25: 'game:Animations', 26: 'game:ParticleSystems', 41: 'game:WeaponTypes',
    13: 'text',
    14: 'trigger', 30: 'waypoint', 49: 'waypoint', 38: 'tag',
    31: 'crate', 43: 'free', 50: 'free', 20: 'free', 36: 'free', 40: 'free',
    42: 'free', 44: 'free', 15: 'int', 56: 'free', 57: 'free', 58: 'int',
    61: 'free', 62: 'free', 63: 'int', 64: 'int', 66: 'free',
}

# 国家序号（地图 `[Countries]` 顺序；2026-11-09 定案，见项目 memory）
COUNTRIES = ('美国', '韩国', '法国', '德国', '英国', '利比亚', '伊拉克', '古巴',
             '苏俄', '尤里', 'GDI', 'Nod', '中立', '特殊')


def ptype_name(p):
    return PTYPE_NAMES.get(int(p), '类型%d' % int(p))


def readable(text):
    """把引擎那边的"乱码"名字翻回中文。

    ★地图/规则里的中文是 GBK，引擎按 Latin-1 逐字节读进来（和 artmd 哈希那次
      发现的 "Latin-1 widen" 是同一个现象）⇒ 存档里的字符串是
      `GBK 字节 → latin-1 字符 → UTF-8`。反着走一遍就能看懂。
      反不过来（本来就是 ASCII/真 UTF-8）就原样返回。
    """
    if not text:
        return text
    try:
        raw = text.encode('latin-1')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    for enc in ('gbk', 'gb18030'):
        try:
            out = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        if out != text:
            return out
    return text


def ptype_input(p):
    return PTYPE_INPUT.get(int(p), 'free')


# ---------------------------------------------------------------------------
# 路径点字母（双射 26 进制，A=0）；存档侧 `params[6]` 就是它
# ---------------------------------------------------------------------------
def waypoint_letter(n):
    """0→'A'、25→'Z'、26→'AA'、27→'AB'、298→'KM'。None → ''。"""
    if n is None:
        return ''
    n = int(n) + 1
    out = ''
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def letter_waypoint(s):
    """'A'→0、'AB'→27、'KM'→298。空串/非字母 → None。"""
    t = (s or '').strip().upper()
    if not t or not t.isalpha():
        return None
    n = 0
    for ch in t:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def norm_waypoint(value, letter):
    """把「数字」和「字母」两个副本对齐：谁有值用谁，都没有就 None。

    返回 (数字 or None, 字母 or '')。
    """
    if value is None and letter:
        value = letter_waypoint(letter)
    if value is None:
        return None, ''
    value = int(value)
    if letter and letter_waypoint(letter) == value:
        return value, letter.strip().upper()
    return value, waypoint_letter(value)


# ---------------------------------------------------------------------------
# 候选来源（一次性建索引，别在 85MB 档上反复走查）
# ---------------------------------------------------------------------------
def _u64(buf, off):
    return struct.unpack_from('<Q', buf, off)[0]


def _seq_strs(sess, path):
    w = sess.walker
    off, _end, t = w.resolve(path)
    cnt = _u64(sess.buf, off)
    o = off + 8
    out = []
    for _ in range(cnt):
        s, o = w.read_at(t.a, o)
        out.append(s)
    return out


def _waypoints(sess):
    """`sim.session.waypoints: map<u32,(i16,i16)>` → [(号, (x,y))]。"""
    w = sess.walker
    off, _end, t = w.resolve(['sim', 'session', 'waypoints'])
    if t.kind != 'map':
        return []
    cnt = _u64(sess.buf, off)
    o = off + 8
    out = []
    for _ in range(cnt):
        num, o = w.read_at(t.a, o)
        st = o
        o = w._value(t.b, o, 1)
        try:
            xy = struct.unpack_from('<hh', sess.buf, st)
        except Exception:                                  # noqa: BLE001
            xy = None
        out.append((num, xy))
    return out


class Index(object):
    """候选索引 —— **按需加载**。

    ★85MB 档上"小队/触发/标签"共一趟 scan 约 4 秒、对象类型一趟约 5 秒，
      所以只在真的要编那一类参数时才去读（打开对话框时按 ptype 拉一次就缓存住）。
    """

    PARTS = ('houses', 'teams', 'triggers', 'tags', 'waypoints', 'types')

    def __init__(self, sess):
        self.sess = sess
        self.data = {'countries': [(i, COUNTRIES[i] if i < len(COUNTRIES) else '国家%d' % i)
                                   for i in range(len(COUNTRIES))]}
        self.notes = []
        self._sc = None
        self._types = None

    # ---- 各分片 ----
    def invalidate(self):
        """改动结构（增删触发/标签）后把缓存清掉 —— 下标都变了。"""
        self._sc = None
        self.data.pop('triggers', None)
        self.data.pop('tags', None)
        self.data.pop('teams', None)

    def _scan(self):
        if self._sc is None:
            import vera_trigger
            self._sc = vera_trigger.scan(self.sess)
        return self._sc

    def get(self, part):
        if part in self.data:
            return self.data[part]
        val = []
        try:
            if part == 'houses':
                import vera_edit
                val = [readable(h['name']) for h in vera_edit.houses(self.sess)]
            elif part == 'teams':
                val = list(self._scan()['teams'])
            elif part == 'triggers':
                val = [t['id'] for t in self._scan()['triggers']]
            elif part == 'tags':
                val = ['%s %s' % (t['id'], readable(t['name']))
                       for t in self._scan()['tag_types']]
            elif part == 'waypoints':
                val = [n for n, _xy in _waypoints(self.sess)]
            elif part == 'types':
                import vera_read
                objs, _by = vera_read.objects(self.sess)
                seen = {}
                for o in objs:
                    seen.setdefault(o['cat'], set()).add(o['type'])
                val = {k: sorted(v) for k, v in seen.items()}
        except Exception as e:                             # noqa: BLE001
            self.notes.append('%s 读不到：%s' % (part, e))
        self.data[part] = val
        return val

    # ---- 对外 ----
    def candidates(self, ptype):
        """→ (候选列表 or None, 说明文字)。"""
        how = ptype_input(ptype)
        if how == 'none':
            return [], '这个类型没有参数（不用填）'
        if how == 'country':
            return (['%d %s' % (i, n) for i, n in self.data['countries']],
                    '填**国家序号**（地图 [Countries] 顺序）：0 美 / 8 苏俄 / 12 中立…')
        if how == 'int':
            return None, '填整数'
        if how == 'float':
            return None, '填小数'
        if how == 'team':
            v = self.get('teams')
            return (v or None, '填**作战小队 ID**（本档 %d 支）' % len(v)
                    if v else '本档没有作战小队')
        if how == 'trigger':
            v = self.get('triggers')
            return (v or None, '填**触发 ID**（本档 %d 条）' % len(v))
        if how == 'tag':
            v = self.get('tags')
            return (v or None, '填**标签**（`ID 名字`；本档 %d 个）' % len(v))
        if how == 'waypoint':
            v = self.get('waypoints')
            if v:
                return ([str(n) for n in v],
                        '填**路径点号**（本档 %d 个，0=A）' % len(v))
            return None, '填**路径点号**（本档路径点表是空的，0=A）'
        if how == 'crate':
            return (['%d %s' % (i, fa2_tables.crate_name(i)) for i in range(0, 28)],
                    '奖励箱类型（地编那个 0-大量金钱 … 17-一片矿 的下拉）')
        if how.startswith('type:'):
            cat = how.split(':', 1)[1]
            types = self.get('types') or {}
            if cat == 'any':
                names = sorted({n for v in types.values() for n in v})
                return (names or None, '填**类型名**（本档出现过的全部单位/建筑/步兵/飞机）')
            names = types.get(cat) or []
            return (names or None, '填**类型名**（本档 %s 有 %d 种）' % (cat, len(names)))
        if how.startswith('game:'):
            return None, ('填表里的名字（`%s`）—— 需要游戏目录才能给下拉，本版先手填'
                          % how.split(':', 1)[1])
        if how == 'text':
            return None, '填**文本标签**（ra2md.csf 里的 key，如 `loadbrief:sov02md`）'
        return None, ''


def build_index(sess):
    """→ 全部候选都读好的 dict（CLI/自检用；界面请用 `Index` 按需加载）。"""
    ix = Index(sess)
    for part in ('houses', 'teams', 'triggers', 'tags', 'waypoints', 'types'):
        ix.get(part)
    out = dict(ix.data)
    out['notes'] = list(ix.notes)
    return out


# ---------------------------------------------------------------------------
# 说明文字（事件/动作名称 + ptype + 地编备注）
# ---------------------------------------------------------------------------
def event_help(kind):
    pt = fa2_tables.event_ptype(kind)
    lines = ['%s（事件 %d）' % (fa2_tables.event_name(kind), kind),
             '参数类型：%s（ptype %d）' % (ptype_name(pt), pt)]
    note = fa2_tables.event_note(kind)
    if note:
        lines.append(note)
    return '\n'.join(lines)


def action_help(kind):
    pt = fa2_tables.action_ptype(kind)
    lines = ['%s（行为 %d）' % (fa2_tables.action_name(kind), kind),
             '主参数类型：%s（ptype %d）' % (ptype_name(pt), pt)]
    note = fa2_tables.action_note(kind)
    if note:
        lines.append(note)
    return '\n'.join(lines)


def action_slots(kind, params, waypoint):
    """把一条动作的 7 槽拆成好读的几段 → dict。

    返回 {pre, main, extra[4], way, letter, len}
    """
    ps = list(params or [])
    letter = ps[6] if len(ps) > 6 else ''
    main = ps[1] if len(ps) > 1 else ''
    pre = ps[0] if ps else ''
    extra = (ps[2:6] + [''] * 4)[:4] if len(ps) > 2 else ['', '', '', '']
    value, letter = norm_waypoint(waypoint, letter)
    return {'pre': pre, 'main': main, 'extra': list(extra),
            'way': value, 'letter': letter, 'len': len(ps)}


def join_slots(pre, main, extra, way):
    """反过去拼成 7 槽（引擎/地编看到的形状）。"""
    _v, letter = norm_waypoint(way, '')
    ex = (list(extra) + ['0'] * 4)[:4]
    return [str(pre if pre != '' else '0'),
            str(main if main != '' else '0')] + \
           [str(x if x != '' else '0') for x in ex] + [letter or 'A']
