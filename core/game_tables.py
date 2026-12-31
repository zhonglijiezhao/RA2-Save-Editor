# -*- coding: utf-8 -*-
"""游戏侧列表表 —— 触发行为里那些"编号 → 名字"的下拉数据。

为什么要它：触发行为有一批参数存的是**列表序号**，不是名字 ——
  19/98/99 播放音效(p16)、20 播放音乐(p17)、21 播放语音(p18)、41 播放动画在(p25)、
  88 播放粒子动画在(p26)、10/117 播放影片(p12)、11/103 文本(p13)。
地编的做法就是按 ptype 去对应的表里枚举候选、把**序号**存进存档。

★★2026-11-04 玩家定案（本条是硬要求）：
  「解密这个还是要存档编辑器内置这个功能的，发布后不能要求玩家把规则文件解出来
    才能用这个软件，地编也是同样的做法。」
  「游戏读取规则是散文件优先，MIX 文件后面数字大的优先。」

  ⇒ 取文件的活全部交给 `mix_vfs`（散文件 > MIX 数字大优先 > 套娃，RSA+Blowfish
     纯标准库解密，零外部工具、零手动解包）。本模块只负责"把字节解析成表"。

数据来自哪儿（地编 `FAData.ini` 的 `[Filenames]` 段就是这么规定的）：
    ptype 12 影片    → art(md).ini      `[Movies]`
    ptype 13 文本    → ra2md.csf        （CSF 标签表）
    ptype 16 音效    → sound(md).ini    `[SoundList]`
    ptype 17 音乐    → theme(md).ini    `[Themes]`
    ptype 18 语音    → eva(md).ini      `[DialogList]`
    ptype 25 动画    → rules(md).ini    `[Animations]`
    ptype 26 粒子    → rules(md).ini    `[ParticleSystems]`
    ptype 41 武器/弹头 → rules(md).ini   `[WeaponTypes]` 优先、缺则 `[Warheads]`
                        （行为 42「武器（弹头）爆炸在...」用；地编 ActionsRA2 第 42 条原文
                         就是这么规定的 —— 玩家 2026-11-05 指出这一栏也没接上）

用法：
    from game_tables import lists_for_dir, label_of, choices_of
    tb = lists_for_dir(r'E:\\YURI')          # 给存档目录/游戏目录都行
    tb['animations'].get(256)                # → 'CAMSC09' 或 None
    label_of(tb['sounds'], 12)               # → '12 CivAllDie'
"""
import os
import re

try:
    import mix_vfs
except Exception:                        # pragma: no cover
    mix_vfs = None

_CACHE = {}          # 目录 → (指纹, data)


# ---------------- 文本与 INI 解析 ----------------

def _decode_bytes(raw):
    for enc in ('utf-8-sig', 'utf-8', 'gbk', 'latin-1'):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode('latin-1', 'replace')


def _read_text(path):
    try:
        with open(path, 'rb') as f:
            return _decode_bytes(f.read())
    except Exception:
        return ''


# 值以 ';' 开头的条目 = 被注释掉了（`2=;Grinder`）：编号仍在、但引擎不认。
_COMMENT_VAL = ';'

# 合法名字长什么样（纯 ASCII 标识符）。用来区分"值是名字"和"值是中文说明"。
_NAME_TOKEN = re.compile(r'^[A-Za-z0-9_.\-]{1,40}$')


