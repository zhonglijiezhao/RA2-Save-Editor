# -*- coding: utf-8 -*-
"""自检：真图模式下的单位 / 建筑 SHP 精灵（2026-12-26）。

核心断言（不依赖 Tk）：
  ① 所属方颜色 ramp（rules `[Colors]` HSV → 16 级，vera20k `house_colors.rs` 同款）：
     Americans=Gold、Russians=DarkRed；16 级单调变暗；索引 16..31 整段替换、其余不动。
  ② 朝向 → 帧槽：步兵方向表（facing 16 位 → step32 → 槽）、载具 `(dir+1)&7`。
  ③ 帧号：步兵默认 Ready `0,1,1`（frame=slot）；载具 `StandingFrames=0` → 走 walk 块
     （slot×WalkFrames）；建筑静态帧 0，影子帧 = n//2。
  ④ 实际渲染（SAVE6E87）：
     - 带实体渲染：meta['units']/['blds'] 计数；体素载具（FV/APOC/AMCV）已由 VXL 画出（ufb=0）；
     - 与「不带实体」的 buf 像素差 > 0（实体确实画进去了）；
     - 同一单位 facing=0 与 0x8000 的渲染结果不同（朝向生效）；
     - 阵营换色：Americans 与 Russians 渲染出的像素颜色集合不同。
依赖 E:/YURI 与 SAVE6E87.SAV；缺样本跳过不 FAIL（铁律 6）。
"""
import io
import os
import struct
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import tile_render as tr

GAME = r'E:/YURI'
SAV = r'E:/YURI/SAVE6E87.SAV'
OK, FAIL = [], []


def ck(c, msg):
    (OK if c else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if c else 'FAIL', msg))


def _state():
    """加载样本档 → dict（SKIP 时返回 None）。"""
    if not (os.path.exists(SAV) and os.path.isdir(GAME)):
        print('SKIP：样本存档/游戏目录不存在')
        return None
    from core.editor_core import SaveDoc
    import map_render as mr
    doc = SaveDoc(SAV)
    mp = doc.terrain_from_save('NEWURBAN')
    if not (mp.get('terrain') or {}):
        print('SKIP：样本地形为空')
        return None
    ovc = doc.overlay_cells() or {}
    ovd = doc.overlay_data_cells() or {}
    overlays = {xy: (t, ovd.get(xy, 0)) for xy, t in ovc.items()}
    trees = [(t.get('x'), t.get('y'), t.get('type')) for t in (doc.terrain_objects() or [])]
    gk = {v: k for k, v in (doc.house_keys() or {}).items()}
    units = []
    for r in doc.unit_records() or []:
        if r.get('x') is None or r.get('y') is None:
            continue
        units.append({'x': int(r['x']), 'y': int(r['y']), 'type': r.get('type'),
                      'house': r.get('house'), 'class': r.get('class'),
                      'facing': int(r.get('facing') or 0)})
    blds = []
    for b in doc.buildings() or []:
        h = b.get('house')
        if isinstance(h, int):
            h = gk.get(h, str(h))
        blds.append({'x': int(b['x']), 'y': int(b['y']), 'type': b.get('type'),
                     'house': h})
    return {'doc': doc, 'mp': mp, 'overlays': overlays, 'trees': trees,
            'units': units, 'blds': blds, 'vfs': tr.GameVfs(GAME)}


def _render(S, units=None, blds=None, with_ent=True):
    w, h, buf, meta = tr.render_true_map(
        GAME, '', vfs=S['vfs'], scale=1, mp=S['mp'],
        overlays=S['overlays'], terrain_objs=S['trees'],
        units=units, buildings=blds, draw_entities=with_ent)
    return w, h, buf, meta


def _diff(a, b):
    if len(a) != len(b):
        return -1
    return sum(1 for i in range(0, len(a), 3) if a[i:i + 3] != b[i:i + 3])


