# -*- coding: utf-8 -*-
"""地编「建筑选项 / 单位选项」同款字段读写（2026-12-27）

只实现玩家指定的有用项：
  建筑：所属方、生命值、面向、AI变卖、耗能/工作、AI修复、关联标签
  单位：所属方、生命值、面向、关联标签（单位菜单本无 AI变卖/耗能/AI修复）

★ 全部为**原地写**（只改 `doc.plain` 内的字节值，不改存档明文长度）；
  调用方负责「不弹保存框、标未保存」，由玩家自行保存。

—— 基准与证据（ra2-decomp 源码 + SAVE0029 全库统计双证）——
记录布局：R = 16B CLSID 起点；R+16 = 4B 自键；R+20 = 对象体 vtable。
  · `buildings()['base']` = R + 72（即 vtable + 52）；
  · `unit_records()['off']` = R（即 GUID 起点）；
  ⇒ **同一共有成员：单位 ro 偏移 = 建筑 base 偏移 + 72**（Tag/HP/House/PrimaryFacing 全部满足）。

各字段（base = 建筑 buildings()['base']；ro = 单位 unit_records()['off']）：
  Tag（CellTag 自键，0=未挂）  建筑 base+0      单位 ro+72(0x48)
      源码 `ObjectClass::Tag` + `Attach_Tag`（object.cpp:1011）：挂上 = 写 CellTag 自键 + Tag->AttachCount++；
      解挂 = 写 0 + 旧 AttachCount--。CellTag 自键在节点 GUID+16，计数在 GUID+64（count_pos）。
  Strength / EstimatedHealth  建筑 base+56/+60  单位 ro+128/+132（两份同写）
      源码 object.cpp:1054 `Set_Health_Ratio` 写 Strength；地图初始化 `EstimatedHealth = Strength`。
      实测全库 1694/1694 建筑、653/653 单位两处相等。
  House（所属方）             建筑复用 `doc.set_building_owner`（+336/+544 键 +1344 序号 + 电力搬家）
                              单位复用 `doc.set_unit_house`（S-8：只写当前 Owner +560，+352 InitialOwner 默认不动）
  面向 PrimaryFacing         建筑 base+852(Desired)/+856(Start)/+860(RotationTimer)
                              单位 ro+924/+928/+932，并同写 SecondaryFacing ro+948/+952/+956
      源码 `Unlimbo`：TechnoClass 写 `PrimaryFacing.Set(dir)`，UnitClass 再写 `SecondaryFacing.Set(dir)`；
      绘制取证：`unit.cpp:2260` 车体 / `infantry.cpp:492` 步兵 / `building.cpp:1265` 建筑本体
      全部用 `PrimaryFacing.Current()` 取帧 ⇒ 改 PrimaryFacing 即改显示朝向。
      `DirType` = `dir256 << 8`（dir256 = 面向序号 × 32，ModEnc：0 = game North = 屏幕东北，顺时针递增）。
      `FacingClass::Set` 同时写 Desired/Start 并清 RotationTimer（`Is_Rotating` 检查 timer，不清会按旧值插值）。
  AI 变卖 IsAllowedToSell    建筑 base+1704（u8 bool）—— 源码 building.cpp:6076 / 6336
  耗能/工作 IsOn            建筑复用 `doc.building_power` / `doc.set_building_power`
                             （S-4 源码审核：写 IsOn 1580 + IsPoweredOn 1718，WasOnline 1684 不写）
  AI 修复 IsToRepair         建筑 base+1687（u8 bool）—— 源码 building.cpp:6078 / 6327（AI 自动修复条件之一）
  AI 重建 IsToRebuild = base+1686（地编标「无效」，玩家明确不做）
"""

import struct

# ---- 建筑偏移（相对 buildings()['base']）----
B_TAG = 0
B_HP = 56
B_HP2 = 60
B_FACING_DES = 852
B_FACING_START = 856
B_FACING_TIMER = 860
B_AI_REPAIR = 1687
B_AI_SELL = 1704
B_KEY_FROM_BASE = -56        # 记录自键位置 = base - 56（= R + 16）