def _parse_num_map(text, section):
    """解析 `[section]` 里 `编号=值` 的行 → {int: str}。

    · 行首 `;` 的整行注释跳过
    · 值里 `;` 之后当注释切掉（引号内的不算）
    · 切完为空但原文有内容（`2=;Grinder`）⇒ 记成 `';Grinder'`：
      编号占位、但标记为「不可用」（`choices_of` 会跳过它）
    · ★★`+=名字`（Ares / Phobos 的**追加注册**语法）：按**出现顺序**接在当前最大编号之后。
      本机 `桌面/RA/rulesmd.ini` 里 [Animations] 有 **650 条**、[ParticleSystems] 3 条
      是这么注册的 —— 以前一条都读不到（正则只认 `^数字=`），下拉里少一大半。
    """
    if not text:
        return {}
    m = re.search(r'^\s*\[' + re.escape(section) + r'\]\s*$', text, re.M | re.I)
    if not m:
        return {}
    rest = text[m.end():]
    nxt = re.search(r'^\s*\[', rest, re.M)
    body = rest[:nxt.start()] if nxt else rest
    out = {}
    adds = []
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith(';'):
            continue
        if s.startswith('+='):
            val = _cut_comment(s[2:]).strip()
            if val:
                adds.append(val)
            continue
        mm = re.match(r'^(\d+)\s*=\s*(.*)$', s)
        if not mm:
            # ★键不是数字的条目：`MYANIM=说明文字`（键是名字）、`ANY=REALNAME`（值是名字）。
            #   玩家 2026-11-05：「[VehicleTypes] 里 `SCHP1=SCHP1在扩展平台中` 这种写法也是允许的」
            m2 = re.match(r'^([^=]+?)\s*=\s*(.*)$', s)
            if not m2:
                continue
            key = m2.group(1).strip()
            val = _cut_comment(m2.group(2)).strip()
            v0 = val.split(',')[0].split(':')[0].strip()
            if v0 and _NAME_TOKEN.match(v0):
                adds.append(v0)                    # 值是合法名字 ⇒ 标准语义
            elif _NAME_TOKEN.match(key):
                adds.append(key)                   # 值是说明文字 ⇒ 用键
            continue
        n = int(mm.group(1))
        raw = mm.group(2)
        val = _cut_comment(raw).strip()
        if not val:
            stripped = raw.strip()
            if stripped.startswith(';'):        # `2=;Grinder` = 注释掉的条目
                out[n] = stripped
            else:
                out[n] = ''
        else:
            out[n] = val
    if adds:
        # ★编号 = 当前最大 + 1，依次递增。
        #   实测这类 mod 的编号是连续的（桌面 RA：[Animations] 713 项、max=712），
        #   max+1 与引擎"追加到列表末尾"的结果一致。
        cur = (max(out) + 1) if out else 0
        for val in adds:
            while cur in out:
                cur += 1
            out[cur] = val
            cur += 1
    return out


def _cut_comment(v):
    """去掉值里的 `;` 注释（引号内的不切）。"""
    q = False
    buf = []
    for ch in v:
        if ch == '"':
            q = not q
        if ch == ';' and not q:
            break
        buf.append(ch)
    return ''.join(buf).strip().strip('"').strip()


def _is_disabled(val):
    return isinstance(val, str) and val.startswith(_COMMENT_VAL)


# ---------------- 取游戏文件 ----------------

FILES = ('rulesmd.ini', 'artmd.ini', 'soundmd.ini', 'evamd.ini', 'thememd.ini', 'ra2md.csf')


def _pick_dir(base_dir):
    """把"存档目录 / 游戏目录"归一成一个真的游戏目录（本目录 → 上一级）。"""
    if not base_dir or not os.path.isdir(base_dir):
        return None
    cur = os.path.abspath(base_dir)
    for _ in range(3):
        if _looks_game_dir(cur):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _looks_game_dir(d):
    """"像游戏目录" = 有 exe / 有归档 / 有散装 ini，三者之一。"""
    try:
        names = [n.lower() for n in os.listdir(d)]
    except Exception:
        return False
    if any(n in ('gamemd.exe', 'ra2md.exe', 'ra2.exe', 'yuri.exe') for n in names):
        return True
    if any(n.endswith(('.mix', '.mmx')) for n in names):
        return True
    return any(n in ('rulesmd.ini', 'rules.ini') for n in names)


def _fingerprint(v):
    """目录指纹：归档签名 + 6 个散装文件的 mtime（任何一个变就重新解析）。"""
    parts = []
    try:
        parts.append(v.signature())
    except Exception:
        parts.append('?')
    for n in FILES:
        p = mix_vfs._loose_file(v.dir, n) if mix_vfs else None
        try:
            parts.append('%s:%s' % (n, os.path.getmtime(p) if p else '-'))
        except Exception:
            parts.append('%s:?' % n)
    return '|'.join(parts)


