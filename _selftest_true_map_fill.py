# -*- coding: utf-8 -*-
"""自检：真实地形底图的地图填充（IsoMapPack5 是差量存储）

背景（2026-12-26）：玩家反馈 all01umd 真图「中间的交界地是黑的，草地没渲染出来」。
根因：`IsoMapPack5` 只存与默认不同的格子；引擎先按 `[Map] Size` 的整个 Size 菱形
用 fill（Clear → tile 0 `Clear01.tem`）铺满，再用 pack 记录覆盖。旧实现只画 pack 里
有的 245 格 ⇒ 其余 4704 格草地全是黑底。

本自检不依赖 Tk，只跑 `core/tile_render.py`：
  1. 菱形格数 = 2*W*H - max(W,H)（50×50 → 4950），fill = 菱形 - pack 记录数；
  2. 未出现在 pack 里的格子（原「黑带」）画成草地，不是背景色；
  3. pack 里 tile=0xFFFF 的格子按 TILE_CLEAR（tile 0）画，不是黑洞；
  4. 池塘仍是水色、台地顶仍是草地（没被填充盖掉）；
  5. 绘制序 = 引擎序（rx+ry 升序、同排 rx 升序）：台地悬崖面没被前面的填充格盖掉。
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import map_render as mr
import tile_render as tr

GAME = r'E:\YURI'
MAP = r'E:\YURI\all01umd.map'

OK = FAIL = 0


def chk(c, msg):
    global OK, FAIL
    if c:
        OK += 1
        print('  [PASS] ' + msg)
    else:
        FAIL += 1
        print('  [FAIL] ' + msg)


def main():
    if not os.path.exists(MAP):
        print('SKIP：样本地图不存在 %s' % MAP)
        return 0
    mp = mr.parse_map(MAP)
    W, H = mp['decl_size']
    terr = mp['terrain']
    print('地图 %s：Size=%dx%d theater=%s pack记录=%d' % (os.path.basename(MAP), W, H, mp['theater'], len(terr)))
    # ★2026-12-26 样本漂移闸门（铁律 6）：本自检断言全部针对「TEMPERATE 温带图、
    #   pack 里有 245 条记录、填充格=草地」的原样本编写。游戏根目录的同名 .map
    #   会被默认档顶替（实测 all01umd.map 变成 SNOW 80x80 pack=0 空图，连 .bak
    #   也漂移），此时断言全部失义 ⇒ 跳过不 FAIL，等找到有效样本再跑。
    if mp['theater'] != 'TEMPERATE' or not terr:
        print('SKIP：样本已被游戏顶替（theater=%s pack=%d），断言不适用'
              % (mp['theater'], len(terr)))
        return 0

    vfs = tr.GameVfs(GAME)
    w, h, buf, meta = tr.render_true_map(GAME, MAP, vfs=vfs, scale=1, mp=mp)
    ox, oy = meta['offset']
    print('渲染：%dx%d  tiles=%d fill=%d offset=%s' % (w, h, meta['tiles'], meta['fill'], meta['offset']))

    # ---- 1. 菱形格数 / 填充格数 ----
    dia = tr.diamond_cells(W, H)
    want = 2 * W * H - max(W, H)
    print('  菱形格数 %d（公式 %d）' % (len(dia), want))
    chk(len(dia) == want, 'Size 菱形格数 = 2*W*H - max(W,H) = %d' % want)
    chk(meta['tiles'] == len(dia), '贴图格数 = 菱形格数（%d）' % len(dia))
    chk(meta['fill'] == len(dia) - len(terr), '填充格 = 菱形 - pack 记录（%d）' % (len(dia) - len(terr)))

    def px(rx, ry, dx=0, dy=0):
        """(rx,ry) 菱形中心（+偏移）的像素 RGB。"""
        lv = int((terr.get((rx, ry)) or (0, 0, meta.get('lv0', 0)))[2] or 0)
        cx = 30 * (rx - ry) - ox + dx
        cy = 15 * (rx + ry) + 30 - 15 * lv - oy + dy
        cx = max(0, min(w - 1, cx))
        cy = max(0, min(h - 1, cy))
        o = (cy * w + cx) * 3
        return buf[o], buf[o + 1], buf[o + 2]

    def is_grass(c):
        r, g, b = c
        return g > r and g > b and g > 60 and not (r < 30 and g < 30 and b < 30)

    def is_water(c):
        r, g, b = c
        return b > r + 8 and b > 50 and g < 150

    # ---- 2. 原「黑带」：池塘和台地之间的填充格 ----
    mids = [(rx, ry) for rx in range(44, 49) for ry in range(50, 58) if (rx, ry) not in terr]
    chk(len(mids) >= 3, '找到 %d 个「中间交界」填充格（不在 pack 里）' % len(mids))
    for k in mids[:4]:
        c = px(*k)
        print('  填充格 %s 中心色 = %s' % (k, c))
        chk(is_grass(c), '填充格 %s 画成草地（非黑底）' % (k,))

    # ---- 3. tile=0xFFFF 的格子（台地内部）按 TILE_CLEAR 画 ----
    none_cells = [k for k, v in terr.items() if v[0] == 0xFFFF]
    chk(len(none_cells) >= 1, 'pack 里有 %d 个 tile=0xFFFF 格' % len(none_cells))
    for k in none_cells[:3]:
        c = px(*k)
        print('  0xFFFF 格 %s 中心色 = %s' % (k, c))
        chk(is_grass(c), '0xFFFF 格 %s 按 TILE_CLEAR 画成草地' % (k,))

    # ---- 4. 池塘 / 台地顶 没被填充盖掉 ----
    water_cells = [k for k, v in terr.items() if v[0] not in (0, 0xFFFF) and v[2] == 0 and 49 <= v[0] <= 127]
    wc = None
    for k in water_cells:
        c = px(*k)
        if is_water(c):
            wc = (k, c)
            break
    chk(wc is not None, '池塘仍是水色 %r' % (wc,))
    # 台地内部：level 4 的 tile 0 格（草地顶）
    top_cells = [k for k, v in terr.items() if v[0] == 0 and v[2] == 4]
    chk(len(top_cells) > 0, '台地顶（tile 0, level 4）有 %d 格' % len(top_cells))
    if top_cells:
        c = px(*top_cells[0])
        print('  台地顶 %s 中心色 = %s' % (top_cells[0], c))
        chk(is_grass(c), '台地顶 %s 仍是草地' % (top_cells[0],))

    # ---- 5. 绘制序：悬崖面没被「前面」的填充格盖掉 ----
    # 台地最靠前的边缘格（sum 最大）是悬崖瓦；它的菱形下方 / 崖面处应是崖壁色（暖色），不是草地。
    # 找 level 4 的悬崖格（tile 不是 0/0xFFFF），在其菱形中心往下 40px 取色。
    cliff_cells = [k for k, v in terr.items()
                   if v[0] not in (0, 0xFFFF) and v[2] == 4 and k[0] >= 48 and k[1] >= 46]
    cliff_cells.sort(key=lambda k: (k[0] + k[1], k[0]), reverse=True)
    hit = 0
    for k in cliff_cells[:12]:
        c = px(k[0], k[1], 0, 40)
        r, g, b = c
        if r > g and r > 90 and r > b + 30:      # 崖壁：偏暖（橙/棕）
            hit += 1
    print('  悬崖格下沿取样 %d/12 为崖壁暖色' % hit)
    chk(hit >= 6, '悬崖面没被填充格盖掉（%d/12 暖色）' % hit)

    # ---- 6. 回归：旧「只画 pack 格」的 bbox 应比整图小 ----
    chk(w > 2000 and h > 1200, '整图尺寸 %dx%d（不是旧的 1140x435 局部）' % (w, h))

    # ---- 7. overlay 索引 = [OverlayTypes] 列表位置（不是 INI 键）----
    from editor_core import SaveDoc
    rules = os.path.join(GAME, 'rulesmd.ini')
    doc = SaveDoc(r'E:\YURI\SAVE5AF1.SAV')
    nm = doc.overlay_names(rules) if os.path.exists(rules) else {}
    if nm:
        want_nm = {24: 'BRIDGE1', 25: 'BRIDGE2', 74: 'LOBRDG01', 205: 'LOBRDB01',
                   206: 'LOBRDB02', 207: 'LOBRDB03', 208: 'LOBRDB04', 223: 'LOBRDB19',
                   225: 'LOBRDB21', 233: 'LOBRDGB1', 237: 'BRIDGEB1'}
        bad = {k: nm.get(k) for k, v in want_nm.items() if nm.get(k) != v}
        print('  位置映射核对 %d 项，错 %d 项 %r' % (len(want_nm), len(bad), bad))
        chk(not bad, 'overlay 名字按列表位置编号（与 ra2-decomp 枚举一致）')

    # ---- 8. 覆盖物（桥）/ 地形对象（树）真实 SHP 贴图 ----
    oc = doc.overlay_cells() or {}
    od = doc.overlay_data_cells() or {}
    trees = [(t['x'], t['y'], t['type']) for t in (doc.terrain_objects() or [])]
    ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
    w2, h2, buf2, meta2 = tr.render_true_map(GAME, MAP, vfs=vfs, scale=1, mp=mp,
                                             overlays=ovl, terrain_objs=trees)
    print('  覆盖物 %d 个 / 树 %d 棵 / 退回标记点 %r %r' % (
        meta2['ovl'], meta2['trees'], meta2['ovl_fallback'], meta2['tree_fallback']))
    chk(meta2['ovl'] == 10, '桥面 SHP 画出 10 片（x=35..44 的 data=1 行）')
    chk(meta2['trees'] == 7, '树 SHP 画出 7 棵（TIBTRE01×2 + TREE06×5）')
    chk(not meta2['ovl_fallback'] and not meta2['tree_fallback'], '没有退回标记点的格')
    ox, oy = meta2['offset']

    def px2(rx, ry, dx=0, dy=0):
        lv = int((terr.get((rx, ry)) or (0, 0, meta2.get('lv0', 0)))[2] or 0)
        cx = 30 * (rx - ry) - ox + dx
        cy = 15 * (rx + ry) + 30 - 15 * lv - oy + dy
        o = (cy * w2 + cx) * 3
        return buf2[o], buf2[o + 1], buf2[o + 2]

    # 桥中段（x=40,y=60）原本是水/沙，现在应是沥青深灰（R≈G≈B 且偏暗）
    for k in [(37, 60), (40, 60), (43, 60)]:
        r, g, b = px2(*k)
        print('  桥面格 %s 色 = %s' % (k, (r, g, b)))
        chk(max(r, g, b) < 100 and abs(r - g) < 25, '桥面格 %s 是沥青色（不是草/水）' % (k,))
    # 树：本体在格心上方（深绿），影子把格心附近压暗（比底图暗一半）
    for k in [(29, 54), (30, 58), (32, 65)]:
        c0 = px(k[0], k[1])                  # 底图（无树）
        c1 = px2(*k)                         # 带树
        cu = px2(k[0], k[1], 0, -20)         # 树冠
        darker = sum(c1) < sum(c0) * 0.75
        leafy = cu[1] > cu[0] and cu[1] > cu[2] and sum(cu) < 220
        print('  树 %s：底图 %s → 带树 %s（树冠 %s）' % (k, c0, c1, cu))
        chk(darker and leafy, '树 %s 画出树冠 + 影子（格心被压暗）' % (k,))
    # ---- 9. 「只用存档地形」（terrain_from_save）应几乎与 .MAP 一致（SubTile 修复） ----
    import numpy as _np
    mp_s = doc.terrain_from_save('TEMPERATE')
    ts = mp_s['terrain']
    pack_same = sum(1 for k, v in terr.items() if ts.get(k) == v)
    print('  存档 terrain 的 (tile,sub,level) 与 .MAP 一致：%d/%d' % (pack_same, len(terr)))
    chk(pack_same == len(terr), '存档 SubTile 读出后与 .MAP 全等（%d/%d）' % (pack_same, len(terr)))
    ws, hs, bs, ms = tr.render_true_map(GAME, '', vfs=vfs, scale=1, mp=mp_s)
    a1 = _np.frombuffer(bytes(buf), dtype=_np.uint8).reshape(h, w, 3)
    a2 = _np.frombuffer(bytes(bs), dtype=_np.uint8).reshape(hs, ws, 3)
    H0, W0 = min(h, hs), min(w, ws)
    same_px = int(_np.all(a1[:H0, :W0] == a2[:H0, :W0], axis=2).sum())
    ratio = 100.0 * same_px / float(H0 * W0)
    blk = int(((a2[:, :, 0] < 15) & (a2[:, :, 1] < 15) & (a2[:, :, 2] < 15))[150:hs - 150, 150:ws - 150].sum()) if ws > 300 and hs > 300 else 0
    print('  存档地形 vs .MAP：相同像素 %.2f%%，内部黑像素 %d' % (ratio, blk))
    chk(ratio >= 99.5, '存档地形渲染与 .MAP 渲染 ≥99.5%% 像素一致（%.2f%%）' % ratio)
    chk(blk < 500, '存档地形渲染内部无黑块（%d px）' % blk)

    print('\n结果: %d PASS / %d FAIL' % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
