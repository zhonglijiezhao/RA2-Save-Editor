# -*- coding: utf-8 -*-
"""VERA20K 地图视图的数据层：把 `zone_grid` 地形画成等距位图，并给出坐标换算。

★★ 坐标（2026-12-09 在 ALL01UMD / SOV01UMD 两份档上量出来的，别凭原版直觉改）

  · 存档地形 `sim.map.zone_grid.base_topology.levels / movement_classes` 是
    **每 iso 单元一个 u8**，数组宽高恒等于 `session.map_width/map_height`
    （ALL01UMD 160×160、SOV01UMD 510×510），**不是** FA2 的 W×H（80×80 / 110×400）。
    `map_dims()` 的 S 就是它，`W+H == S` 恒成立。

  · 一个 FA2 格子占 **2×2 个 iso 单元**：平地上四个值相同（ALL01UMD 98.2%），
    坡 / 悬崖处不同（SOV01UMD 12.8% 不同）⇒ **不能按格渲染**，否则坡地被抹平。
    这就是本模块按 iso 单元画、而不是按格子画的原因。

  · 实体 `position.rx / ry` 也是 iso 坐标（半格精度：1 单位 = 半个格子）。
    实测 ALL01UMD 195 个对象里 103 个落在半格上（`iso_to_cell()` 返回 None），
    SOV01UMD 3683 个里 1251 个 —— **所以对象一律按 iso 坐标定点，不要过 `iso_to_cell`**。
    另有 `rx=0, ry=0` 的异常对象（SOV 里的 SLAV），换算成格子会是负数 ⇒ 画在边上即可。

  · 屏幕映射（RA2 标准等距，x 增→右下、y 增→左下）：
        px = (x - y) * 2s + 2s*S
        py = (x + y) * s
    其中 `s` 是本模块的 scale：**iso 单元的高 = 2s 像素、宽 = 4s 像素**
    （一格 = 2 个 iso 单元 ⇒ 屏幕上 8s × 4s，正好是 RA2 的 2:1）。

★★ 为什么 scale 是"半个 iso 单元"而不是"一格"：
    这样 py 的步进恒为整数 s，画菱形时所有行边界都落在整数像素上，
    不会出现"半像素错位导致菱形之间有 1px 缝"。
"""

import struct

__all__ = [
    'iso_to_px', 'px_to_iso', 'canvas_px', 'terrain_of', 'render',
    'palette', 'CAT_COLOR',
]


# --------------------------------------------------------------------------
# 几何
# --------------------------------------------------------------------------

def iso_to_px(rx, ry, scale, S):
    """半格坐标 `(rx, ry)` → 像素（左上原点）。

    ★★这是本模块最容易搞错的一处（2026-12-09 画成矩形才想明白）：
      `position.rx / ry` 与 `zone_grid` 的数组下标**不是**屏幕的横纵轴，
      而是沿等距菱形两条斜边的**半格坐标**。屏幕位置是：
            px = (S - ry) * 4s        ← 只由 ry 决定（ry 增 → 向左）
            py = rx * 2s              ← 只由 rx 决定（rx 增 → 向下）
      所以"px = (rx-ry)*…" 是错的：那样画出来是一张**轴对齐的矩形**，
      因为 rx-ry = 2cx-W 里根本没有 cy。
      验证方式：格 (cx,cy) 的 rx=cx+cy、ry=W+cy-cx ⇒
        相邻 cx+1 ⇒ (px+4s, py+2s) 右下；相邻 cy+1 ⇒ (px-4s, py+2s) 左下 ✓ 标准等距。
      一格在屏幕上就是 `8s × 4s`（2:1），菱形宽高各是 2 个半格步长。
    """
    return (S - ry) * 4 * scale, rx * 2 * scale


def px_to_iso(px, py, scale, S):
    """像素 → 半格坐标（浮点）。`iso_to_px` 的逆。"""
    s = float(scale)
    return (py / (2.0 * s), S - px / (4.0 * s))


def canvas_px(S, scale):
    """整张等距图要多大：宽 = 4sS、高 = 2sS。"""
    return 4 * scale * S, 2 * scale * S


# --------------------------------------------------------------------------
# 地形
# --------------------------------------------------------------------------

_DIMS_CACHE = {}


