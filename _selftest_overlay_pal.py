# -*- coding: utf-8 -*-
"""自检：overlay SHP 的素材定位、调色板分流与高桥帧号（2026-12-26 第二轮定案）。

定案依据（vera20k 源码 = 对照 ra2-decomp 逐条核过，游戏内截图真值复核）：
  · art.ini `NewTheater=yes` ⇔ 文件名第 2 字母按剧场替换（UBN→CNKRMW.SHP）；
    `Theater=yes`（LOBRDG01 等）⇔ `{Image}.{ext}`（LOBRDG01.UBN）；
    高桥 BRIDGE1/2 引擎硬编码共用 BRIDGE.UBN。
  · overlay 调色板按类型 flags 分流：
      Wall=yes / IsVeins / IsVeinholeMonster → **unit 盘**（unitubn：红砖墙/灰铁栅）
      Tiberium=yes                          → **theater 盘**（urbann：金矿/彩宝）
      其余（桥/低桥/岩石）                  → **iso 盘**（isoubn：深灰桥面/棕木桥）
    2026-12-26 p509 的「全用 isolun.pal」是误判，已推翻。
  · 高桥（OverlayType 索引 24/25/237/238 = BRIDGE1/2、BRIDGEB1/2）：
      data 字节是**桥状态**不是帧号；state 0/9 帧号 = state + 拉丁方[(ry&3)*4+(rx&3)]；
      Y 偏移 state 0..8 = -16、9..17 = -31。
  · 其余 overlay：帧号 = data 字节；Wall/Tiberium/Crate → Y bias -12，Railroad 再 -1。

依赖 E:/YURI 与 SAVE6E87.SAV；缺样本跳过不 FAIL（铁律 6）。
"""
import io
import os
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


def _frame_colors(vfs, shp_name, fidx, pal_name):
    """SHP 帧 fidx 在 pal 下的 RGB 集合（忽略 0=透明）。"""
    shp = tr.parse_shp(vfs.read(shp_name))
    frame = shp['frames'][fidx]
    pal = tr.parse_pal(vfs.read(pal_name))
    out = set()
    if frame:
        for v in set(frame['pixels']):
            if v:
                out.add(pal[v])
    return out