# ---------------- 主入口 ----------------

def load_tables(game_dir):
    """解析一个游戏目录 → 表 dict；认不出任何东西返回 None。

    返回的 dict 里除各张表，还有：
        'dir'     游戏目录
        'source'  {文件名: '散文件' / 'expandmd99.mix' / 'ra2md.mix → 内嵌'}
    """
    if not mix_vfs:
        return None
    d = _pick_dir(game_dir)
    if not d:
        return None
    v = mix_vfs.game_vfs(d)
    fp = _fingerprint(v)
    key = os.path.normcase(d)
    hit = _CACHE.get(key)
    if hit and hit[0] == fp:
        return hit[1]

    texts, src = {}, {}
    for n in FILES:
        b, s = v.read(n)
        if b:
            texts[n] = _decode_bytes(b)
            src[n] = s
    if not texts:
        _CACHE[key] = (fp, None)
        return None

    rules = texts.get('rulesmd.ini') or texts.get('rules.ini') or ''
    art = texts.get('artmd.ini') or ''
    data = {
        'dir': d,
        'source': src,
        'path': src.get('rulesmd.ini'),
        'animations': _parse_num_map(rules, 'Animations'),
        'voxel_anims': _parse_num_map(rules, 'VoxelAnims'),
        'particles': _parse_num_map(rules, 'Particles'),
        'particle_systems': _parse_num_map(rules, 'ParticleSystems'),
        'sounds': _parse_num_map(texts.get('soundmd.ini'), 'SoundList'),
        'eva': _parse_num_map(texts.get('evamd.ini'), 'DialogList'),
        'themes': _parse_num_map(texts.get('thememd.ini'), 'Themes'),
        'movies': _parse_num_map(art, 'Movies'),
        # ★2026-11-05（玩家：「42 武器（弹头）爆炸在... 的选项列表为空，
        #   这个选项应该读取 RULESMD 的 [Warheads] 注册表」）：
        #   地编原文（FAData.ini ActionsRA2 第 42 条）——
        #   「参数为 [WeaponTypes] 里的武器 ID（从 1 开始），**若无该注册表（或者注册表里
        #     没有所填 ID）则取 [Warheads] 里的弹头 ID**」
        #   ⇒ 两张表各自的，再合成一张"先行后弹"的表（见下方 merge）。
        'weapontypes': _parse_num_map(rules, 'WeaponTypes'),
        'warheads': _parse_num_map(rules, 'Warheads'),
        # ★2026-11-17：行为 106「设置科技等级」的**科技类型**是类型 ID 字符串
        #   （如 AEGIS / GAPILE），不是编号 —— 候选来自这四个注册表。
        #   玩家口径：「能建造建筑和能被生产的单位」。
        'buildingtypes': _parse_num_map(rules, 'BuildingTypes'),
        'vehicletypes': _parse_num_map(rules, 'VehicleTypes'),
        'infantrytypes': _parse_num_map(rules, 'InfantryTypes'),
        'aircrafttypes': _parse_num_map(rules, 'AircraftTypes'),
        # ★2026-12-31：ptype 20「超级武器」（行为 33/34/129/132/133/134）——
        #   源码 `house->SuperWeapon` 按 `SuperWeaponTypes` 顺序逐个 Add，而
        #   `SuperWeaponTypes` 按 rules `[SuperWeaponTypes]` **行出现顺序**（不看键名数字）
        #   `Find_Or_Make` 去重构建，下标（HeapID，0 起）就是参数值 ⇒ 用列表不用 dict。
        'superweapontypes': _parse_sw_list(rules),
    }
    data['weap_warhead'], data['weap_src'] = merge_weapon_warhead(
        data['weapontypes'], data['warheads'])
    # ★影片：地编 `FAData.ini` 里 `[MovieList] Start=66` —— 1..65 是原版过场，
    #   下拉里只列 66 之后的（玩家要改的一般是自己的片子）。表里保留全量。
    data['movies_from'] = 66
    # CSF（ptype 13 文本）：label 表 + 文本
    csf = _load_csf(v)
    data['csf_keys'] = csf['keys']
    data['csf_text'] = csf['text']
    data['csf'] = csf['index']
    try:
        data['sw_cn'] = _sw_name_map(rules, data['superweapontypes'], data['csf_text'])
    except Exception:
        data['sw_cn'] = {}
    # ★2026-11-17：科技类型下拉要显示中文名（地编："AEGIS-神盾巡洋舰"）。
    #   只算一次并挂进表里（跟着 _CACHE 走），别每次开下拉都扫 10MB 的 rules。
    try:
        data['type_cn'] = _type_name_map(
            rules, tech_type_choices(data, with_cn=False), data['csf_text'])
    except Exception:
        data['type_cn'] = {}
    _CACHE[key] = (fp, data)
    return data