def main():
    S = _state()
    if S is None:
        return 0
    vfs = S['vfs']
    rules = tr._vfs_ini(vfs, 'rulesmd.ini')

    print('① 所属方颜色 ramp（rules [Colors] HSV → 16 级）')
    ramp_am = tr.house_color_ramp(rules, 'Americans')
    ramp_ru = tr.house_color_ramp(rules, 'Russians')
    ck(ramp_am and len(ramp_am) == 16, 'Americans → 16 级 ramp')
    ck(ramp_ru and len(ramp_ru) == 16, 'Russians → 16 级 ramp')
    if ramp_am:
        # Gold = 43,239,255：亮（黄）→ 暗；首级最亮
        l0 = sum(ramp_am[0])
        l15 = sum(ramp_am[-1])
        ck(l0 > l15, 'Americans ramp 由亮到暗（首 %s 亮于末 %s）' % (l0, l15))
        ck(ramp_am[0][2] < 120 and ramp_am[0][0] > 150 and ramp_am[0][1] > 150,
           'Gold 首级为黄（高 R/G 低 B）：%s' % (ramp_am[0],))
        ck(all(ramp_am[i] != ramp_am[i + 1] for i in range(15)), '16 级两两不同')
    if ramp_ru:
        ck(ramp_ru[0][0] > ramp_ru[0][2] * 2, 'DarkRed 首级偏红：%s' % (ramp_ru[0],))
    pal = [(i, i, i) for i in range(256)]
    rp = tr.remap_pal(pal, ramp_am)
    ck(rp[:16] == pal[:16] and rp[32:] == pal[32:], 'remap_pal 只改 16..31，其余不变')
    ck(rp[16:32] == list(ramp_am), 'remap_pal 16..31 = ramp 16 级')
    ck(tr.house_color_ramp(rules, 'NoSuchHouse') is None, '未知所属方 → None')
    ck(tr.house_color_ramp(rules, '') is None, '空所属方 → None')

    print('② 朝向 → 帧槽（16 位 facing）')
    ck(tr._infantry_facing_slot(0) == 7, '步兵 facing=0 → 槽 7（表首项，北弧收口）')
    ck(tr._infantry_facing_slot(0x2000) == 6, '步兵 facing=0x2000 → 槽 6')
    ck(tr._infantry_facing_slot(0xFFFF) == 7, '步兵 facing=0xFFFF → 槽 7')
    ck(tr._vehicle_facing_slot(0) == 1, '载具 facing=0 → 槽 1（NW 起步）')
    ck(tr._vehicle_facing_slot(0x2000) == 2, '载具 facing=0x2000 → 槽 2')
    ck(tr._vehicle_facing_slot(0xE000) == 0, '载具 facing=0xE000 → 槽 0（回绕）')
    ck(len({tr._infantry_facing_slot(v) for v in range(0, 0x10000, 0x800)}) == 8,
       '步兵全周覆盖 8 个槽')
    ck(len({tr._vehicle_facing_slot(v) for v in range(0, 0x10000, 0x800)}) == 8,
       '载具全周覆盖 8 个槽')

    print('③ 帧号选择（_entity_frames）')

    def _fake(n):
        return {'frames': [{'x': 0, 'y': 0, 'w': 1, 'h': 1, 'pixels': b'\x01'}
                           for _ in range(n)]}
    shp = _fake(16)
    f, body, shadow = tr._entity_frames('infantry', None, shp, 0)
    ck(f == 7 and shadow is shp['frames'][7 + 8], '步兵 stand 帧 = 槽（7），影子 = +n/2')
    f2, _, _ = tr._entity_frames('infantry', None, shp, 0x2000)
    ck(f2 == 6, '步兵 0x2000 → 帧 6（方向槽）')
    layout = tr._unit_layout({})
    ck(layout == (8, 12, 0, 0, 96), '载具默认布局 (facings=8, walk=12, stand=0, sw=0, ss=96)：%s'
       % (layout,))
    f3, _, _ = tr._entity_frames('vehicle', layout, _fake(200), 0)
    ck(f3 == 12, '载具 stand=0 → walk 块首帧（slot1×12=12）')
    lay2 = tr._unit_layout({'facings': '8', 'standingframes': '1', 'startstandframe': '32'})
    f4, _, _ = tr._entity_frames('vehicle', lay2, _fake(200), 0x2000)
    ck(f4 == 32 + 2 * 1, '载具 StandingFrames=1 → StartStand + slot×1 = 34')
    fb = _fake(6)
    f5, b5, s5 = tr._entity_frames('building', None, fb, 0)
    ck(f5 == 0 and b5 is fb['frames'][0] and s5 is fb['frames'][3],
       '建筑静态帧 0 + 影子帧 n//2')
    ck(tr._entity_frames('infantry', None, {'frames': [None, None]}, 0) is None,
       '全空帧 SHP → None（走 fallback）')
    f7, _, _ = tr._entity_frames('infantry', None, shp, 0xF000)
    ck(0 <= f7 < 16, '越界/回绕仍在帧范围内（%s）' % f7)

    print('④ 实际渲染（SAVE6E87：单位 22 / 建筑 73）')
    w0, h0, buf0, meta0 = _render(S, with_ent=False)
    ck(meta0.get('units') == 0 and meta0.get('blds') == 0, '不传实体时 units=blds=0')
    w1, h1, buf1, meta1 = _render(S, S['units'], S['blds'], True)
    ck(w1 == w0 and h1 == h0, '带实体渲染画布尺寸一致（%dx%d）' % (w1, h1))
    ck(meta1.get('units', 0) > 0, '单位贴图数 > 0（%s）' % meta1.get('units'))
    ck(meta1.get('blds', 0) > 0, '建筑贴图数 > 0（%s）' % meta1.get('blds'))
    ck(len(meta1.get('ufb') or []) == 0,
       '体素载具已用 VXL 画出（无 fallback；ufb=%d）' % len(meta1.get('ufb') or []))
    _vv = [u for u in S['units'] if u['type'] in ('FV', 'APOC', 'AMCV')]
    ck(len(_vv) >= 5, '样本含 5 台体素载具（FV×3 + APOC + AMCV；实际 %d）' % len(_vv))
    _art = tr._vfs_ini(vfs, 'artmd.ini')
    _rul = tr._vfs_ini(vfs, 'rulesmd.ini')
    _ok_vxl = True
    for _u in _vv:
        _tl = str(_u['type']).lower()
        _img = ((_art.get(_tl) or {}).get('image') or (_rul.get(_tl) or {}).get('image')
                or _u['type'])
        if tr._vxl_vehicle_sprite(vfs, _img, 0) is None:
            _ok_vxl = False
    ck(_ok_vxl, 'FV/APOC/AMCV 的 VXL 精灵都能渲染出来')
    ck(len(meta1.get('bfb') or []) == 0, '建筑全部有 SHP（bfb=0）')
    ck(meta1.get('baux') == 10,
       '建筑附加动画层 = 10（ActiveAnim/IdleAnim，同画布叠画）：实际 %s' % meta1.get('baux'))
    ck(meta1.get('btur_vxl') == 1,
       '体素炮塔建筑 = 1（GTGCAN：TurretAnimIsVoxel）：实际 %s' % meta1.get('btur_vxl'))
    nd = _diff(buf0, buf1)
    ck(nd > 500, '带实体 vs 无实体 像素差 %d > 500（实体确实画上）' % nd)
    # 采样某个已贴图单位中心附近：带实体版颜色集合不同于无实体版
    u0 = S['units'][0]
    ck(u0['type'] in ('CLEG', 'SHK', 'E1'), '首个单位为可贴图步兵（%s）' % u0['type'])

    # 朝向生效：同一单位 facing 换半圈 → 渲染像素不同
    base = {'x': S['units'][0]['x'], 'y': S['units'][0]['y'],
            'type': S['units'][0]['type'], 'house': S['units'][0]['house'],
            'class': S['units'][0]['class']}
    wA, hA, bufA, mA = _render(S, [dict(base, facing=0)], [], True)
    wB, hB, bufB, mB = _render(S, [dict(base, facing=0x8000)], [], True)
    dAB = _diff(bufA, bufB)
    ck(dAB > 20, '同单位 facing 0 vs 0x8000 渲染差 %d 像素（朝向生效）' % dAB)
    # 换阵营：Americans vs Russians
    wC, hC, bufC, mC = _render(S, [dict(base, house='Americans', facing=0)], [], True)
    wD, hD, bufD, mD = _render(S, [dict(base, house='Russians', facing=0)], [], True)
    dCD = _diff(bufC, bufD)
    ck(dCD > 20, '同位置 Americans vs Russians 渲染差 %d 像素（所属方换色生效）' % dCD)

    print('⑤ 建筑锚点 = 格菱形中心上方 15px（Render_Coord = Position − (128,128)）')
    doc = S['doc']
    bld = next((b for b in (doc.buildings() or [])
                if b.get('type') == 'CABHUT' and b.get('x') is not None), None)
    if bld is None:
        print('  (SKIP：样本无 CABHUT)')
    else:
        bx, by = int(bld['x']), int(bld['y'])
        art2 = tr._vfs_ini(vfs, 'artmd.ini')
        rules2 = tr._vfs_ini(vfs, 'rulesmd.ini')
        asec = art2.get('cabhut') or {}
        rsec = rules2.get('cabhut') or {}
        shp2 = tr._sprite_of(vfs, tr.THEATER_DEFS['NEWURBAN'],
                             asec.get('image') or rsec.get('image') or 'CABHUT', asec)
        fr2 = shp2['frames'][0]
        pal_n = tr.remap_pal(pal_unit := tr.parse_pal(vfs.read('unitubn.pal')),
                             tr.house_color_ramp(rules2, 'Neutral'))
        pts = []
        for j in range(fr2['h']):
            for i in range(fr2['w']):
                v = fr2['pixels'][j * fr2['w'] + i]
                if v and not (16 <= v <= 31):
                    pts.append((j, i, v))
        sub = {k: v for k, v in S['mp']['terrain'].items()
               if abs(k[0] - bx) <= 6 and abs(k[1] - by) <= 6}
        w2, h2, buf2, m2 = tr.render_true_map(
            GAME, '', vfs=vfs, mp=dict(S['mp'], terrain=sub),
            draw_overlays=False, draw_trees=False,
            buildings=[{'x': bx, 'y': by, 'type': 'CABHUT', 'house': 'Neutral'}],
            units=[])
        ox, oy = m2['offset']
        lvn = int((S['mp']['terrain'].get((bx, by)) or (0, 0, 0))[2] or 0)
        ax2 = 30 * (bx - by)
        ay2 = 15 * (bx + by) + 30 - 15 * lvn - 15      # 建筑锚点上移 15px
        hit = tot = 0
        for j, i, v in pts:
            ex = ax2 + fr2['x'] - shp2['w'] // 2 + i - ox
            ey = ay2 + fr2['y'] - shp2['h'] // 2 + j - oy
            if 0 <= ex < w2 and 0 <= ey < h2:
                tot += 1
                got = tuple(buf2[(ey * w2 + ex) * 3:(ey * w2 + ex) * 3 + 3])
                if got == tuple(pal_n[v]):
                    hit += 1
        ck(tot > 50 and hit >= tot * 0.98,
           'CABHUT 帧像素钉在「格中心−15px」锚点上（%d/%d 命中）' % (hit, tot))
        # 反证：按未减 15 的旧锚点，命中率会明显低
        hit0 = 0
        for j, i, v in pts:
            ex = ax2 + fr2['x'] - shp2['w'] // 2 + i - ox
            ey = (ay2 + 15) + fr2['y'] - shp2['h'] // 2 + j - oy
            if 0 <= ex < w2 and 0 <= ey < h2:
                got = tuple(buf2[(ey * w2 + ex) * 3:(ey * w2 + ex) * 3 + 3])
                if got == tuple(pal_n[v]):
                    hit0 += 1
        ck(hit0 < hit * 0.5, '旧锚点（不减 15）命中率显著更低（%d vs %d）' % (hit0, hit))

    print('⑥ 类型名≠Image 的建筑取 Image 段 art 配置（ATESLA→GAPRIS / TESLA→NATSLA）')
    sub = {k: v for k, v in S['mp']['terrain'].items()
           if 150 <= k[0] <= 170 and 180 <= k[1] <= 195}
    w3, h3, buf3, m3 = tr.render_true_map(
        GAME, '', vfs=vfs,
        mp={'terrain': sub, 'theater': 'NEWURBAN', 'size': (21, 16), 'decl_size': None},
        draw_overlays=False, draw_trees=False, units=[],
        buildings=[{'x': 154, 'y': 186, 'type': 'ATESLA', 'house': 'Russians'},
                   {'x': 160, 'y': 186, 'type': 'TESLA', 'house': 'Russians'},
                   {'x': 166, 'y': 186, 'type': 'GTGCAN', 'house': 'YuriCountry'}])
    ck(m3.get('baux') == 2,
       'ATESLA/TESLA 的 ActiveAnim（光棱塔/磁暴线圈「头」）已加载：baux=2（实际 %s）'
       % m3.get('baux'))
    ck(m3.get('btur_vxl') == 1, 'GTGCAN 体素炮塔+炮管合成一张已画（实际 %s）'
       % m3.get('btur_vxl'))
    ck(m3.get('bfb') == [] and m3.get('units') == 0,
       '无 fallback、无多余单位（bfb=%s units=%s）' % (m3.get('bfb'), m3.get('units')))

    print('⑦ 坦克碉堡 NATBNK 未显示 + 回收站 YAGRND 动画带冰（雪地版）')
    # ⑦-a：建筑 art 段 NewTheater=yes ⇒ 名下动画 SHP 也换剧场字母（Ares 文档）。
    #   回收站 active anim `YAGRND_D` 段只写了 image=YAGRND_B（该段自身无
    #   NewTheater）⇒ 以前直接选 YAGRND_B.SHP＝雪地版（带冰柱）；强制按建筑的
    #   NewTheater 走 ⇒ YNGRND_B(无) → YGGRND_B（通用版，无冰）。
    _td = tr.THEATER_DEFS['NEWURBAN']
    _art = tr._vfs_ini(vfs, 'artmd.ini')
    _yimg = (_art.get('yagrnd_d') or {}).get('image') or 'YAGRND_B'
    _snow = tr._sprite_of(vfs, _td, _yimg, _art.get('yagrnd_b') or {})
    _gen = tr._sprite_of(vfs, _td, _yimg,
                         dict(_art.get('yagrnd_b') or {}, newtheater='yes'))
    ck(_snow is not None and _gen is not None and _gen is not _snow
       and _gen['frames'][0]['pixels'] != _snow['frames'][0]['pixels'],
       'YAGRND_B：不替换取雪地版 / 强制 NewTheater 取通用版 YGGRND_B（两者不同）')
    # ⑦-b：SAVE0029 有 17 座 NATBNK + 3 座 YAGRND 的真实存档
    _s2 = r'E:/YURI/SAVE0029.SAV'
    if not os.path.isfile(_s2):
        print('  [SKIP] 缺 SAVE0029.SAV 样本（跳过 NATBNK/YAGRND 渲染断言）')
    else:
        from core.editor_core import SaveDoc
        _doc = SaveDoc(_s2)
        _bk = [b for b in (_doc.buildings() or [])
               if b.get('type') in ('NATBNK', 'YAGRND')]
        _xs = [b['x'] for b in _bk]
        _ys = [b['y'] for b in _bk]
        _mp0 = _doc.terrain_from_save('NEWURBAN')
        _sub = {k: v for k, v in (_mp0.get('terrain') or {}).items()
                if min(_xs) - 6 <= k[0] <= max(_xs) + 6
                and min(_ys) - 6 <= k[1] <= max(_ys) + 6}
        _mp2 = {'terrain': _sub, 'theater': 'NEWURBAN',
                'size': (max(_xs) - min(_xs) + 13, max(_ys) - min(_ys) + 13),
                'decl_size': None}
        _w4, _h4, _buf4, _m4 = tr.render_true_map(
            GAME, '', vfs=vfs, mp=_mp2, scale=1, draw_overlays=False,
            draw_trees=False, units=None,
            buildings=[{'x': b['x'], 'y': b['y'], 'type': b['type'],
                        'house': b['house']} for b in _bk],
            draw_entities=True)
        ck(_m4.get('bfb') == [],
           '坦克碉堡 NATBNK 不再落 fallback 方块（bfb=%s）' % (_m4.get('bfb'),))
        ck(_m4.get('blds') == 20,
           '20 栋建筑全部入画（17 NATBNK + 3 YAGRND；实际 %s）' % _m4.get('blds'))
        ck(_m4.get('baux') == 57,
           '附加层：NATBNK 3 层/座（Bib+SpecialAnim A/B）+ YAGRND 2 层/座 ⇒ 57（实际 %s）'
           % _m4.get('baux'))

    print('⑧ 遮挡顺序：树与单位/建筑共用深度序（树在建筑前面时应盖住建筑）')
    _bx, _by = 160, 186
    _sub8 = {k: v for k, v in S['mp']['terrain'].items()
             if _bx - 10 <= k[0] <= _bx + 10 and _by - 10 <= k[1] <= _by + 12}
    _mp8 = {'terrain': _sub8, 'theater': 'NEWURBAN', 'size': (21, 23),
            'decl_size': None}
    _bl8 = [{'x': _bx, 'y': _by, 'type': 'NATBNK', 'house': 'Russians'}]
    _tr8 = [(_bx, _by + 1, 'TREE03'), (_bx - 1, _by + 1, 'TREE03')]

    def _green_in_box(trs):
        w8, h8, buf8, m8 = tr.render_true_map(
            GAME, '', vfs=vfs, mp=_mp8, scale=1, overlays=None,
            terrain_objs=trs, draw_overlays=False, draw_trees=bool(trs),
            units=None, buildings=_bl8, draw_entities=True)
        ox8, oy8 = m8['offset']
        lv8 = int((_sub8.get((_bx, _by)) or (0, 0, 0))[2] or 0)
        cx8 = 30 * (_bx - _by) - ox8
        cy8 = 15 * (_bx + _by) + 30 - 15 * lv8 - 15 - oy8
        n8 = 0
        for yy in range(cy8 - 66, cy8 - 12):
            for xx in range(cx8 - 55, cx8 + 55):
                if 0 <= xx < w8 and 0 <= yy < h8:
                    o8 = (yy * w8 + xx) * 3
                    r8, g8, b8 = buf8[o8], buf8[o8 + 1], buf8[o8 + 2]
                    if g8 > r8 + 18 and g8 > b8 + 18:
                        n8 += 1
        return n8

    _g0 = _green_in_box(None)
    _g1 = _green_in_box(_tr8)
    ck(_g0 == 0, '不带树时碉堡上半区无绿色像素（基准，实际 %d）' % _g0)
    ck(_g1 > 10,
       '树 (by+1，s 更大) 在碉堡前面 ⇒ 树冠盖住碉堡上半区（绿像素 %d）' % _g1)

    print('★ 单位 facing 必须取自 PrimaryFacing（ro+924），不是 SoundRandomSeed（ro+988）')
    import struct as _st
    _pl = S['doc'].plain
    _recs = [r for r in (S['doc'].unit_records() or []) if r.get('size', 0) > 990]
    ck(len(_recs) > 0 and all(
        r['facing'] == _st.unpack_from('<H', _pl, r['off'] + 924)[0] for r in _recs),
       'unit_records() 的 facing 与记录 +924 一致（抽查 %d 条）' % len(_recs))

    print('\n结果：%d 通过 / %d 失败' % (len(OK), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main() or 0)