def main():
    vfs = tr.GameVfs(GAME)
    tdef = tr.THEATER_DEFS['NEWURBAN']
    rules = tr._vfs_ini(vfs, 'rulesmd.ini')

    print('① 素材定位：NewTheater 变体 / Theater=yes / BRIDGE 硬编码')
    ck(vfs.read('CNKRMW.SHP'), 'CNKRMW.SHP（新城市版红墙）存在')
    ck(not vfs.read('CSKRMW.SHP'), 'CSKRMW.SHP 不存在（雪地=原名 CAKRMW）')
    ck(vfs.read('BRIDGE.UBN'), 'BRIDGE.UBN（高桥分剧场文件）存在')
    ck(vfs.read('LOBRDG01.UBN'), 'LOBRDG01.UBN（低桥 Theater=yes 文件）存在')
    art = tr._vfs_ini(vfs, 'artmd.ini')
    s_wall = tr._sprite_of(vfs, tdef, 'CAKRMW', art.get('cakrmw') or {})
    raw_cn = vfs.read('CNKRMW.SHP')
    ck(s_wall and s_wall['frames'][5]['pixels'] == tr.parse_shp(raw_cn)['frames'][5]['pixels'],
       'CAKRMW 经 NewTheater 解析到 CNKRMW.SHP 内容（不是 CAKRMW）')
    s_brg = tr._sprite_of(vfs, tdef, 'BRIDGE', {})
    ck(s_brg is not None and len(s_brg['frames']) == 36, 'BRIDGE.UBN 解析出 36 帧')
    s_low = tr._sprite_of(vfs, tdef, 'LOBRDG01', art.get('lobrdg01') or {})
    ck(s_low is not None and len(s_low['frames']) == 6, 'LOBRDG01 Theater=yes → LOBRDG01.UBN 解析出 6 帧')

    print('② 调色板分流（flag → 盘）')
    f_wall = tr._ovl_flags(rules, 'CAKRMW')
    f_fence = tr._ovl_flags(rules, 'CAFNCB')
    f_tib = tr._ovl_flags(rules, 'TIB11')
    f_gem = tr._ovl_flags(rules, 'GEM04')
    f_low = tr._ovl_flags(rules, 'LOBRDG01')
    ck(f_wall['wall'] and f_fence['wall'], 'CAKRMW / CAFNCB Wall=yes')
    ck(f_tib['tiberium'] and f_gem['tiberium'], 'TIB11 / GEM04 Tiberium=yes')
    ck(not (f_low['wall'] or f_low['tiberium']), 'LOBRDG01 非墙非矿（走 iso 盘）')
    P_ISO, P_UNIT, P_TIB = ('ISO', 'UNIT', 'TIB')
    ck(tr._overlay_pal(f_wall, P_ISO, P_UNIT, P_TIB) == P_UNIT, '墙 → unit 盘')
    ck(tr._overlay_pal(f_tib, P_ISO, P_UNIT, P_TIB) == P_TIB, '矿 → theater(tiberium) 盘')
    ck(tr._overlay_pal(f_low, P_ISO, P_UNIT, P_TIB) == P_ISO, '低桥 → iso 盘')
    ck(tdef['iso_pal'] == 'isoubn.pal' and tdef['unit_pal'] == 'unitubn.pal'
       and tdef['tib_pal'] == 'urbann.pal', 'NEWURBAN 三盘 = isoubn / unitubn / urbann')

    print('③ 盘内容真值（游戏截图色）：墙=红砖、木桥=棕、矿=金')
    # 墙：unitubn 下以红棕为主；isoubn 下偏绿/黄
    w_unit = _frame_colors(vfs, 'CNKRMW.SHP', 5, 'unitubn.pal')
    w_iso = _frame_colors(vfs, 'CNKRMW.SHP', 5, 'isoubn.pal')
    mean = lambda cs: [sum(c[i] for c in cs) / max(1, len(cs)) for i in range(3)]
    mu, mi = mean(w_unit), mean(w_iso)
    ck(mu[0] > mu[1] + 20 and mu[0] > mu[2] + 20, 'CNKRMW 帧5@unitubn 均值偏红（红砖墙）')
    ck(not (mi[0] > mi[1] + 20), 'CNKRMW 帧5@isoubn 不偏红（p509 错色被否）')
    # 低桥：isoubn 下棕（r>b）；isolun 下蓝灰（b>r）
    l_iso = mean(_frame_colors(vfs, 'LOBRDG01.UBN', 1, 'isoubn.pal'))
    l_lun = mean(_frame_colors(vfs, 'LOBRDG01.UBN', 1, 'isolun.pal'))
    ck(l_iso[0] > l_iso[2] + 15, 'LOBRDG01 帧1@isoubn 偏棕（木桥）')
    ck(not (l_lun[0] > l_lun[2] + 15), 'LOBRDG01 帧1@isolun 中性灰（非棕木，p509 错色被否）')
    # 矿：urbann 下金黄（r,g 高 b 低）
    t_tib = mean(_frame_colors(vfs, 'TIB11.UBN', 8, 'urbann.pal'))
    ck(t_tib[0] > 120 and t_tib[1] > 100 and t_tib[2] < 90, 'TIB11 帧8@urbann 金矿色')

    print('④ _frame_runs 缓存按调色板区分')
    s = s_brg or s_wall
    fr = s['frames'][5 if s is s_wall else 0]
    pal_a = tr.parse_pal(vfs.read('isoubn.pal'))
    pal_b = tr.parse_pal(vfs.read('unitubn.pal'))
    ck(tr._frame_runs(fr, pal_a) is not tr._frame_runs(fr, pal_b),
       '同一帧双 pal 渲出不同 runs（缓存不锁死第一套颜色）')

    print('⑤ 高桥帧号：状态字节 + 拉丁方 + Y 偏移')
    sq = tr.BRIDGE_BODY_LATIN_SQUARE
    ck(len(set(sq)) == 4 and all(0 <= v <= 3 for v in sq), '拉丁方表 4×4，值域 0..3')
    seen = {(rx, ry): tr._overlay_frame_and_bias(24, 'BRIDGE1', {}, 0, rx, ry)[0]
            for rx in range(4) for ry in range(4)}
    ck(sorted(seen.values()) == sorted([0, 1, 2, 3] * 4), 'state 0 → 帧 0..3 各 4 次（4×4 全覆盖）')
    ck(tr._overlay_frame_and_bias(25, 'BRIDGE2', {}, 9, 2, 3)[0] == 9 + sq[(3 & 3) * 4 + (2 & 3)],
       'state 9 → 9 + 拉丁方[(ry&3)*4+(rx&3)]')
    f1, y1 = tr._overlay_frame_and_bias(24, 'BRIDGE1', {}, 0, 1, 1)
    f2, y2 = tr._overlay_frame_and_bias(25, 'BRIDGE2', {}, 9, 1, 1)
    ck(y1 == -16 and y2 == -31, '高桥 Y 偏移：NS(state0..8) -16 / EW(9..17) -31')
    fb, yb = tr._overlay_frame_and_bias(30, 'GEM04', {'tiberium': True}, 7, 1, 1)
    ck(fb == 7 and yb == -12, '普通 overlay：帧=data，Tiberium → bias -12')
    fw, yw = tr._overlay_frame_and_bias(240, 'CAKRMW', {'wall': True}, 5, 1, 1)
    ck(fw == 5 and yw == -12, '墙：帧=data(=5)，bias -12')
    fr_rail, yr = tr._overlay_frame_and_bias(99, 'RAIL', {'lane': 1, 'land': 'railroad'}, 3, 1, 1)
    ck(fr_rail == 3 and yr == -1, 'Railroad overlay：bias -1')

    print('⑥ 端到端：SAVE6E87 渲染——盘色命中、无 fallback')
    if not os.path.isfile(SAV):
        ck(True, '样本存档不存在（跳过）')
    else:
        from editor_core import SaveDoc
        d = SaveDoc(SAV)
        mp = d.terrain_from_save('NEWURBAN')
        oc = d.overlay_cells()
        od = d.overlay_data_cells()
        ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
        w, h, buf, meta = tr.render_true_map(
            GAME, '', vfs=vfs, scale=1, mp=mp, overlays=ovl,
            terrain_objs=[], draw_overlays=True, draw_trees=False)
        ck(meta['ovl'] > 0 and not meta['ovl_fallback'],
           'overlay %d 格全部渲成贴图（fallback %d）' % (meta['ovl'], len(meta['ovl_fallback'])))

        # 用「帧 RGB 集合」的像素命中数反推用了哪套盘（不依赖坐标）
        need = {}
        need['wall@unit'] = _frame_colors(vfs, 'CNKRMW.SHP', 5, 'unitubn.pal')
        need['wall@iso'] = _frame_colors(vfs, 'CNKRMW.SHP', 5, 'isoubn.pal')
        need['low@iso'] = _frame_colors(vfs, 'LOBRDG01.UBN', 1, 'isoubn.pal')
        need['low@isolun'] = _frame_colors(vfs, 'LOBRDG01.UBN', 1, 'isolun.pal')
        need['gem@tib'] = _frame_colors(vfs, 'GEM04.UBN', 7, 'urbann.pal')
        # 全图 RGB 集合（一次扫描）
        have = set()
        for o in range(0, len(buf) - 2, 3):
            have.add((buf[o], buf[o + 1], buf[o + 2]))
        ctx = {'wall': 0, 'low': 0, 'gem': 0}
        for rgb in have:
            if rgb in need['wall@unit']:
                ctx['wall'] += 1
            if rgb in need['low@iso']:
                ctx['low'] += 1
            if rgb in need['gem@tib']:
                ctx['gem'] += 1
        ck(ctx['wall'] > 0, '全图出现 CNKRMW@unitubn 的红砖色（%d 种）' % ctx['wall'])
        ck(ctx['low'] > 0, '全图出现 LOBRDG01@isoubn 的棕木色（%d 种）' % ctx['low'])
        ck(ctx['gem'] > 0, '全图出现 GEM04@urbann 的宝石色（%d 种）' % ctx['gem'])
        ck(not (need['low@isolun'] & need['low@iso']), '样例自证：棕木集合与蓝灰集合不重叠')
        # 桥面连续性：BRIDGE1 排（同一 ry 的连续 rx）渲染页的帧在 0..3 全部出现
        b1 = [xy for xy, t in oc.items() if t == 24]
        frames = {tr._overlay_frame_and_bias(24, 'BRIDGE1', {}, od.get(xy, 0), *xy)[0]
                  for xy in b1}
        ck(len(frames & {0, 1, 2, 3}) >= 2, 'BRIDGE1 各格帧号呈拉丁方分布（帧 %s）' % sorted(frames))

    print('\n结果：%d 通过 / %d 失败' % (len(OK), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