def _load_csf(v):
    """从 VFS 取 ra2md.csf → {'keys':[标签...], 'text':{标签:文本}, 'index':{序号:标签}}。"""
    empty = {'keys': [], 'text': {}, 'index': {}}
    try:
        b, _src = v.read('ra2md.csf')
    except Exception:
        b = None
    if not b:
        return empty
    try:
        import csf as _csf
    except Exception:
        return empty
    try:
        raw = _csf.Csf(raw=b)
    except Exception:
        return empty
    keys = sorted(raw.keys)
    # 地编把 CSF 文本当下拉列表时按标签名字母序排（编号 = 序号）
    return {'keys': keys,
            'text': dict(raw.keys),
            'index': {i + 1: k for i, k in enumerate(keys)}}


def _parse_sw_list(text):
    """按**文件行出现顺序**解析 `[SuperWeaponTypes]`，去重返回名字列表（下标 = HeapID）。

    源码依据（ra2-decomp `rules.cpp:Do_SuperWeaponTypes` + `suprtype.cpp` 构造）：
      `ini.Entry_Count` / `Get_Entry(i)` 按条目出现顺序取，`Find_Or_Make` 已存在不重复建，
      构造函数里 `HeapID = SuperWeaponTypes.Count(); SuperWeaponTypes.Add(this)`。
    """
    if not text:
        return []
    m = re.search(r'^\s*\[SuperWeaponTypes\]\s*$', text, re.M | re.I)
    if not m:
        return []
    rest = text[m.end():]
    nxt = re.search(r'^\s*\[', rest, re.M)
    body = rest[:nxt.start()] if nxt else rest
    out, seen = [], set()
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith(';') or '=' not in s:
            continue
        val = _cut_comment(s.split('=', 1)[1]).strip()
        val = val.split(',')[0].split(':')[0].strip()
        if not val or not _NAME_TOKEN.match(val):
            continue
        u = val.upper()
        if u not in seen:
            seen.add(u)
            out.append(val)
    return out


def _sw_name_map(rules_text, ids, csf_text):
    """`{超武ID(大写): 中文名}` —— 从 rules `[ID]` 段的 `Name=` 查 CSF（键全小写）。"""
    out = {}
    if not rules_text:
        return out
    csf = {str(k).lower(): v for k, v in (csf_text or {}).items()}
    for sid in (ids or []):
        u = str(sid).upper()
        m = re.search(r'^\s*\[' + re.escape(sid) + r'\]\s*$', rules_text, re.M | re.I)
        if not m:
            continue
        rest = rules_text[m.end():]
        nxt = re.search(r'^\s*\[', rest, re.M)
        body = rest[:nxt.start()] if nxt else rest
        key = ''
        for line in body.splitlines():
            l = line.strip()
            if re.match(r'^(Name|UIName)\s*=', l, re.I):
                key = _cut_comment(l.split('=', 1)[1]).strip()
                break
        nm = csf.get(key.lower()) if key else ''
        if nm:
            out[u] = ' '.join(str(nm).split())
    return out