# ---- 单位偏移（相对 unit_records()['off'] = R）----
U_TAG = 72                   # 0x48
U_HP = 128
U_HP2 = 132
U_FACING_DES = 924
U_FACING_START = 928
U_FACING_TIMER = 932
U_FACING2_DES = 948
U_FACING2_START = 952
U_FACING2_TIMER = 956

# 面向 8 项：与 FA2「建筑选项」下拉编号一致（0 = 东北，顺时针；Dir256 = idx*32）
FACING_CHOICES = (
    '0 - 东北',
    '1 - 东',
    '2 - 东南',
    '3 - 南',
    '4 - 西南',
    '5 - 西',
    '6 - 西北',
    '7 - 北',
)


def _u32(pl, pos):
    return struct.unpack_from('<I', pl, pos)[0]


def _i32(pl, pos):
    return struct.unpack_from('<i', pl, pos)[0]


def _w32(pl, pos, val):
    struct.pack_into('<I', pl, pos, int(val) & 0xFFFFFFFF)


def facing_raw_to_index(raw_u32):
    """PrimaryFacing 的 DirType（4B，低 16 位 short Facing）→ 0..7 档位（四舍五入到 8 向）。

    与引擎 `DirType::As_Dir8()` 等价：`(((Raw >> 12) + 1) >> 1) % 8`。
    """
    v = int(raw_u32) & 0xFFFF
    return (((v >> 12) + 1) >> 1) & 7


def facing_index_to_raw(idx):
    """0..7 → DirType 32 位值 = (idx*32) << 8 = idx*8192。"""
    idx = int(idx)
    if not (0 <= idx <= 7):
        raise ValueError('面向编号必须在 0..7 之间')
    return idx * 8192


def _max_strength(doc, type_name):
    try:
        return int(doc._type_strength(type_name) or 0)
    except Exception:
        return 0


def _celltag_by_key(doc):
    """{CellTag 自键: 节点 dict}（现场取，避免缓存旧计数）。"""
    return {n['x']: n for n in doc.celltag_nodes()}


def tag_choices(doc):
    """「关联标签」下拉候选 → list of dict。

    每项：`{'key': CellTag自键(0=None), 'label': 显示文字, 'tagid', 'trigger_id',
            'name', 'count', 'node'}`。首项固定为 `None`（不关联标签）。

    只列**本档已有 CellTag 运行节点**的标签（原地写键即可挂上）；
    已执行销毁或尚未建节点的标签请到「挂接」页用「补建挂接节点」先建节点。
    """
    out = [{'key': 0, 'label': 'None（不关联标签）', 'tagid': '', 'trigger_id': '',
            'name': '', 'count': 0, 'node': None}]
    try:
        ov = doc.attach_overview()
    except Exception:
        ov = []
    for it in ov:
        k = int(it.get('x') or 0)
        if not k:
            continue
        tname = (it.get('trigger_name') or '').strip()
        tagid = (it.get('tagid') or '').strip()
        tid = (it.get('trigger_id') or '').strip()
        if tname and tagid:
            lab = '%s（标签ID %s）' % (tname, tagid)
        elif tname:
            lab = '%s（键 %08X）' % (tname, k)
        elif tagid:
            lab = '标签ID %s' % tagid
        elif tid:
            lab = '触发 %s（键 %08X）' % (tid, k)
        else:
            lab = '未命名标签（键 %08X）' % k
        lab += '［挂接 %d］' % int(it.get('count') or 0)
        out.append({'key': k, 'label': lab, 'tagid': tagid, 'trigger_id': tid,
                    'name': tname, 'count': int(it.get('count') or 0),
                    'node': it.get('node')})
    # 按显示名排（None 保持在第 0 项）
    out[1:] = sorted(out[1:], key=lambda d: d['label'])
    return out


def _tag_label_of_key(choices, cur_key):
    if not cur_key:
        return 'None'
    for c in choices:
        if c['key'] == cur_key:
            return c['label'].split('［挂接')[0]
    return '当前键 0x%08X（节点已不在存档）' % cur_key