def terrain_of(sess):
    """→ {'w','h','S','W','H','level','mc','buf'}；没有地形网格时 S 仍是几何边长。

    `level` / `mc` 是数组**起始偏移**，索引方式 `off + y * w + x`。

    ★★`map_dims()` 必须在这里缓存（2026-12-09 实测）：
      它内部 `resolve(['sim', 'session'])` 要按 schema 深搜，SOV 那份档单次
      **24 秒 / 3400 万次 `_value` 调用**；而渲染本身只要 0.035 秒。
      页面每次刷新都调一次 terrain_of，不缓存就没法用。
      key 用 `id(walker)`（walker 换了说明存档换了），另有 `_TERRAIN_CACHE` 同样的做法。
    """
    import vera_occupancy as vo
    g = vo.terrain_grid(sess)
    ck = id(sess.walker)
    hit = _DIMS_CACHE.get(ck)
    if hit is not None:
        W, H, S = hit
    else:
        W, H, S = vo.map_dims(sess)
        if len(_DIMS_CACHE) > 4:
            _DIMS_CACHE.clear()
        _DIMS_CACHE[ck] = (W, H, S)
    if g:
        S = g['w'] if not S else S
        return {'w': g['w'], 'h': g['h'], 'S': S, 'W': W, 'H': H,
                'level': g['level'], 'mc': g['mc'], 'buf': sess.buf}
    S = S or 64
    return {'w': S, 'h': S, 'S': S, 'W': W, 'H': H,
            'level': None, 'mc': None, 'buf': sess.buf}


# --------------------------------------------------------------------------
# 配色
# --------------------------------------------------------------------------
_PAL = None
_PALB = None
_MESH = bytes((250, 249, 242))
_EMPTY = bytes((22, 24, 30))       # 菱形外面（画布四角）的底色


def _mix(c, c2, k):
    return (int(c[0] + (c2[0] - c[0]) * k),
            int(c[1] + (c2[1] - c[1]) * k),
            int(c[2] + (c2[2] - c[2]) * k))


def _clamp(c):
    return (max(0, min(255, c[0])), max(0, min(255, c[1])), max(0, min(255, c[2])))


def palette():
    """(level, mc) → RGB 的 256×256 表，一次建好，渲染时只查表。

    ★★`movement_classes` 的真实语义（2026-12-09 用 occupancy + 单位位置反推出来的）：

        mc = 0 / 7 / 1 / 3 / 5   **都可通行地面**（单位在实际档里同时站在 0 和 7 上）
        mc = 6 / 2               **水面**
        其它（bit0=0 且非 0）     水

      所以**唯一可靠的判别是"是不是 6/2 这类水值"**，不能拿 `mc & 1` 当"可通行"：
        头一版照 `check_terrain()` 的 `mc & 1` 写，把 0 当不可通行、7 当陆地，
        ALL01UMD 整张图 76% 画成深灰，195 个单位全站在"水"里 —— 一眼就反了；
        SOV01UMD 更明显：南半张图全是 7，按旧配色半张地图是黑的。
      → `vera_occupancy.check_terrain()` 里那句 `mc & 1` 判可通行值得怀疑，见文档。

    取色：水面 → 蓝；其它 → 橄榄绿；`level` 每级提亮 6（夹 ±45）看台地；
    `level % 4 != 0` 是坡（0/4/8/12 是整台阶），向灰白混 28% 成一条亮带。
    """
    global _PAL
    if _PAL is not None:
        return _PAL
    tab = bytearray(65536 * 3)
    for lv in range(256):
        k = lv * 6
        if k > 45:
            k = 45
        for mc in range(256):
            if mc in (0, 1, 3, 5):
                base = (104, 132, 74)          # 地面
                kk = k
            elif mc == 7:
                # ★7 既出现在 ALL01UMD 的菱形外圈，也出现在 SOV01UMD 的南半张图
                #   （单位能站在上面）—— 所以它是"另一种地面"，不能画成黑色边界。
                #   压暗约 15%：既让菱形轮廓显出来，又不至于把真地面画成阴影。
                base = (84, 106, 58)
                kk = k
            elif mc == 6 or mc == 2:
                base = (44, 88, 128)           # 水面
                kk = k // 2
            else:
                base = (96, 104, 82)           # 其它（少见）
                kk = k
            c = _clamp((base[0] + kk, base[1] + kk, base[2] + kk))
            if lv % 4:
                c = _mix(c, (208, 206, 196), 0.28)
            o = (lv << 8 | mc) * 3
            tab[o] = c[0]
            tab[o + 1] = c[1]
            tab[o + 2] = c[2]
    _PAL = tab
    return tab


def _pal_bytes():
    """把颜色表预先做成 65536 个 `bytes(3)`。

    ★渲染时每段都要取一次颜色，现场 `bytes((r,g,b))` 26 万次要多花约 0.4 秒；
      预先做好直接取，内存代价 65536 × 40B ≈ 2.6MB。
    """
    global _PALB
    if _PALB is None:
        p = palette()
        _PALB = [bytes((p[i * 3], p[i * 3 + 1], p[i * 3 + 2])) for i in range(65536)]
    return _PALB