def superweapon_choices(tb, with_cn=True):
    """ptype 20/36 超武下拉候选 → `['0 - NukeSpecial - 核弹攻击', …]`（前缀数字 = 参数值）。"""
    if not tb:
        return []
    ids = tb.get('superweapontypes') or []
    cn_map = (tb.get('sw_cn') or {}) if with_cn else {}
    out = []
    for i, sid in enumerate(ids):
        cn = cn_map.get(str(sid).upper())
        out.append(('%d - %s - %s' % (i, sid, cn)) if cn else ('%d - %s' % (i, sid)))
    return out


def superweapon_label(tb, v):
    """超武序号 v → 下拉那一项文字（越界给带原值的提示，绝不静默改掉数字）。"""
    try:
        idx = int(v)
    except Exception:
        return str(v)
    vals = superweapon_choices(tb)
    if 0 <= idx < len(vals):
        return vals[idx]
    return '%d（超武列表无此序号）' % idx


# ---------------- 兼容旧接口 ----------------

def find_rules(base_dir):
    """向后兼容：返回 rules 的**来源描述**（散文件路径 / `mix:expandmd01.mix`）。"""
    d = _pick_dir(base_dir)
    if not d or not mix_vfs:
        return None
    v = mix_vfs.game_vfs(d)
    p = mix_vfs._loose_file(d, 'rulesmd.ini') or mix_vfs._loose_file(d, 'rules.ini')
    if p:
        return p
    rec = v.index().get('rulesmd.ini') or v.index().get('rules.ini')
    return ('mix:%s' % rec['mix']) if rec else None


def load_rules(path_or_hint):
    """向后兼容：给目录也能用（旧签名是"给 rulesmd.ini 路径"）。"""
    if not path_or_hint:
        return None
    if os.path.isdir(path_or_hint):
        return load_tables(path_or_hint)
    d = os.path.dirname(os.path.abspath(path_or_hint))
    return load_tables(d)


def lists_for_dir(base_dir):
    """给存档所在目录（或游戏目录）→ 表 dict（找不到任何游戏文件时返回 None）。"""
    return load_tables(base_dir)


# ---------------- ptype → 表 ----------------

# 地编的参数类型编号（`fa2_tables.ACTION_TYPES` 里的第二项）
PTYPE_TABLES = {
    12: ('movies', '影片（artmd.ini [Movies]，地编只列 66 号以后）'),
    13: ('csf', '文本（ra2md.csf 标签）'),
    16: ('sounds', '音效（soundmd.ini [SoundList]）'),
    17: ('themes', '音乐主题（thememd.ini [Themes]）'),
    18: ('eva', '语音（evamd.ini [DialogList]）'),
    25: ('animations', '动画（rulesmd.ini [Animations]）'),
    26: ('particle_systems', '粒子系统（rulesmd.ini [ParticleSystems]）'),
    # ★2026-11-05：41 = 「武器/弹头」型（行为 42「武器（弹头）爆炸在...」）。
    #   地编口径：[WeaponTypes] 优先，没有该表 / 表里没这个 ID ⇒ 取 [Warheads]。
    41: ('weap_warhead', '武器/弹头（rulesmd [WeaponTypes] 优先，缺则 [Warheads]）'),
}

# 这些 ptype 的表不从上面几处来（保留旧名字，别的地方可能引用）
PTYPE_EXTERNAL = {}


def label_of(table, n):
    """把编号翻成 `编号 名字`；不在表里就 `编号（表里没有）`。"""
    if n is None:
        return ''
    try:
        n = int(n)
    except Exception:
        return str(n)
    name = (table or {}).get(n)
    if name:
        if _is_disabled(name):
            return '%d %s（表里已注释，不可用）' % (n, name[1:])
        return '%d %s' % (n, name)
    if table:
        return '%d（表里没有这个号）' % n
    return str(n)


def choices_of(table, limit=4000, skip_disabled=True):
    """下拉候选：`编号 名字`（按编号排序，默认跳过被注释掉的条目）。"""
    if not table:
        return []
    out = []
    for k in sorted(table):
        v = table[k]
        if not v:
            continue
        if skip_disabled and _is_disabled(v):
            continue
        out.append('%d %s' % (k, v[1:] if _is_disabled(v) else v))
        if len(out) >= limit:
            break
    return out