def _house_list(doc):
    """所属方下拉数据源 → [(house_key, 显示文字, short_name), ...]，按现有 houses() 顺序。"""
    out = []
    for h in doc.houses():
        short = h.get('short') or ''
        cn = h.get('cn') or ''
        key = h.get('key')
        if not key:
            continue
        disp = ('%s（%s）' % (short, cn)) if cn else short
        if h.get('is_player'):
            disp += ' ★当前玩家'
        out.append((key, disp, short))
    # 兜底：若 houses() 为空则用 house_keys()
    if not out:
        for short, key in doc.house_keys().items():
            if key:
                lab = doc.house_label(key)
                out.append((key, lab, short))
    return out


def get_building_options(doc, base, tag_choices_list=None):
    """读一栋建筑的 7 项地编选项 → dict。

    `tag_choices_list`：可传入预先算好的候选列表以省掉重复的 `attach_overview` 扫描。
    """
    base = int(base)
    pl = doc.plain
    b = next((x for x in doc.buildings() if x['base'] == base), None)
    if b is None:
        raise RuntimeError('找不到该建筑（存档可能已增删过对象，请重新选择）')
    key = _u32(pl, base + B_KEY_FROM_BASE)
    live_house = _u32(pl, base + 488)     # 当前归属（b 帧 +488 = 载荷 +544）
    choices = tag_choices_list if tag_choices_list is not None else tag_choices(doc)
    cur_tag = _u32(pl, base + B_TAG)
    hp = _i32(pl, base + B_HP)
    maxhp = _max_strength(doc, b['type'])
    fraw = _u32(pl, base + B_FACING_DES)
    pw = doc.building_power(base)
    return {
        'kind': 'building',
        'base': base,
        'key': key,
        'type': b['type'],
        'x': b['x'],
        'y': b['y'],
        'house_key': live_house,
        'house_label': doc.house_label(live_house),
        'houses': _house_list(doc),
        'hp': hp,
        'hp2': _i32(pl, base + B_HP2),
        'max_hp': maxhp,
        'facing_idx': facing_raw_to_index(fraw),
        'facing_raw': fraw,
        'sellable': int(bool(pl[base + B_AI_SELL])),
        'power_on': int(bool(pw['on'])),
        'power_vals': pw['vals'],
        'power': pw['power'],
        'power_text': pw['text'],
        'repairable': int(bool(pl[base + B_AI_REPAIR])),
        'tag_key': cur_tag,
        'tag_label': _tag_label_of_key(choices, cur_tag),
        'tag_choices': choices,
    }


def get_unit_options(doc, rec_off, tag_choices_list=None):
    """读一个单位的 4 项地编选项 → dict（字段名与建筑版对齐，建筑专属字段为 None）。"""
    rec_off = int(rec_off)
    pl = doc.plain
    r = next((x for x in doc.unit_records() if x['off'] == rec_off), None)
    if r is None:
        raise RuntimeError('找不到该单位（存档可能已增删过对象，请重新选择）')
    choices = tag_choices_list if tag_choices_list is not None else tag_choices(doc)
    cur_tag = _u32(pl, rec_off + U_TAG)
    hp = _i32(pl, rec_off + U_HP)
    maxhp = _max_strength(doc, r['type'])
    # ★S-8：当前所属 = Owner（+560）；+352 是 InitialOwner（初始归属，Captured 不改）
    hk = _u32(pl, rec_off + 560) or _u32(pl, rec_off + 352)
    fraw = _u32(pl, rec_off + U_FACING_DES)
    return {
        'kind': 'unit',
        'off': rec_off,
        'key': r['key'],
        'type': r['type'],
        'x': r.get('x'),
        'y': r.get('y'),
        'house_key': hk,
        'house_label': doc.house_label(hk) or r.get('house') or '',
        'houses': _house_list(doc),
        'hp': hp,
        'hp2': _i32(pl, rec_off + U_HP2),
        'max_hp': maxhp,
        'facing_idx': facing_raw_to_index(fraw),
        'facing_raw': fraw,
        'sellable': None,
        'power_on': None,
        'repairable': None,
        'tag_key': cur_tag,
        'tag_label': _tag_label_of_key(choices, cur_tag),
        'tag_choices': choices,
    }