# 对象类别 → 圆点颜色（用 ui_theme.MAP 里没有的对比色，保证在绿地上看得清）
CAT_COLOR = {
    'Structure': '#e05252',
    'Unit': '#f0a232',
    'Infantry': '#37b6d4',
    'Aircraft': '#a97cf0',
}


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------

def _collect(B, lo, mo, gw, gh, W, H, S):
    """→ (bg_idx, cells_by_k)

    只遍历**有效格**（W×H = 44000 个），跳过 iso 数组里的半格填充。

    ★★踩过的坑（2026-12-09）：iso 数组有 (W+H)² 个单元，但只有 `(x+y) 与 W 同奇偶`
      的那一半才对应真格子，另一半是"铺满用"的填充值（实测都是 level 0 / mc 0）。
      头一版直接对整个数组取众数 ⇒ 底色被判成 (0,0) 深灰，于是所有真格子都变成"非底色"，
      26 万段全画，SOV 11 秒。按有效格统计后底色是 (0,7)，非底色只占约两成，降到 1 秒内。

    → (底色索引, `cells_by_rx[rx]` = 非底色格 `(cx, 色索引)`, `span[rx]` = 该行全部格的 cx 跨度)

    ★`span` 用来定"这一行菱形覆盖的像素区间"，必须按**全部**格子算：
      只看非底色格的话，两端恰好是底色时区间会缩水，图上就是一道道缺口
      （SOV 那张长图中间就断成两半，2026-12-09 截图里能看到）。

    ★索引就是 `ry*gw + rx`（与 `vera_occupancy.terrain_level_at()` 一致）。
      2026-12-09 一度怀疑它错，因为 occupancy 的 249 个格子按它查出来 248 个是 mc=0；
      真相是 **mc=0 就是普通地面**（见 `palette()` 的说明），不是水 —— 取法本身没错。
    """
    from collections import Counter
    cnt = Counter()
    rows = []
    for cy in range(H):
        wy = W + cy
        for cx in range(W):
            x = cx + cy
            y = wy - cx
            if not (0 <= x < gw and 0 <= y < gh):
                continue
            i = y * gw + x
            ci = (B[lo + i] << 8) | B[mo + i]
            cnt[ci] += 1
            rows.append((x, cx, ci))
    bg = cnt.most_common(1)[0][0] if cnt else 0
    cells = [[] for _ in range(2 * S - 1)]
    span = {}                       # rx → 该行**全部**格子的 cx 最小/最大值
    for rx, cx, ci in rows:
        sp = span.get(rx)
        if sp is None:
            span[rx] = [cx, cx]
        else:
            if cx < sp[0]:
                sp[0] = cx
            elif cx > sp[1]:
                sp[1] = cx
        if ci != bg:
            cells[rx].append((cx, ci))
    # ★按 cx 升序：渲染时要用 `cells[k][0]` 快速取第一个，排序省得每次算 min。
    for c in cells:
        if len(c) > 1:
            c.sort()
    return bg, cells, span