def _ww_suffix(src, k):
    """「武器/弹头」表的来源后缀（地编同一栏里混着两种 ID，不标就分不清）。"""
    return '（武器）' if src.get(k) == 'W' else ('（弹头）' if src.get(k) == 'H' else '')


# ★2026-11-17：行为 106「设置科技等级」的**科技类型** = 类型 ID 字符串（AEGIS/GAPILE…），
#   地编就是从这四个注册表拼一个下拉 —— 玩家口径「能建造建筑和能被生产的单位」。
TECH_TYPE_KEYS = ('buildingtypes', 'vehicletypes', 'infantrytypes', 'aircrafttypes')


def tech_type_choices(tb, limit=4000, with_cn=True):
    """科技类型下拉候选 → 类型 ID 列表（建筑 → 载具 → 步兵 → 飞机）。

    三种注册写法都吃：`12=GAPOWR`、`+=SCHP1`（Ares 追加）、`SCHP1=SCHP1在扩展平台中`。
    `;注释` 掉的条目跳过。取不到规则文件时返回 []（UI 退化成自由填写）。
    `with_cn=True` 时拼成 `AEGIS 神盾巡洋舰`（中文名取自 rules 的 `Name=` → CSF）；
    写入前 UI 会取第一个词，所以带不带中文都不影响落盘的值。
    """
    if not tb:
        return []
    cn_map = tb.get('type_cn') or {}
    out, seen = [], set()
    for key in TECH_TYPE_KEYS:
        for _idx, val in sorted((tb.get(key) or {}).items()):
            s = str(val or '').strip()
            if not s or s.startswith(';'):
                continue
            s = s.split(',')[0].split(':')[0].strip()
            if not s or not _NAME_TOKEN.match(s):
                continue
            u = s.upper()
            if u in seen:
                continue
            seen.add(u)
            cn = cn_map.get(u) if with_cn else None
            out.append(('%s %s' % (u, cn[:14])) if cn else u)
            if len(out) >= limit:
                return out
    return out


def _type_name_map(rules_text, want_ids, csf_text):
    """`{类型ID(大写): 中文名}` —— 从 rules 每个 `[TYPE]` 段的 `Name=` 取 CSF 文本。

    地编的科技类型下拉就是「AEGIS-神盾巡洋舰」这种写法；`+=` 追加注册的类型
    没有自己的段，自然拿不到中文名（那就只显示 ID）。
    """
    if not rules_text:
        return {}
    want = set(str(x).split()[0].upper() for x in (want_ids or ()))
    csf = csf_text or {}
    out, cur = {}, None
    for line in rules_text.splitlines():
        s = line.strip()
        if not s or s.startswith(';'):
            continue
        if s.startswith('['):
            end = s.find(']')
            cur = s[1:end].strip().upper() if end > 0 else None
            continue
        if not cur or cur not in want or cur in out:
            continue
        u = s.upper()
        # ★2026-11-17：**`UIName=` 才是 CSF 标签**（`UIName=Name:AEGIS`），
        #   `Name=` 是英文名（`Name=Aegis Cruiser`）。取错就一个中文名都拿不到。
        if u.startswith('UINAME='):
            lab = s[7:].strip()
            nm = csf.get(lab.lower()) or csf.get(lab)
            if nm:
                out[cur] = ' '.join(nm.split())
        elif u.startswith('NAME=') and cur not in out:
            lab = s[5:].strip()
            nm = csf.get(lab.lower()) or csf.get(lab)
            if nm:
                out[cur] = ' '.join(nm.split())
    return out