def _set_tag_inplace(doc, field_pos, new_tag_key, cur_tag, report, label_for_log):
    """按源码 `ObjectClass::Attach_Tag` 原地改挂接：解旧计数、写字段、加新计数。"""
    new_tag_key = int(new_tag_key or 0)
    if new_tag_key == cur_tag:
        return False
    by_key = _celltag_by_key(doc)
    if new_tag_key and new_tag_key not in by_key:
        raise RuntimeError('目标关联标签的 CellTag 节点不在本档（键 %08X），已拒绝写入悬空键'
                           % new_tag_key)
    pl = doc.plain
    if cur_tag and cur_tag in by_key:
        nd = by_key[cur_tag]
        new_cnt = max(0, int(nd['count']) - 1)
        struct.pack_into('<i', pl, nd['count_pos'], new_cnt)
        report.append('%s 旧标签计数 %d → %d' % (label_for_log, nd['count'], new_cnt))
    _w32(pl, field_pos, new_tag_key)
    if new_tag_key:
        nd = by_key[new_tag_key]
        new_cnt = int(nd['count']) + 1
        struct.pack_into('<i', pl, nd['count_pos'], new_cnt)
        report.append('关联标签计数 %d → %d' % (nd['count'], new_cnt))
    # 清缓存，保证挂接页/列表下次读到新计数
    doc._celltags = None
    doc._attov = None
    doc._blds = None
    return True


def apply_building_options(doc, base, house_key=None, hp=None, facing_idx=None,
                           sellable=None, power_on=None, repairable=None, tag_key=None):
    """原地应用建筑选项（None 的参数表示该项不改）→ {'report': [...], 'warnings': [...]}。

    全部原地写，存档明文长度不变。不会保存到磁盘。
    """
    base = int(base)
    cur = get_building_options(doc, base, tag_choices_list=[])
    report, warnings = [], []

    # 1) 所属方：走已验收接口（含 House 序号与电力搬家）
    if house_key is not None and int(house_key) != int(cur['house_key']):
        hk = int(house_key)
        if hk not in set(doc.house_keys().values()):
            raise RuntimeError('目标所属方键 %08X 不在本档 House 列表里' % hk)
        r = doc.set_building_owner(hk, key=cur['key'])
        report.append('所属方 %s → %s' % (cur['house_label'], r.get('house_name') or doc.house_label(hk)))
        if r.get('note'):
            report.append(r['note'])

    # 取最新 plain 引用（set_unit_house 等接口可能整体替换 doc.plain）
    pl = doc.plain

    # 2) 生命值（Strength + EstimatedHealth 两份同写）
    if hp is not None and int(hp) != int(cur['hp']):
        hp = int(hp)
        if hp < 1 or hp > 1000000:
            raise ValueError('生命值应在 1..1000000 之间（要删除建筑请用「删除建筑」）')
        struct.pack_into('<i', pl, base + B_HP, hp)
        struct.pack_into('<i', pl, base + B_HP2, hp)
        mx = cur['max_hp']
        extra = ('（满血的 %.0f%%）' % (100.0 * hp / mx)) if mx else ''
        report.append('生命值 %d → %d%s' % (cur['hp'], hp, extra))
        if mx and hp > mx:
            warnings.append('生命值 %d 超过了该类型满血 %d（超上限血量可能被引擎截断）' % (hp, mx))

    # 3) 面向（PrimaryFacing Set 三件套）
    if facing_idx is not None and int(facing_idx) != int(cur['facing_idx']):
        raw = facing_index_to_raw(int(facing_idx))
        _w32(pl, base + B_FACING_DES, raw)
        _w32(pl, base + B_FACING_START, raw)
        _w32(pl, base + B_FACING_TIMER, 0)
        report.append('面向 %s → %s' % (FACING_CHOICES[cur['facing_idx']], FACING_CHOICES[int(facing_idx)]))

    # 4) AI 变卖（IsAllowedToSell）
    if sellable is not None and int(sellable) != int(cur['sellable']):
        pl[base + B_AI_SELL] = 1 if sellable else 0
        report.append('AI变卖 %d → %d' % (cur['sellable'], 1 if sellable else 0))

    # 5) 耗能/工作（复用 IsOn+IsPoweredOn 写入接口，S-4）
    if power_on is not None and bool(power_on) != bool(cur['power_on']):
        r = doc.set_building_power(bool(power_on), base=base)
        report.append(r['note'])
        if r.get('power') and r['power'] > 0:
            warnings.append('这是发电建筑（Power=%+d），引擎会强制算成通电，耗能/工作可能改不动' % r['power'])

    # 6) AI 修复（IsToRepair）
    if repairable is not None and int(repairable) != int(cur['repairable']):
        pl[base + B_AI_REPAIR] = 1 if repairable else 0
        report.append('AI修复 %d → %d' % (cur['repairable'], 1 if repairable else 0))

    # 7) 关联标签（含计数维护）
    if tag_key is not None:
        pl = doc.plain
        cur_tag_now = _u32(pl, base + B_TAG)
        if _set_tag_inplace(doc, base + B_TAG, int(tag_key), cur_tag_now, report,
                            '%s 关联标签' % cur['type']):
            pass

    if report:
        doc._blds = None
    return {'report': report, 'warnings': warnings, 'base': base}