def render(sess, scale=2, grid=False, mark_cells=None):
    """→ (w, h, bytearray RGB, meta dict)

    ★★几何（在 SOV01UMD 上逐像素校验过，`iso_to_px` 必须与这里一致）：
      第 py 行只被两组菱形覆盖 ——
        · `x+y = k`（k = py // s）的**下半部分**，半宽 `2(s-t)`
        · `x+y = k+1` 的**上半部分**，半宽 `2t`   （t = py % s）
      两组在 px 上首尾相切，正好铺满整行；菱形外（画布四角）留底色。

    ★★性能：每行先铺一次底色，然后只写非底色菱形（见 `_scan_nonbg`）。
      第一版"每个菱形各自 slice 到大 buf"在 SOV s=2 上实测 11.5 秒（缓存失效），
      现在约 0.8 秒。

    `grid=True` 时每 `2s` 像素打一个棱线点，拼出等距网格。
    `mark_cells` = {(cx, cy): (r,g,b)} 叠加单元标记 / 路径点这类整格染色。
    """
    t = terrain_of(sess)
    S, gw, gh = t['S'], t['w'], t['h']
    W, H = t['W'], t['H']
    s = max(1, int(scale))
    w, h = canvas_px(S, s)
    w3 = w * 3
    buf = bytearray(w * h * 3)
    meta = {'S': S, 'W': W, 'H': H, 'scale': s, 'w': w, 'h': h,
            'has_terrain': bool(t['level'])}
    if not t['level'] or not t['buf']:
        # 没有地形网格：铺浅灰底，至少让对象位置能对上
        _fill(buf, w, h, (232, 232, 226))
        meta['has_terrain'] = False
        if mark_cells and W and H:
            _mark(buf, w, h, s, S, mark_cells, W)
        return w, h, buf, meta

    palb = _pal_bytes()
    B = t['buf']
    lo = t['level']
    mo = t['mc']
    bg_idx, cells, span = _collect(B, lo, mo, gw, gh, W, H, S)
    meta['bg_idx'] = bg_idx
    meta['nonbg'] = sum(len(c) for c in cells)
    bg_row = palb[bg_idx] * w
    empty_row = _EMPTY * w
    st4 = 4 * s
    st8 = 8 * s
    grid_on = bool(grid)
    kmax = len(cells)
    base0 = (S - W) * st4          # px = base0 - k*4s + cx*8s

    for py in range(h):
        k = py // (2 * s)
        tt = py - k * 2 * s
        a_h = st4 - 2 * tt         # rx=k 那组的半宽
        b_h = 2 * tt               # rx=k+1 那组的半宽
        # ★先把整行铺成"画布底色"，再只把菱形覆盖的那段铺成地形底色 ——
        #   否则画布四角（菱形外面）也会被填成地形色，整张图糊成一个方块，
        #   玩家看不出地图边界在哪（2026-12-09 截图里就是这样）。
        line = bytearray(empty_row)
        lp, rp = None, None
        if k < kmax and a_h > 0 and span.get(k):
            base = base0 - k * st4
            sp = span[k]
            lp = base + sp[0] * st8 - a_h
            rp = base + sp[1] * st8 + a_h
        if b_h and k + 1 < kmax and span.get(k + 1):
            base = base0 - (k + 1) * st4
            sp = span[k + 1]
            l0 = base + sp[0] * st8 - b_h
            r0 = base + sp[1] * st8 + b_h
            lp = l0 if lp is None else min(lp, l0)
            rp = r0 if rp is None else max(rp, r0)
        if lp is not None:
            lp = max(0, lp)
            rp = min(w, rp)
            if rp > lp:
                line[lp * 3: rp * 3] = bg_row[: (rp - lp) * 3]
        # rx = k（这条等距带上靠下的半边）
        if k < kmax and a_h > 0:
            base = base0 - k * st4
            for cx, ci in cells[k]:
                c = base + cx * st8
                l0 = c - a_h
                r0 = c + a_h
                if l0 < 0:
                    l0 = 0
                if r0 > w:
                    r0 = w
                if r0 > l0:
                    line[l0 * 3: r0 * 3] = palb[ci] * (r0 - l0)
                    if grid_on:
                        # 菱形两个侧顶点各染 1px：相邻菱形相切，拼起来就是斜格网
                        line[l0 * 3: l0 * 3 + 3] = _MESH
                        line[(r0 - 1) * 3: r0 * 3] = _MESH
        # rx = k+1（上一条带靠下的部分，正好填在上一组的缝里）
        if b_h and k + 1 < kmax:
            base = base0 - (k + 1) * st4
            for cx, ci in cells[k + 1]:
                c = base + cx * st8
                l0 = c - b_h
                r0 = c + b_h
                if l0 < 0:
                    l0 = 0
                if r0 > w:
                    r0 = w
                if r0 > l0:
                    line[l0 * 3: r0 * 3] = palb[ci] * (r0 - l0)
                    if grid_on:
                        # 菱形两个侧顶点各染 1px：相邻菱形相切，拼起来就是斜格网
                        line[l0 * 3: l0 * 3 + 3] = _MESH
                        line[(r0 - 1) * 3: r0 * 3] = _MESH
        buf[py * w3: py * w3 + w3] = line

    if mark_cells:
        _mark(buf, w, h, s, S, mark_cells, W)
    return w, h, buf, meta


def _fill(buf, w, h, c):
    row = bytes(c) * w
    for y in range(h):
        buf[y * w * 3: (y + 1) * w * 3] = row


def _mark(buf, w, h, s, S, cells, W):
    """把若干格子整块染成指定色（单元标记 / 路径点）。坐标是 FA2 格子。"""
    st4 = 4 * s
    tpl = [(t, 2 * (2 * s - abs(t))) for t in range(-2 * s + 1, 2 * s)]
    for (cx, cy), c in cells.items():
        rx, ry = cx + cy, W + cy - cx
        px = (S - ry) * st4
        py = rx * 2 * s
        col = bytes(c)
        for tt, hw in tpl:
            yy = py + tt
            if not (0 <= yy < h):
                continue
            x0 = max(0, px - hw)
            x1 = min(w, px + hw)
            if x1 > x0:
                o = (yy * w + x0) * 3
                buf[o: (yy * w + x1) * 3] = col * (x1 - x0)