def arg_choices(tb, ptype, limit=4000):
    """按 ptype 给参数下拉填候选（`编号 名字`）；没有对应表就返回 []。"""
    ent = PTYPE_TABLES.get(ptype)
    if not tb or not ent:
        return []
    tbl = tb.get(ent[0]) or {}
    if ptype == 41:
        # 行为 42「武器（弹头）爆炸在...」：编号可能是武器 ID 也可能是弹头 ID，
        # 地编也是混在一列里选的 ⇒ 后缀标出来源，省得对着编号猜。
        src = tb.get('weap_src') or {}
        out = []
        for k in sorted(tbl):
            v = tbl[k]
            if not v or _is_disabled(v):
                continue
            out.append('%d %s%s' % (k, v[1:] if _is_disabled(v) else v,
                                    _ww_suffix(src, k)))
            if len(out) >= limit:
                break
        return out
    if ptype == 13:
        # CSF 有 5000+ 条，下拉限流；每条带上正文前 24 字，否则光看标签名认不出是什么
        text = tb.get('csf_text') or {}
        out = []
        for k in sorted(tbl)[:2000]:
            lab = tbl[k]
            s = ' '.join((text.get(lab) or '').split())[:24]
            out.append('%d %s%s' % (k, lab, ('｜' + s) if s else ''))
        return out
    return choices_of(tbl, limit=limit)


def arg_label(tb, ptype, v):
    """按 ptype 把参数值翻成人话（翻不了就给原值）。"""
    ent = PTYPE_TABLES.get(ptype)
    if not tb or not ent:
        return str(v)
    tbl = tb.get(ent[0]) or {}
    if ptype == 41:
        try:
            n = int(v)
        except Exception:
            return str(v)
        name = tbl.get(n)
        if not name:
            return '%s（[WeaponTypes]/[Warheads] 里都没有这个号）' % v
        return '%d %s%s' % (n, name, _ww_suffix(tb.get('weap_src') or {}, n))
    if ptype == 13:
        # CSF 文本：`编号 标签｜内容前 40 字`
        key = tbl.get(v)
        if not key:
            return '%s（CSF 里没有这个号）' % v
        txt = ' '.join(((tb.get('csf_text') or {}).get(key) or '').split())
        if txt:
            return '%s %s｜%s%s' % (v, key, txt[:40], '…' if len(txt) > 40 else '')
        return '%s %s' % (v, key)
    return label_of(tbl, v)


def merge_weapon_warhead(weapons, warheads):
    """按地编口径合成「武器/弹头」表 → ({编号: 名字}, {编号: 'W'|'H'})。

    地编 `ActionsRA2` 第 42 条原文：
      「参数为 [WeaponTypes] 里的武器 ID（从 1 开始），**若无该注册表（或者注册表里没有
        所填 ID）则取 [Warheads] 里的弹头 ID**」
    ⇒ 同一个编号两张表都有时，**武器优先**；只有弹头表有时用弹头。
      原版 YR 没有 `[WeaponTypes]`（那是 Ares 引入的）⇒ 原版档里就是纯 `[Warheads]`。
    """
    out, src = {}, {}
    for k, v in (weapons or {}).items():
        if v:
            out[k] = v
            src[k] = 'W'
    for k, v in (warheads or {}).items():
        if v and k not in out:
            out[k] = v
            src[k] = 'H'
    return out, src


def describe(base_dir):
    """给界面用的一句话：这套表是从哪儿来的（用于排查"为什么下拉是空的"）。"""
    d = _pick_dir(base_dir)
    if not d:
        return '没找到游戏目录（存档目录/上一级都没有 exe 或 MIX）'
    tb = load_tables(d)
    if not tb:
        return '游戏目录 %s 里读不到规则（MIX 全部解不开？）' % d
    bits = ['%d 动画' % len(tb['animations']), '%d 音效' % len(tb['sounds']),
            '%d 语音' % len(tb['eva']), '%d 主题' % len(tb['themes']),
            '%d 影片' % len(tb['movies']), '%d 文本' % len(tb['csf'])]
    srcs = '，'.join('%s←%s' % (k, v) for k, v in sorted(tb['source'].items()))
    return '%s ｜ %s ｜ %s' % (d, ' / '.join(bits), srcs)


def clear_cache():
    _CACHE.clear()
    if mix_vfs:
        mix_vfs.clear_cache()