def apply_unit_options(doc, rec_off, house_key=None, hp=None, facing_idx=None, tag_key=None):
    """原地应用单位选项（所属方 / 生命值 / 面向 / 关联标签；None 表示不改）→ dict。"""
    rec_off = int(rec_off)
    cur = get_unit_options(doc, rec_off, tag_choices_list=[])
    report, warnings = [], []

    # 1) 所属方（set_unit_house 会替换 doc.plain 为新 bytearray，务必先调再重取 pl）
    if house_key is not None and int(house_key) != int(cur['house_key']):
        hk = int(house_key)
        if hk not in set(doc.house_keys().values()):
            raise RuntimeError('目标所属方键 %08X 不在本档 House 列表里' % hk)
        r = doc.set_unit_house({'off': rec_off}, hk)
        report.append('所属方 %s → %s' % (cur['house_label'] or r['from'], r['house']))

    pl = doc.plain

    # 2) 生命值（Strength + EstimatedHealth）
    if hp is not None and int(hp) != int(cur['hp']):
        hp = int(hp)
        if hp < 1 or hp > 1000000:
            raise ValueError('生命值应在 1..1000000 之间（要删除单位请用删除功能）')
        struct.pack_into('<i', pl, rec_off + U_HP, hp)
        struct.pack_into('<i', pl, rec_off + U_HP2, hp)
        mx = cur['max_hp']
        extra = ('（满血的 %.0f%%）' % (100.0 * hp / mx)) if mx else ''
        report.append('生命值 %d → %d%s' % (cur['hp'], hp, extra))
        if mx and hp > mx:
            warnings.append('生命值 %d 超过满血 %d（超上限可能被引擎截断）' % (hp, mx))

    # 3) 面向：PrimaryFacing + SecondaryFacing（与 UnitClass::Unlimbo 一致）
    if facing_idx is not None and int(facing_idx) != int(cur['facing_idx']):
        raw = facing_index_to_raw(int(facing_idx))
        for d_off, s_off, t_off in ((U_FACING_DES, U_FACING_START, U_FACING_TIMER),
                                    (U_FACING2_DES, U_FACING2_START, U_FACING2_TIMER)):
            _w32(pl, rec_off + d_off, raw)
            _w32(pl, rec_off + s_off, raw)
            _w32(pl, rec_off + t_off, 0)
        report.append('面向 %s → %s' % (FACING_CHOICES[cur['facing_idx']], FACING_CHOICES[int(facing_idx)]))

    # 4) 关联标签（单位 Tag 字段 = ro+72）
    if tag_key is not None:
        pl = doc.plain
        cur_tag_now = _u32(pl, rec_off + U_TAG)
        _set_tag_inplace(doc, rec_off + U_TAG, int(tag_key), cur_tag_now, report,
                         '%s 关联标签' % cur['type'])

    return {'report': report, 'warnings': warnings, 'off': rec_off}
